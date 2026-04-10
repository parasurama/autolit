#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from base import DEFAULT_ZOTERO_API, SkillError
from io_utils import ensure_dir, write_json, write_text
from workspace import workspace_root_for
from zotero import resolve_collection


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize the repo-local literature workspace.")
    parser.add_argument("root", nargs="?", default=".", help="Repo path or literature directory. The workspace will live in literature/.")
    parser.add_argument("--collection", help="Zotero collection name or slash-delimited path.")
    parser.add_argument("--collection-key", help="Zotero collection key.")
    parser.add_argument("--library-id", default="0", help="Zotero library id. Use 0 for the local user library.")
    parser.add_argument("--library-type", default="user", choices=["user", "group"], help="Zotero library type.")
    parser.add_argument("--api-base", default=DEFAULT_ZOTERO_API, help="Base URL for the local Zotero API.")
    parser.add_argument("--force", action="store_true", help="Overwrite scaffold files if they already exist.")
    args = parser.parse_args()

    try:
        root = workspace_root_for(Path(args.root))
        if args.collection and args.collection_key:
            raise SkillError("Provide either --collection or --collection-key, not both.")
        if not args.collection and not args.collection_key:
            raise SkillError("Provide --collection or --collection-key.")
        if root.exists() and any(root.iterdir()) and not args.force:
            raise SkillError(f"{root} already exists and is not empty. Use --force to overwrite scaffold files.")

        if args.collection_key:
            collection_key = args.collection_key
            collection_label = args.collection_key
        else:
            collection = resolve_collection(
                args.collection,
                library_id=args.library_id,
                library_type=args.library_type,
                api_base=args.api_base,
            )
            collection_key = collection["key"]
            collection_label = collection["path"]

        ensure_dir(root)
        files = workspace_files(
            collection_key=collection_key,
            library_id=args.library_id,
            library_type=args.library_type,
        )
        for relative_path, content in files.items():
            path = root / relative_path
            if path.exists() and not args.force:
                raise SkillError(f"{path} already exists. Use --force to overwrite scaffold files.")
            write_text(path, content)

        for relative_dir in [
            "sources/markdown",
            "wiki/papers",
            "wiki/concepts",
            "wiki/syntheses",
            "state",
        ]:
            ensure_dir(root / relative_dir)

        write_json(
            root / "state/autolit-state.json",
            {
                "collection_key": collection_key,
                "items": {},
                "last_synthesized_at": None,
                "last_ingest_at": None,
                "last_collection_count": 0,
            },
        )
        print(
            json.dumps(
                {
                    "root": str(root),
                    "collection_key": collection_key,
                    "collection_label": collection_label,
                    "library_id": args.library_id,
                    "library_type": args.library_type,
                },
                indent=2,
            )
        )
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


def workspace_files(*, collection_key: str, library_id: str, library_type: str) -> dict[str, str]:
    return {
        ".gitignore": "\n".join(
            [
                ".DS_Store",
                "__pycache__/",
                ".pytest_cache/",
                "secrets",
                "state/",
                "",
            ]
        ),
        "AGENTS.md": "\n".join(
            [
                "# Workspace AGENTS.md",
                "",
                "Use `$autolit` for initialization, sync, paper distillation, and synthesis.",
                "",
                "- `sources/markdown/` contains imported source markdown and metadata.",
                "- `wiki/` contains derived paper pages, concepts, syntheses, and navigation.",
                "- `references.bib` is generated from the active Zotero collection subset.",
                "",
            ]
        ),
        "README.md": "\n".join(
            [
                "# Literature Workspace",
                "",
                "This directory stores the literature workflow for the parent repo.",
                "",
                "Use `$autolit` to initialize the workspace, sync Zotero sources, distill pending papers, and update cross-paper syntheses.",
                "For CLI use, `autolit init <collection-name>`, `autolit sync`, `autolit distill`, `autolit status`, and `autolit doctor` handle the repo workflow.",
                "`autolit distill` uses parallel local `codex exec` workers with the packaged paper distill contract; synthesis remains a skill-only flow inside Codex.",
                "",
                "Install `marker-pdf==1.8.0` locally before running sync; newer Marker releases are too slow for this workflow.",
                "",
                "By default the markdown cache lives at `~/Zotero/autolit-cache`; you can edit that path in `autolit.toml` if you want a different shared cache location.",
                "",
                "Autolit prefers a repo-local Marker install when available, such as `.venv/bin/marker_single` or `uv run marker_single`, and otherwise falls back to `marker_single` on PATH.",
                "",
                "Copy `secrets.example` to `secrets` if you want Marker to try local LLM-assisted conversion with `OPENAI_API_KEY` before falling back to plain local conversion.",
                "",
            ]
        ),
        "autolit.toml": "\n".join(
            [
                f'collection_key = "{collection_key}"',
                f'zotero_library_id = "{library_id}"',
                f'zotero_library_type = "{library_type}"',
                "",
                "[paths]",
                'cache_dir = "~/Zotero/autolit-cache"',
                'sources_dir = "sources/markdown"',
                'wiki_dir = "wiki"',
                'state_dir = "state"',
                "",
                "[marker]",
                '# Requires marker-pdf==1.8.0',
                'local_command = "marker_single"',
                'llm_service = "marker.services.openai.OpenAIService"',
                'openai_model = "gpt-5.4-mini"',
                "",
                "[better_bibtex]",
                'json_rpc_url = "http://localhost:23119/better-bibtex/json-rpc"',
                'translator = "Better BibTeX"',
                "",
            ]
        ),
        "secrets.example": "# Copy to `secrets` and fill in local values.\nOPENAI_API_KEY=\n",
        "references.bib": "%% Generated during ingest preparation.\n",
        "wiki/index.md": "# Project Index\n\n- Papers: [papers](papers)\n- Concepts: [concepts](concepts)\n- Syntheses: [syntheses](syntheses)\n- Evidence matrix: [evidence-matrix.md](evidence-matrix.md)\n",
        "wiki/log.md": "# Project Log\n",
        "wiki/evidence-matrix.md": "# Evidence Matrix\n\n| Paper | Citation Key | Concept | Claim | Method | Outcome | Evidence | Pages |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n",
        "wiki/syntheses/overview.md": "# Project Overview\n",
        "wiki/syntheses/comparisons.md": "# Comparisons\n",
        "wiki/syntheses/open_questions.md": "# Open Questions\n",
    }


if __name__ == "__main__":
    raise SystemExit(main())
