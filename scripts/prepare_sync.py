#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from base import DEFAULT_ZOTERO_API, SkillError
from better_bibtex import bbt_export_for_items
from io_utils import ensure_dir, read_json, relative_to, utc_now_iso, write_json, write_text
from marker import fingerprint, marker_convert
from naming import paper_label, paper_page_path
from workspace import (
    archive_paper,
    copy_source_snapshot,
    discover_repo_root,
    discover_workspace_root,
    ensure_workspace_layout,
    load_config,
    load_state,
    resolve_secret,
    save_state,
    select_candidate_concepts,
)
from zotero import list_papers


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic ingest preparation for the repo-local literature workflow.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the literature workspace.")
    parser.add_argument("--api-base", default=DEFAULT_ZOTERO_API, help="Base URL for the local Zotero API.")
    parser.add_argument("--verbose", action="store_true", help="Stream Marker output and emit more detailed sync logs.")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress logs and emit only the final payload.")
    args = parser.parse_args()

    try:
        root = discover_workspace_root(Path(args.root))
        config = load_config(root)
        layout = ensure_workspace_layout(root, config)
        state = load_state(layout["state_path"], collection_key=config["collection_key"])
        log(f"Syncing collection {config['collection_key']} into {root}", quiet=args.quiet)
        bundle_dir = layout["state_dir"] / "paper-bundles"
        result_dir = layout["state_dir"] / "paper-results"
        if bundle_dir.exists():
            shutil.rmtree(bundle_dir)
        ensure_dir(bundle_dir)
        ensure_dir(result_dir)

        papers = list_papers(
            config["collection_key"],
            library_id=config["zotero_library_id"],
            library_type=config["zotero_library_type"],
            api_base=args.api_base,
        )
        log(f"Found {len(papers)} papers in the configured Zotero collection.", quiet=args.quiet)
        if papers:
            citation_keys, bibtex = bbt_export_for_items(
                [paper["item_key"] for paper in papers],
                url=config["better_bibtex"]["json_rpc_url"],
                translator=config["better_bibtex"]["translator"],
                library_id=config["zotero_library_id"],
                library_type=config["zotero_library_type"],
            )
        else:
            citation_keys, bibtex = {}, "%% Generated during ingest preparation.\n"
        write_text(root / "references.bib", bibtex if bibtex.endswith("\n") else bibtex + "\n")

        seen_item_keys = {paper["item_key"] for paper in papers}
        converted = 0
        cache_hits = 0
        conversion_failures = 0
        pending: list[dict[str, object]] = []

        total = len(papers)
        for index, paper in enumerate(papers, start=1):
            item_key = paper["item_key"]
            citation_key = citation_keys.get(item_key)
            item_state = state["items"].get(
                item_key,
                {
                    "item_key": item_key,
                    "title": paper["title"],
                    "item_type": paper["item_type"],
                },
            )
            previous_page = item_state.get("paper_page")
            previous_label = item_state.get("paper_label")
            current_label = paper_label(paper["title"], paper["authors"], paper.get("year"))
            item_state["title"] = paper["title"]
            item_state["item_type"] = paper["item_type"]
            item_state["citation_key"] = citation_key
            item_state["paper_label"] = current_label
            item_state["status"] = "active"
            item_state["last_synced_at"] = utc_now_iso()
            item_state["attachment_key"] = paper.get("attachment_key")

            attachment_path = paper.get("attachment_path")
            if not paper.get("attachment_key") or not attachment_path or not attachment_path.exists():
                log(f"[{index}/{total}] {item_key} missing local PDF; skipping.", quiet=args.quiet)
                item_state["status"] = "missing_pdf"
                item_state["last_error"] = "No local PDF attachment found in Zotero."
                state["items"][item_key] = item_state
                continue

            item_fingerprint = fingerprint(paper)
            cache_dir = config["paths"]["cache_dir"] / paper["attachment_key"]
            manifest_path = cache_dir / "manifest.json"
            manifest = read_json(manifest_path, default={}) or {}
            if manifest.get("fingerprint") == item_fingerprint and (cache_dir / "paper.md").exists():
                cache_hits += 1
                log(f"[{index}/{total}] {item_key} cache hit.", quiet=args.quiet)
            else:
                converted += 1
                log(f"[{index}/{total}] {item_key} converting PDF with Marker.", quiet=args.quiet)
                try:
                    refresh_cache(root, config, paper, cache_dir, item_fingerprint, verbose=args.verbose)
                    manifest = read_json(manifest_path, default={}) or {}
                    log(f"[{index}/{total}] {item_key} conversion complete.", quiet=args.quiet)
                except Exception as exc:
                    log(f"[{index}/{total}] {item_key} conversion failed: {exc}", quiet=args.quiet)
                    item_state["last_error"] = str(exc)
                    state["items"][item_key] = item_state
                    conversion_failures += 1
                    continue

            source_dir = copy_source_snapshot(cache_dir, layout["sources_dir"], paper)
            page_path = paper_page_path(layout, paper)
            page_path_changed = migrate_paper_page(root, previous_page, page_path)
            item_state["source_dir"] = relative_to(source_dir, root)
            item_state["paper_page"] = relative_to(page_path, root)
            item_state["fingerprint"] = item_fingerprint
            item_state["conversion_backend"] = manifest.get("backend")
            item_state["last_error"] = None
            state["items"][item_key] = item_state

            needs_ingest = (
                item_state.get("last_ingested_fingerprint") != item_fingerprint
                or not page_path.exists()
                or page_path_changed
                or previous_label != current_label
            )
            if needs_ingest:
                paper_markdown = (source_dir / "paper.md").read_text(encoding="utf-8")
                candidates = select_candidate_concepts(layout, paper["title"], paper.get("abstract"), paper_markdown)
                result_path = result_dir / f"{item_key.lower()}.json"
                bundle_payload = {
                    "workspace_root": str(root),
                    "item_key": item_key,
                    "title": paper["title"],
                    "paper_label": current_label,
                    "citation_key": citation_key,
                    "fingerprint": item_fingerprint,
                    "source_dir": relative_to(source_dir, root),
                    "paper_markdown_path": relative_to(source_dir / "paper.md", root),
                    "metadata_path": relative_to(source_dir / "metadata.json", root),
                    "paper_page_path": relative_to(page_path, root),
                    "result_path": relative_to(result_path, root),
                    "candidate_concept_paths": [relative_to(path, root) for path in candidates],
                    "evidence_matrix_path": relative_to(layout["evidence_path"], root),
                    "index_path": relative_to(layout["index_path"], root),
                    "log_path": relative_to(layout["log_path"], root),
                }
                bundle_path = bundle_dir / f"{item_key.lower()}.json"
                write_json(bundle_path, bundle_payload)
                pending.append(
                    {
                        **bundle_payload,
                        "bundle_path": relative_to(bundle_path, root),
                    }
                )
                log(f"[{index}/{total}] {item_key} queued for distillation.", quiet=args.quiet)
            else:
                log(f"[{index}/{total}] {item_key} already up to date.", quiet=args.quiet)

        archived = archive_removed(root, state, seen_item_keys)
        state["collection_key"] = config["collection_key"]
        state["last_collection_count"] = len(papers)
        save_state(layout["state_path"], state)

        payload = {
            "root": str(root),
            "collection_key": config["collection_key"],
            "summary": {
                "collection_count": len(papers),
                "converted": converted,
                "cache_hits": cache_hits,
                "archived": archived,
                "pending": len(pending),
                "conversion_failures": conversion_failures,
            },
            "pending_papers": pending,
        }
        log(
            "Sync complete: "
            f"{converted} converted, {cache_hits} cache hits, {len(pending)} pending, "
            f"{conversion_failures} conversion failures.",
            quiet=args.quiet,
        )
        print(json.dumps(payload, indent=2))
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


