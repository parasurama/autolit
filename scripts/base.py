#!/usr/bin/env python3
from __future__ import annotations


CONFIG_FILENAME = "autolit.toml"
DEFAULT_ZOTERO_API = "http://127.0.0.1:23119/api"
DEFAULT_BBT_API = "http://localhost:23119/better-bibtex/json-rpc"
DEFAULT_HTTP_USER_AGENT = "autolit-codex-skill/0.1"


class SkillError(RuntimeError):
    pass
