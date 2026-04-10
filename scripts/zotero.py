#!/usr/bin/env python3
from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any

from base import DEFAULT_ZOTERO_API, SkillError
from http_utils import paginated_get


def library_prefix(library_id: str, library_type: str) -> str:
    if library_type == "group":
        return f"/groups/{library_id}"
    return f"/users/{library_id}"


def list_collections(*, library_id: str, library_type: str, api_base: str = DEFAULT_ZOTERO_API) -> list[dict[str, Any]]:
    prefix = library_prefix(library_id, library_type)
    url = f"{api_base}{prefix}/collections?limit=100"
    raw_collections = paginated_get(url)

    by_key: dict[str, dict[str, Any]] = {}
    for collection in raw_collections:
        data = collection.get("data", {})
        key = data.get("key")
        name = data.get("name")
        if not key or not name:
            continue
        by_key[key] = data

    def build_path(key: str) -> str:
        data = by_key[key]
        parent_key = data.get("parentCollection") or None
        if parent_key and parent_key in by_key:
            return f"{build_path(parent_key)}/{data['name']}"
        return data["name"]

    collections = [
        {
            "key": key,
            "name": data["name"],
            "path": build_path(key),
            "parent_key": data.get("parentCollection") or None,
        }
        for key, data in by_key.items()
    ]
    collections.sort(key=lambda record: (record["path"].casefold(), record["key"]))
    return collections


def resolve_collection(selector: str, *, library_id: str, library_type: str, api_base: str = DEFAULT_ZOTERO_API) -> dict[str, Any]:
    needle = selector.strip()
    if not needle:
        raise SkillError("Collection selector cannot be empty.")

    collections = list_collections(library_id=library_id, library_type=library_type, api_base=api_base)
    key_match = next((collection for collection in collections if collection["key"] == needle), None)
    if key_match:
        return key_match

    lowered = needle.casefold()
    path_matches = [collection for collection in collections if collection["path"].casefold() == lowered]
    if len(path_matches) == 1:
        return path_matches[0]
    if len(path_matches) > 1:
        options = ", ".join(f"{collection['path']} ({collection['key']})" for collection in path_matches)
        raise SkillError(f"Collection path '{selector}' is ambiguous. Matches: {options}")

    name_matches = [collection for collection in collections if collection["name"].casefold() == lowered]
    if len(name_matches) == 1:
        return name_matches[0]
    if len(name_matches) > 1:
        options = ", ".join(f"{collection['path']} ({collection['key']})" for collection in name_matches)
        raise SkillError(f"Collection name '{selector}' is ambiguous. Use a full collection path or key. Matches: {options}")

    raise SkillError(f"Could not find Zotero collection '{selector}'.")


def zotero_top_items(collection_key: str, *, library_id: str, library_type: str, api_base: str = DEFAULT_ZOTERO_API) -> list[dict[str, Any]]:
    prefix = library_prefix(library_id, library_type)
    url = f"{api_base}{prefix}/collections/{collection_key}/items/top?limit=100"
    return paginated_get(url)


def zotero_children(item_key: str, *, library_id: str, library_type: str, api_base: str = DEFAULT_ZOTERO_API) -> list[dict[str, Any]]:
    prefix = library_prefix(library_id, library_type)
    url = f"{api_base}{prefix}/items/{item_key}/children?limit=100"
    return paginated_get(url)


def _attachment_path(attachment: dict[str, Any]) -> Path | None:
    href = attachment.get("links", {}).get("enclosure", {}).get("href")
    if not href:
        return None
    parsed = urllib.parse.urlparse(href)
    if parsed.scheme != "file":
        return None
    return Path(urllib.parse.unquote(parsed.path))


def _authors(data: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for creator in data.get("creators", []):
        if creator.get("name"):
            names.append(creator["name"])
            continue
        parts = [creator.get("firstName", "").strip(), creator.get("lastName", "").strip()]
        names.append(" ".join(part for part in parts if part).strip())
    return [name for name in names if name]


def list_papers(collection_key: str, *, library_id: str, library_type: str, api_base: str = DEFAULT_ZOTERO_API) -> list[dict[str, Any]]:
    items = zotero_top_items(collection_key, library_id=library_id, library_type=library_type, api_base=api_base)
    papers: list[dict[str, Any]] = []
    for item in items:
        data = item.get("data", {})
        item_key = data.get("key", "")
        attachment = None
        for child in zotero_children(item_key, library_id=library_id, library_type=library_type, api_base=api_base):
            child_data = child.get("data", {})
            if child_data.get("itemType") == "attachment" and child_data.get("contentType") == "application/pdf":
                attachment = child
                break
        papers.append(
            {
                "item_key": item_key,
                "title": data.get("title", item_key),
                "item_type": data.get("itemType", "unknown"),
                "version": item.get("version"),
                "date_modified": data.get("dateModified"),
                "authors": _authors(data),
                "year": str(item.get("meta", {}).get("parsedDate", "")).split("-", 1)[0] or None,
                "abstract": data.get("abstractNote"),
                "attachment_key": (attachment or {}).get("data", {}).get("key"),
                "attachment_version": (attachment or {}).get("version"),
                "attachment_date_modified": (attachment or {}).get("data", {}).get("dateModified"),
                "attachment_filename": (attachment or {}).get("data", {}).get("filename"),
                "attachment_content_type": (attachment or {}).get("data", {}).get("contentType"),
                "attachment_path": _attachment_path(attachment) if attachment else None,
            }
        )
    papers.sort(key=lambda record: (record["title"].casefold(), record["item_key"]))
    return papers
