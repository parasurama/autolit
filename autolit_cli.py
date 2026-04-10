from __future__ import annotations

import argparse
import json
import subprocess
import sys
from importlib.resources import files


def run_script(script_name: str, script_args: list[str]) -> int:
    script_path = files("scripts").joinpath(script_name)
    completed = subprocess.run([sys.executable, str(script_path), *script_args], check=False)
    return completed.returncode


def run_script_json(script_name: str, script_args: list[str], *, passthrough_stderr: bool = True) -> tuple[int, str, str]:
    script_path = files("scripts").joinpath(script_name)
    completed = subprocess.run(
        [sys.executable, str(script_path), *script_args],
        check=False,
        stdout=subprocess.PIPE,
        stderr=None if passthrough_stderr else subprocess.PIPE,
        text=True,
    )
    return completed.returncode, completed.stdout, completed.stderr or ""


def print_or_die(returncode: int, stdout: str, stderr: str = "") -> None:
    if returncode == 0:
        return
    detail = (stderr or stdout).strip()
    raise SystemExit(detail or returncode)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autolit",
        description="Run autolit workspace commands without going through interactive Codex.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Initialize the literature workspace for the current repo.")
    init_parser.add_argument("collection", nargs="?", help="Zotero collection name or slash-delimited path.")
    init_parser.add_argument("--collection-key", help="Zotero collection key.")
    init_parser.add_argument("--root", default=".", help="Repo path or literature directory. Defaults to the current repo.")
    init_parser.add_argument("--library-id", default="0", help="Zotero library id. Use 0 for the local user library.")
    init_parser.add_argument("--library-type", default="user", choices=["user", "group"], help="Zotero library type.")
    init_parser.add_argument("--api-base", help="Base URL for the local Zotero API.")
    init_parser.add_argument("--force", action="store_true", help="Overwrite scaffold files if they already exist.")
    init_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")

    sync_parser = subparsers.add_parser("sync", help="Run deterministic Zotero sync and refresh pending paper bundles.")
    sync_parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    sync_parser.add_argument("--api-base", help="Base URL for the local Zotero API.")
    sync_parser.add_argument("--verbose", action="store_true", help="Stream Marker output and emit more detailed sync logs.")
    sync_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")
    sync_parser.add_argument("--quiet", action="store_true", help="Suppress progress logs.")

    status_parser = subparsers.add_parser("status", help="Report deterministic workspace status and counts.")
    status_parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    status_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")

    collections_parser = subparsers.add_parser("list-collections", help="List available Zotero collections.")
    collections_parser.add_argument("--library-id", default="0", help="Zotero library id. Use 0 for the local user library.")
    collections_parser.add_argument("--library-type", default="user", choices=["user", "group"], help="Zotero library type.")
    collections_parser.add_argument("--api-base", help="Base URL for the local Zotero API.")
    collections_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")

    doctor_parser = subparsers.add_parser("doctor", help="Check local prerequisites and workspace configuration.")
    doctor_parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    doctor_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")

    distill_parser = subparsers.add_parser("distill", help="Distill pending paper bundles via parallel local `codex exec` workers.")
    distill_parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    distill_parser.add_argument("--jobs", type=int, default=10, help="Maximum parallel Codex workers. Defaults to 10.")
    distill_parser.add_argument("--limit", type=int, help="Optional maximum number of pending bundles to distill.")
    distill_parser.add_argument("--only", action="append", default=[], help="Optional Zotero item key to distill. May be passed multiple times.")
    distill_parser.add_argument("--verbose", action="store_true", help="Stream prefixed Codex worker output while distillation runs.")
    distill_parser.add_argument("--quiet", action="store_true", help="Suppress progress logs.")
    distill_parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")
    distill_parser.add_argument("--codex-bin", default="codex", help="Codex executable to invoke. Defaults to `codex` on PATH.")
    distill_parser.add_argument("--model", default="gpt-5.4", help=argparse.SUPPRESS)
    distill_parser.add_argument("--reasoning-effort", default="xhigh", choices=["minimal", "low", "medium", "high", "xhigh"], help=argparse.SUPPRESS)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)

        if args.command == "init":
            if bool(args.collection) == bool(args.collection_key):
                parser.error("Provide exactly one of <collection> or --collection-key for `autolit init`.")
            script_args = [args.root]
            if args.collection_key:
                script_args.extend(["--collection-key", args.collection_key])
            else:
                script_args.extend(["--collection", args.collection])
            script_args.extend(["--library-id", args.library_id, "--library-type", args.library_type])
            if args.api_base:
                script_args.extend(["--api-base", args.api_base])
            if args.force:
                script_args.append("--force")
            returncode, stdout, stderr = run_script_json("init_workspace.py", script_args)
            print_or_die(returncode, stdout, stderr)
            if args.json:
                print(stdout, end="")
                return 0
            payload = json.loads(stdout)
            print(f"Initialized literature workspace at {payload['root']}")
            print(f"Collection: {payload['collection_label']} ({payload['collection_key']})")
            return 0

        if args.command == "sync":
            script_args = ["--root", args.root]
            if args.api_base:
                script_args.extend(["--api-base", args.api_base])
            if args.verbose:
                script_args.append("--verbose")
            if args.quiet:
                script_args.append("--quiet")
            returncode, stdout, stderr = run_script_json("prepare_sync.py", script_args, passthrough_stderr=not args.quiet)
            print_or_die(returncode, stdout, stderr)
            if args.json:
                print(stdout, end="")
                return 0
            payload = json.loads(stdout)
            summary = payload["summary"]
            print(f"Collection: {payload['collection_key']}")
            print(
                f"Sync summary: {summary['collection_count']} papers, "
                f"{summary['converted']} converted, {summary['cache_hits']} cache hits, "
                f"{summary['pending']} pending, {summary['conversion_failures']} conversion failures."
            )
            if payload["pending_papers"]:
                print("Pending bundles:")
                for paper in payload["pending_papers"]:
                    print(f"- {paper['item_key']}: {paper['bundle_path']}")
            return 0

        if args.command == "status":
            returncode, stdout, stderr = run_script_json("status.py", ["--root", args.root])
            print_or_die(returncode, stdout, stderr)
            if args.json:
                print(stdout, end="")
                return 0
            payload = json.loads(stdout)
            counts = payload["counts"]
            print(f"Workspace: {payload['project_root']}")
            print(f"Collection: {payload['collection_key']}")
            print(
                "Counts: "
                f"active={counts['active']} archived={counts['archived']} missing_pdf={counts['missing_pdf']} "
                f"pending={counts['pending']} conversion_failures={counts['conversion_failures']} "
                f"ingest_failures={counts['ingest_failures']}"
            )
            if payload.get("last_ingest_at"):
                print(f"Last ingest: {payload['last_ingest_at']}")
            return 0

        if args.command == "list-collections":
            script_args = ["--library-id", args.library_id, "--library-type", args.library_type]
            if args.api_base:
                script_args.extend(["--api-base", args.api_base])
            returncode, stdout, stderr = run_script_json("list_collections.py", script_args)
            print_or_die(returncode, stdout, stderr)
            if args.json:
                print(stdout, end="")
                return 0
            collections = json.loads(stdout)
            for collection in collections:
                print(f"- {collection['path']} ({collection['key']})")
            return 0

        if args.command == "doctor":
            script_args = ["--root", args.root, "--json"]
            returncode, stdout, stderr = run_script_json("doctor.py", script_args)
            payload = json.loads(stdout) if stdout.strip() else {}
            if args.json:
                print(stdout, end="")
                return returncode
            if payload:
                for check in payload["checks"]:
                    status = "OK" if check["ok"] else "FAIL"
                    print(f"[{status}] {check['name']}: {check['detail']}")
                print()
                print(f"Overall: {'healthy' if payload['ok'] else 'issues found'}")
            return returncode

        if args.command == "distill":
            script_args = [
                "--root",
                args.root,
                "--jobs",
                str(args.jobs),
                "--codex-bin",
                args.codex_bin,
                "--model",
                args.model,
                "--reasoning-effort",
                args.reasoning_effort,
                "--json",
            ]
            if args.limit is not None:
                script_args.extend(["--limit", str(args.limit)])
            if args.verbose:
                script_args.append("--verbose")
            if args.quiet:
                script_args.append("--quiet")
            for item_key in args.only:
                script_args.extend(["--only", item_key])

            returncode, stdout, stderr = run_script_json(
                "distill_with_codex.py",
                script_args,
                passthrough_stderr=not args.quiet,
            )
            payload = json.loads(stdout) if stdout.strip() else {}
            if args.json:
                print(stdout, end="")
                return returncode
            if payload:
                summary = payload["summary"]
                print(f"Workspace: {payload['root']}")
                print(
                    f"Distill summary: {summary['selected']} selected, {summary['succeeded']} succeeded, "
                    f"{summary['failed']} failed, using {payload['jobs']} worker(s)."
                )
                print(f"Run logs: {payload['run_dir']}")
                if payload["processed"]:
                    print("Processed papers:")
                    for record in payload["processed"]:
                        outcome = "ok" if record["ok"] else "failed"
                        print(f"- {record['item_key']}: {outcome} ({record['log_path']})")
                return returncode
            detail = (stderr or stdout).strip()
            raise SystemExit(detail or returncode)

        parser.error(f"Unknown command: {args.command}")
        return 2
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
