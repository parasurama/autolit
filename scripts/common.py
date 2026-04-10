#!/usr/bin/env python3
from __future__ import annotations

from base import (
    CONFIG_FILENAME,
    DEFAULT_BBT_API,
    DEFAULT_HTTP_USER_AGENT,
    DEFAULT_ZOTERO_API,
    SkillError,
)
from better_bibtex import bbt_export_for_items, bbt_rpc
from http_utils import paginated_get as _paginated_get
from http_utils import parse_next_link as _parse_next_link
from http_utils import request_json as _request_json
from io_utils import ensure_dir, read_json, relative_to, sha256_path, utc_now_iso, write_json, write_text
from marker import (
    fingerprint,
    marker_convert,
    marker_convert_local,
)
from naming import (
    first_author_last_name,
    paper_label,
    paper_short_title,
    paper_slug,
    slugify,
    source_snapshot_name,
    title_words,
)
from workspace import (
    archive_paper,
    concept_pages,
    copy_source_snapshot,
    discover_repo_root,
    discover_workspace_root,
    ensure_workspace_layout,
    load_config,
    load_secrets,
    load_state,
    paper_page_path,
    resolve_secret,
    save_state,
    select_candidate_concepts,
    set_frontmatter_status,
    workspace_root_for,
)
from zotero import (
    _attachment_path,
    _authors,
    library_prefix,
    list_collections,
    list_papers,
    resolve_collection,
    zotero_children,
    zotero_top_items,
)
