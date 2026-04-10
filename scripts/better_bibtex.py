#!/usr/bin/env python3
from __future__ import annotations

import json
from typing import Any

from base import DEFAULT_BBT_API, SkillError
from http_utils import request_json


def bbt_rpc(method: str, params: list[Any], *, url: str = DEFAULT_BBT_API) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode("utf-8")
    result, _ = request_json(
        url,
        method="POST",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    if "error" in result:
        raise SkillError(f"Better BibTeX error for {method}: {result['error'].get('message', result['error'])}")
    return result["result"]


def bbt_export_for_items(
    item_keys: list[str],
    *,
    url: str,
    translator: str,
    library_id: str,
    library_type: str,
) -> tuple[dict[str, str], str]:
    if not item_keys:
        return {}, ""
    bbt_rpc("api.ready", [], url=url)
    qualified = [item_key if library_type == "user" else f"{library_id}:{item_key}" for item_key in item_keys]
    citekeys_raw = bbt_rpc("item.citationkey", [qualified], url=url)
    citekeys = {key.split(":", 1)[-1]: value for key, value in citekeys_raw.items()}
    missing = [item_key for item_key, citekey in citekeys.items() if not citekey]
    if missing:
        raise SkillError(f"Missing Better BibTeX citekeys for: {', '.join(missing)}")
    bibtex_params: list[Any] = [[citekeys[item_key] for item_key in item_keys if item_key in citekeys], translator]
    if library_type == "group":
        bibtex_params.append(library_id)
    bibtex = bbt_rpc("item.export", bibtex_params, url=url)
    return citekeys, bibtex
