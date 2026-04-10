#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from base import DEFAULT_BBT_API, DEFAULT_ZOTERO_API, SkillError
from better_bibtex import bbt_rpc
from io_utils import ensure_dir
from workspace import discover_repo_root, discover_workspace_root, load_config, resolve_secret
from zotero import list_collections


def main() -> int:
    parser = argparse.ArgumentParser(description="Check local autolit prerequisites and workspace configuration.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    parser.add_argument("--json", action="store_true", help="Emit the full JSON report.")
    args = parser.parse_args()

    report = build_report(Path(args.root))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for check in report["checks"]:
            status = "OK" if check["ok"] else "FAIL"
            print(f"[{status}] {check['name']}: {check['detail']}")
        print()
        print(f"Overall: {'healthy' if report['ok'] else 'issues found'}")
    return 0 if report["ok"] else 1


def build_report(start: Path) -> dict:
    checks: list[dict[str, object]] = []
    resolved = start.expanduser().resolve()
    repo_root = discover_repo_root(resolved)
    workspace_root = discover_workspace_root(resolved)

    config = None
    config_error = None
    try:
        config = load_config(workspace_root)
        checks.append(ok("workspace_config", f"Loaded {workspace_root / 'autolit.toml'}"))
    except SkillError as exc:
        config_error = str(exc)
        checks.append(fail("workspace_config", config_error))

    try:
        collections = list_collections(library_id="0", library_type="user", api_base=DEFAULT_ZOTERO_API)
        checks.append(ok("zotero_api", f"Reached Zotero local API and found {len(collections)} collections."))
    except SkillError as exc:
        checks.append(fail("zotero_api", str(exc)))

    bbt_url = DEFAULT_BBT_API
    if config:
        bbt_url = config["better_bibtex"]["json_rpc_url"]
    try:
        bbt_rpc("api.ready", [], url=bbt_url)
        checks.append(ok("better_bibtex", f"Reached Better BibTeX JSON-RPC at {bbt_url}."))
    except SkillError as exc:
        checks.append(fail("better_bibtex", str(exc)))

    marker_command = "marker_single"
    if config:
        marker_command = config["marker"]["local_command"]
    marker_ok, marker_detail = check_marker_command(marker_command, repo_root)
    checks.append({"name": "marker_command", "ok": marker_ok, "detail": marker_detail})

    codex_ok, codex_detail = check_codex_command("codex")
    checks.append({"name": "codex_command", "ok": codex_ok, "detail": codex_detail})

    openai_key = resolve_secret("OPENAI_API_KEY", workspace_root if config else resolved)
    if openai_key:
        checks.append(ok("openai_api_key", "OPENAI_API_KEY is available for optional Marker LLM mode."))
    else:
        checks.append(ok("openai_api_key", "OPENAI_API_KEY not set; plain local Marker fallback will be used."))

    if config:
        cache_dir = config["paths"]["cache_dir"]
        ensure_dir(cache_dir)
        checks.append(ok("cache_dir", f"Cache directory is {cache_dir}."))

    return {
        "ok": all(bool(check["ok"]) for check in checks),
        "root": str(resolved),
        "repo_root": str(repo_root),
        "workspace_root": str(workspace_root),
        "config_error": config_error,
        "checks": checks,
    }


def check_marker_command(local_command: str, repo_root: Path) -> tuple[bool, str]:
    tokens = local_command.split()
    if not tokens:
        return False, "Marker command is empty."
    executable = tokens[0]
    candidates: list[str] = []
    if len(tokens) == 1 and executable in {"marker", "marker_single"}:
        for relative in (
            repo_root / f".venv/bin/{executable}",
            repo_root / f".venv/Scripts/{executable}",
            repo_root / f".venv/Scripts/{executable}.exe",
        ):
            candidates.append(str(relative))
            if relative.exists():
                return True, f"Resolved via repo-local environment: {relative}"
        if (repo_root / "pyproject.toml").exists() or (repo_root / "uv.lock").exists():
            uv_path = shutil.which("uv")
            candidates.append("uv run " + executable)
            if uv_path:
                return True, f"Will use uv-run fallback: uv run {executable}"
    which = shutil.which(executable)
    candidates.append(executable)
    if which:
        return True, f"Resolved on PATH: {which}"
    return False, "Could not resolve marker command. Tried: " + ", ".join(candidates)


def check_codex_command(executable: str) -> tuple[bool, str]:
    which = shutil.which(executable)
    if which:
        return True, f"Resolved on PATH: {which}. `autolit distill` uses local `codex exec`."
    return False, "Could not resolve `codex` on PATH. `autolit distill` requires the local Codex CLI."


def ok(name: str, detail: str) -> dict[str, object]:
    return {"name": name, "ok": True, "detail": detail}


def fail(name: str, detail: str) -> dict[str, object]:
    return {"name": name, "ok": False, "detail": detail}


if __name__ == "__main__":
    raise SystemExit(main())
