#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from base import SkillError
from workspace import discover_workspace_root, ensure_workspace_layout, load_config, load_state


def main() -> int:
    parser = argparse.ArgumentParser(description="Report deterministic status for the repo-local literature workflow.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    args = parser.parse_args()

    try:
        root = discover_workspace_root(Path(args.root))
        config = load_config(root)
        layout = ensure_workspace_layout(root, config)
        state = load_state(layout["state_path"], collection_key=config["collection_key"])

        items = state["items"]
        payload = {
            "project_root": str(root),
            "collection_key": config["collection_key"],
            "collection_count": state.get("last_collection_count", 0),
            "last_ingest_at": state.get("last_ingest_at"),
            "last_synthesized_at": state.get("last_synthesized_at"),
            "counts": {
                "active": sum(1 for item in items.values() if item.get("status") == "active"),
                "archived": sum(1 for item in items.values() if item.get("status") == "archived"),
                "missing_pdf": sum(1 for item in items.values() if item.get("status") == "missing_pdf"),
                "pending": sum(
                    1
                    for item in items.values()
                    if item.get("status") == "active" and item.get("fingerprint") != item.get("last_ingested_fingerprint")
                ),
                "conversion_failures": sum(
                    1 for item in items.values() if item.get("last_error") and item.get("last_ingested_at") is None
                ),
                "ingest_failures": sum(
                    1 for item in items.values() if item.get("last_error") and item.get("last_ingested_at") is not None
                ),
            },
            "items": {key: value for key, value in sorted(items.items())},
        }
        print(json.dumps(payload, indent=2))
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
