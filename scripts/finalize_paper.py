#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from base import SkillError
from io_utils import utc_now_iso
from workspace import discover_workspace_root, ensure_workspace_layout, load_config, load_state, save_state


def main() -> int:
    parser = argparse.ArgumentParser(description="Mark one paper ingest as complete or failed in the repo-local literature workflow.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    parser.add_argument("--item-key", required=True, help="Zotero item key for the paper being finalized.")
    parser.add_argument("--error", help="Optional error message if the paper ingest failed.")
    parser.add_argument(
        "--keep-artifacts-on-error",
        action="store_true",
        help="When used with --error, preserve the bundle and result JSON for retry/debugging.",
    )
    args = parser.parse_args()

    try:
        root = discover_workspace_root(Path(args.root))
        config = load_config(root)
        layout = ensure_workspace_layout(root, config)
        state = load_state(layout["state_path"], collection_key=config["collection_key"])
        item_state = state["items"].get(args.item_key)
        if not item_state:
            raise SkillError(f"Unknown item key: {args.item_key}")

        if args.error:
            item_state["last_error"] = args.error
        else:
            paper_page = item_state.get("paper_page")
            if paper_page and not (root / paper_page).exists():
                raise SkillError(f"Expected paper page does not exist: {paper_page}")
            item_state["last_ingested_at"] = utc_now_iso()
            item_state["last_ingested_fingerprint"] = item_state.get("fingerprint")
            item_state["last_error"] = None
            state["last_ingest_at"] = item_state["last_ingested_at"]

        bundle_path = layout["state_dir"] / "paper-bundles" / f"{args.item_key.lower()}.json"
        if bundle_path.exists() and not (args.error and args.keep_artifacts_on_error):
            bundle_path.unlink()
        result_path = layout["state_dir"] / "paper-results" / f"{args.item_key.lower()}.json"
        if result_path.exists() and not (args.error and args.keep_artifacts_on_error):
            result_path.unlink()
        state["items"][args.item_key] = item_state
        save_state(layout["state_path"], state)
        print(json.dumps({"root": str(root), "item_key": args.item_key, "error": args.error}, indent=2))
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
