#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

from base import DEFAULT_ZOTERO_API, SkillError
from zotero import list_collections


def main() -> int:
    parser = argparse.ArgumentParser(description="List available Zotero collections for the repo-local literature workflow.")
    parser.add_argument("--library-id", default="0", help="Zotero library id. Use 0 for the local user library.")
    parser.add_argument("--library-type", default="user", choices=["user", "group"], help="Zotero library type.")
    parser.add_argument("--api-base", default=DEFAULT_ZOTERO_API, help="Base URL for the local Zotero API.")
    args = parser.parse_args()

    try:
        payload = list_collections(library_id=args.library_id, library_type=args.library_type, api_base=args.api_base)
        print(json.dumps(payload, indent=2))
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
