#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import shutil
import tomllib
from pathlib import Path
from typing import Any

from base import CONFIG_FILENAME, DEFAULT_BBT_API, SkillError
from io_utils import ensure_dir, read_json, write_json, write_text
from naming import paper_page_path as canonical_paper_page_path
from naming import source_snapshot_name


def discover_repo_root(start: Path) -> Path:
    resolved = start.expanduser().resolve()
    for candidate in [resolved, *resolved.parents]:
        if (candidate / ".git").exists():
            return candidate
    return resolved


def workspace_root_for(start: Path) -> Path:
    resolved = start.expanduser().resolve()
    if resolved.name == "literature" or (resolved / CONFIG_FILENAME).exists():
        return resolved
    repo_root = discover_repo_root(resolved)
    if (repo_root / "literature" / CONFIG_FILENAME).exists():
        return (repo_root / "literature").resolve()
    if repo_root != resolved or (repo_root / ".git").exists():
        return (repo_root / "literature").resolve()
    return (resolved / "literature").resolve()


def discover_workspace_root(start: Path) -> Path:
    resolved = start.expanduser().resolve()
    for candidate in [resolved, *resolved.parents]:
        if (candidate / CONFIG_FILENAME).exists():
            return candidate
    repo_root = discover_repo_root(resolved)
    literature_root = (repo_root / "literature").resolve()
    if (literature_root / CONFIG_FILENAME).exists():
        return literature_root
    return literature_root if literature_root != resolved else resolved


def load_secrets(root: Path) -> dict[str, str]:
    path = root / "secrets"
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def resolve_secret(name: str, root: Path) -> str | None:
    local = load_secrets(root)
    if name in local and local[name]:
        return local[name]
    return None if not (value := os.environ.get(name)) else value