def refresh_cache(root: Path, config: dict, paper: dict, cache_dir: Path, item_fingerprint: str, *, verbose: bool) -> None:
    repo_root = discover_repo_root(root)
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
    ensure_dir(cache_dir)
    shutil.copy2(paper["attachment_path"], cache_dir / "input.pdf")
    openai_api_key = resolve_secret("OPENAI_API_KEY", root)
    conversion = marker_convert(
        paper["attachment_path"],
        cache_dir,
        local_command=config["marker"]["local_command"],
        openai_api_key=openai_api_key,
        llm_service=config["marker"]["llm_service"],
        openai_model=config["marker"]["openai_model"],
        command_cwd=repo_root,
        verbose=verbose,
    )
    write_text(cache_dir / "paper.md", conversion["markdown"])
    write_json(
        cache_dir / "metadata.json",
        {
            "item_key": paper["item_key"],
            "title": paper["title"],
            "authors": paper["authors"],
            "year": paper["year"],
            "paper_label": paper_label(paper["title"], paper["authors"], paper.get("year")),
            "abstract": paper["abstract"],
            "attachment_key": paper["attachment_key"],
            "attachment_filename": paper["attachment_filename"],
            "attachment_content_type": paper["attachment_content_type"],
            "attachment_path": str(paper["attachment_path"]) if paper.get("attachment_path") else None,
            "conversion_metadata": conversion["metadata"],
        },
    )
    write_json(
        cache_dir / "manifest.json",
        {
            "fingerprint": item_fingerprint,
            "backend": conversion["backend"],
            "parse_quality_score": conversion.get("parse_quality_score"),
            "page_count": conversion.get("page_count"),
            "generated_at": utc_now_iso(),
        },
    )


def archive_removed(root: Path, state: dict, seen_item_keys: set[str]) -> int:
    archived = 0
    for item_state in state["items"].values():
        if item_state["item_key"] not in seen_item_keys and item_state.get("status") != "archived":
            item_state["status"] = "archived"
            item_state["last_error"] = None
            paper_page = item_state.get("paper_page")
            if paper_page:
                archive_paper(root / paper_page)
            archived += 1
    return archived


def migrate_paper_page(root: Path, previous_relative: str | None, target_path: Path) -> bool:
    if not previous_relative:
        return False
    previous_path = (root / previous_relative).resolve()
    target_resolved = target_path.resolve()
    if previous_path == target_resolved:
        return False
    if previous_path.exists() and not target_resolved.exists():
        ensure_dir(target_resolved.parent)
        shutil.move(str(previous_path), str(target_resolved))
    return True


def log(message: str, *, quiet: bool) -> None:
    if quiet:
        return
    print(message, file=sys.stderr, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