def load_config(root: Path) -> dict[str, Any]:
    path = root / CONFIG_FILENAME
    if not path.exists():
        raise SkillError(f"Missing {CONFIG_FILENAME} in {root}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    collection_key = data.get("collection_key")
    if not collection_key or collection_key == "REPLACE_ME":
        raise SkillError("Set collection_key in autolit.toml before running ingest.")

    paths = data.setdefault("paths", {})
    paths.setdefault("cache_dir", paths.get("global_cache_dir", "~/Zotero/autolit-cache"))
    paths.setdefault("sources_dir", "sources/markdown")
    paths.setdefault("wiki_dir", "wiki")
    paths.setdefault("state_dir", "state")

    marker = data.setdefault("marker", {})
    if marker.get("local_command") in {None, "", "marker"}:
        marker["local_command"] = "marker_single"
    marker.setdefault("llm_service", "marker.services.openai.OpenAIService")
    marker.setdefault("openai_model", "gpt-5.4-mini")

    better_bibtex = data.setdefault("better_bibtex", {})
    better_bibtex.setdefault("json_rpc_url", DEFAULT_BBT_API)
    better_bibtex.setdefault("translator", "Better BibTeX")

    cache_dir = Path(paths["cache_dir"]).expanduser()
    if not cache_dir.is_absolute():
        cache_dir = (root / cache_dir).resolve()
    paths["cache_dir"] = cache_dir
    paths["global_cache_dir"] = cache_dir
    paths["sources_dir"] = (root / Path(paths["sources_dir"])).resolve()
    paths["wiki_dir"] = (root / Path(paths["wiki_dir"])).resolve()
    paths["state_dir"] = (root / Path(paths["state_dir"])).resolve()
    return data


def ensure_workspace_layout(root: Path, config: dict[str, Any]) -> dict[str, Path]:
    paths = config["paths"]
    sources_dir = ensure_dir(paths["sources_dir"])
    wiki_dir = ensure_dir(paths["wiki_dir"])
    papers_dir = ensure_dir(wiki_dir / "papers")
    concepts_dir = ensure_dir(wiki_dir / "concepts")
    syntheses_dir = ensure_dir(wiki_dir / "syntheses")
    state_dir = ensure_dir(paths["state_dir"])

    index_path = wiki_dir / "index.md"
    log_path = wiki_dir / "log.md"
    evidence_path = wiki_dir / "evidence-matrix.md"
    if not index_path.exists():
        write_text(index_path, "# Project Index\n")
    if not log_path.exists():
        write_text(log_path, "# Project Log\n")
    if not evidence_path.exists():
        write_text(
            evidence_path,
            "# Evidence Matrix\n\n| Paper | Citation Key | Concept | Claim | Method | Outcome | Evidence | Pages |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n",
        )
    for name, title in {
        "overview.md": "# Project Overview\n",
        "comparisons.md": "# Comparisons\n",
        "open_questions.md": "# Open Questions\n",
    }.items():
        path = syntheses_dir / name
        if not path.exists():
            write_text(path, title)

    return {
        "sources_dir": sources_dir,
        "wiki_dir": wiki_dir,
        "papers_dir": papers_dir,
        "concepts_dir": concepts_dir,
        "syntheses_dir": syntheses_dir,
        "state_dir": state_dir,
        "index_path": index_path,
        "log_path": log_path,
        "evidence_path": evidence_path,
        "state_path": state_dir / "autolit-state.json",
    }


def load_state(state_path: Path, collection_key: str | None = None) -> dict[str, Any]:
    state = read_json(
        state_path,
        default={
            "collection_key": collection_key,
            "items": {},
            "last_synthesized_at": None,
            "last_ingest_at": None,
            "last_collection_count": 0,
        },
    )
    state.setdefault("collection_key", collection_key)
    state.setdefault("items", {})
    state.setdefault("last_synthesized_at", None)
    state.setdefault("last_ingest_at", None)
    state.setdefault("last_collection_count", 0)
    return state


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    write_json(state_path, state)


def paper_page_path(layout: dict[str, Path], paper: dict[str, Any]) -> Path:
    return canonical_paper_page_path(layout, paper)


def concept_pages(layout: dict[str, Path]) -> list[Path]:
    return sorted(layout["concepts_dir"].glob("*.md"))


def select_candidate_concepts(layout: dict[str, Path], title: str, abstract: str | None, markdown: str, limit: int = 6) -> list[Path]:
    concepts = concept_pages(layout)
    if len(concepts) <= limit:
        return concepts
    haystack = f"{title}\n{abstract or ''}\n{markdown}".lower()
    scored: list[tuple[int, Path]] = []
    for concept in concepts:
        tokens = concept.stem.replace("-", " ").split()
        score = sum(1 for token in tokens if token in haystack)
        scored.append((score, concept))
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    selected = [path for score, path in scored if score > 0][:limit]
    return selected or concepts[:limit]


def copy_source_snapshot(cache_dir: Path, sources_dir: Path, paper: dict[str, Any]) -> Path:
    destination = sources_dir / source_snapshot_name(paper)
    suffix = f"-{paper['item_key'].lower()}"
    for sibling in sources_dir.iterdir() if sources_dir.exists() else []:
        if sibling == destination:
            continue
        if sibling.is_dir() and sibling.name.endswith(suffix):
            shutil.rmtree(sibling)
    if destination.exists():
        shutil.rmtree(destination)
    ensure_dir(destination)
    for child in cache_dir.iterdir():
        if child.name.endswith(".pdf"):
            continue
        if child.is_dir():
            flatten_cached_marker_export(child, destination)
        else:
            target = destination / child.name
            shutil.copy2(child, target)
    return destination


def flatten_cached_marker_export(export_dir: Path, destination: Path) -> None:
    markdown_files = list(export_dir.glob("*.md"))
    if len(markdown_files) != 1:
        target = destination / export_dir.name
        shutil.copytree(export_dir, target, dirs_exist_ok=True)
        return

    for child in export_dir.iterdir():
        if child.suffix == ".md":
            continue
        if child.name.endswith("_meta.json"):
            continue
        target = destination / child.name
        if child.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(child, target, dirs_exist_ok=True)
        else:
            shutil.copy2(child, target)


def set_frontmatter_status(content: str, status: str) -> str:
    if content.startswith("---\n"):
        end = content.find("\n---\n", 4)
        if end != -1:
            frontmatter = content[4:end]
            body = content[end + 5 :]
            if re.search(r"^status:\s*.+$", frontmatter, flags=re.MULTILINE):
                frontmatter = re.sub(r"^status:\s*.+$", f"status: {status}", frontmatter, flags=re.MULTILINE)
            else:
                frontmatter += f"\nstatus: {status}"
            return f"---\n{frontmatter}\n---\n{body.lstrip()}"
    return f"---\nstatus: {status}\n---\n\n{content.lstrip()}"


def archive_paper(path: Path) -> None:
    if not path.exists():
        return
    path.write_text(set_frontmatter_status(path.read_text(encoding="utf-8"), "archived"), encoding="utf-8")
