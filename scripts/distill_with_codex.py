#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from base import SkillError
from io_utils import ensure_dir, read_json, relative_to, utc_now_iso, write_json, write_text
from workspace import discover_workspace_root, ensure_workspace_layout, load_config


HEARTBEAT_SECONDS = 15.0


@dataclass(frozen=True)
class BundleSpec:
    item_key: str
    bundle_path: Path
    result_path: Path
    payload: dict[str, Any]


@dataclass(frozen=True)
class WorkerOutcome:
    item_key: str
    bundle_path: Path
    result_path: Path
    log_path: Path
    worker_dir: Path
    ok: bool
    error: str | None
    duration_seconds: float


def main() -> int:
    parser = argparse.ArgumentParser(description="Distill pending autolit paper bundles with local Codex workers.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or a nested directory inside the workspace.")
    parser.add_argument("--jobs", type=int, default=10, help="Maximum parallel Codex workers. Defaults to 10.")
    parser.add_argument("--limit", type=int, help="Optional maximum number of pending bundles to distill.")
    parser.add_argument("--only", action="append", default=[], help="Optional Zotero item key to distill. May be passed multiple times.")
    parser.add_argument("--codex-bin", default="codex", help="Codex executable to invoke. Defaults to `codex` on PATH.")
    parser.add_argument("--model", default="gpt-5.4", help="Codex model to use for each paper distiller.")
    parser.add_argument(
        "--reasoning-effort",
        default="xhigh",
        choices=["minimal", "low", "medium", "high", "xhigh"],
        help="Codex reasoning effort for each worker.",
    )
    parser.add_argument("--verbose", action="store_true", help="Stream prefixed Codex worker output while distillation runs.")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress logs.")
    parser.add_argument("--json", action="store_true", help="Emit the full JSON payload.")
    args = parser.parse_args()

    try:
        if args.jobs < 1:
            raise SkillError("--jobs must be at least 1.")
        if args.limit is not None and args.limit < 1:
            raise SkillError("--limit must be at least 1 when provided.")

        root = discover_workspace_root(Path(args.root))
        config = load_config(root)
        layout = ensure_workspace_layout(root, config)
        codex_path = resolve_codex_bin(args.codex_bin)
        contract_path = resolve_contract_path()

        selected_keys = {item_key.strip().upper() for item_key in args.only if item_key.strip()}
        bundles = collect_bundles(layout["state_dir"], root=root, only=selected_keys, limit=args.limit)
        run_dir = ensure_dir(layout["state_dir"] / "distill-runs" / make_run_id())
        workers_dir = ensure_dir(run_dir / "workers")

        if not bundles:
            payload = {
                "root": str(root),
                "run_dir": str(run_dir),
                "jobs": 0,
                "model": args.model,
                "reasoning_effort": args.reasoning_effort,
                "summary": {"selected": 0, "succeeded": 0, "failed": 0},
                "processed": [],
                "note": "No pending paper bundles matched the requested filters.",
            }
            write_json(run_dir / "summary.json", payload)
            emit_payload(payload, as_json=args.json)
            return 0

        worker_count = min(args.jobs, len(bundles))
        log(
            f"Starting distill run with {len(bundles)} bundle(s), {worker_count} worker(s), "
            f"model={args.model}, reasoning={args.reasoning_effort}.",
            quiet=args.quiet,
        )
        log(f"Run artifacts will be written to {run_dir}", quiet=args.quiet)

        processed: list[dict[str, Any]] = []
        succeeded = 0
        failed = 0

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = {}
            for spec in bundles:
                log_path = workers_dir / spec.item_key.lower() / "codex.log"
                log(
                    f"Launching distiller for {spec.item_key}. Log: {relative_to(log_path, root)}",
                    quiet=args.quiet,
                )
                future = executor.submit(
                    run_worker,
                    spec,
                    root=root,
                    codex_path=codex_path,
                    contract_path=contract_path,
                    workers_dir=workers_dir,
                    model=args.model,
                    reasoning_effort=args.reasoning_effort,
                    verbose=args.verbose,
                    quiet=args.quiet,
                )
                futures[future] = spec

            while futures:
                done, _ = wait(futures.keys(), timeout=HEARTBEAT_SECONDS, return_when=FIRST_COMPLETED)
                if not done:
                    active = ", ".join(sorted(futures[future].item_key for future in futures))
                    log(f"Still running {len(futures)} distiller(s): {active}", quiet=args.quiet)
                    continue

                for future in done:
                    spec = futures.pop(future)
                    try:
                        outcome = future.result()
                    except Exception as exc:  # pragma: no cover - defensive
                        outcome = WorkerOutcome(
                            item_key=spec.item_key,
                            bundle_path=spec.bundle_path,
                            result_path=spec.result_path,
                            log_path=workers_dir / spec.item_key.lower() / "codex.log",
                            worker_dir=workers_dir / spec.item_key.lower(),
                            ok=False,
                            error=f"Unexpected runner error: {exc}",
                            duration_seconds=0.0,
                        )

                    if outcome.ok:
                        log(
                            f"Distiller finished for {outcome.item_key} in {render_duration(outcome.duration_seconds)}. "
                            "Merging result.",
                            quiet=args.quiet,
                        )
                        merge_ok, merge_error = merge_and_finalize(root, outcome.result_path, outcome.item_key)
                        if merge_ok:
                            succeeded += 1
                            processed.append(
                                {
                                    "item_key": outcome.item_key,
                                    "ok": True,
                                    "log_path": relative_to(outcome.log_path, root),
                                    "worker_dir": relative_to(outcome.worker_dir, root),
                                }
                            )
                            log(f"Finalized {outcome.item_key}.", quiet=args.quiet)
                        else:
                            failed += 1
                            record_failure(root, outcome.item_key, merge_error)
                            processed.append(
                                {
                                    "item_key": outcome.item_key,
                                    "ok": False,
                                    "error": merge_error,
                                    "log_path": relative_to(outcome.log_path, root),
                                    "worker_dir": relative_to(outcome.worker_dir, root),
                                }
                            )
                            log(f"Merge/finalize failed for {outcome.item_key}: {merge_error}", quiet=args.quiet)
                    else:
                        failed += 1
                        record_failure(root, outcome.item_key, outcome.error or "Unknown distill failure.")
                        processed.append(
                            {
                                "item_key": outcome.item_key,
                                "ok": False,
                                "error": outcome.error,
                                "log_path": relative_to(outcome.log_path, root),
                                "worker_dir": relative_to(outcome.worker_dir, root),
                            }
                        )
                        log(f"Distiller failed for {outcome.item_key}: {outcome.error}", quiet=args.quiet)

        payload = {
            "root": str(root),
            "run_dir": str(run_dir),
            "jobs": worker_count,
            "model": args.model,
            "reasoning_effort": args.reasoning_effort,
            "summary": {
                "selected": len(bundles),
                "succeeded": succeeded,
                "failed": failed,
            },
            "processed": processed,
        }
        write_json(run_dir / "summary.json", payload)
        log(
            f"Distill complete: {succeeded} succeeded, {failed} failed. Logs: {run_dir}",
            quiet=args.quiet,
        )
        emit_payload(payload, as_json=args.json)
        return 0 if failed == 0 else 1
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted.\n")
    return 0


def resolve_contract_path() -> Path:
    return Path(files("references").joinpath("paper-distill-contract.md"))


def collect_bundles(state_dir: Path, *, root: Path, only: set[str], limit: int | None) -> list[BundleSpec]:
    bundle_dir = state_dir / "paper-bundles"
    if not bundle_dir.exists():
        return []

    bundles: list[BundleSpec] = []
    for bundle_path in sorted(bundle_dir.glob("*.json")):
        payload = read_json(bundle_path, default=None)
        if not isinstance(payload, dict):
            raise SkillError(f"Invalid bundle JSON: {bundle_path}")
        item_key = require_string(payload, "item_key").upper()
        payload["bundle_path"] = relative_to(bundle_path, root)
        if only and item_key not in only:
            continue
        result_path = resolve_workspace_path(root, require_string(payload, "result_path"))
        bundles.append(BundleSpec(item_key=item_key, bundle_path=bundle_path, result_path=result_path, payload=payload))
        if limit is not None and len(bundles) >= limit:
            break
    return bundles


def run_worker(
    spec: BundleSpec,
    *,
    root: Path,
    codex_path: str,
    contract_path: Path,
    workers_dir: Path,
    model: str,
    reasoning_effort: str,
    verbose: bool,
    quiet: bool,
) -> WorkerOutcome:
    worker_dir = ensure_dir(workers_dir / spec.item_key.lower())
    log_path = worker_dir / "codex.log"
    prompt_path = worker_dir / "prompt.txt"
    schema_path = worker_dir / "response-schema.json"
    response_path = worker_dir / "response.json"
    started = time.monotonic()

    try:
        prompt = build_prompt(spec.payload, contract_path=contract_path)
        write_text(prompt_path, prompt)
        write_json(schema_path, build_response_schema(spec.payload))

        command = [
            codex_path,
            "exec",
            "-C",
            str(root),
            "--skip-git-repo-check",
            "--ephemeral",
            "--color",
            "never",
            "-s",
            "read-only",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{reasoning_effort}"',
            "--output-schema",
            str(schema_path),
            "-o",
            str(response_path),
            "-",
        ]

        with log_path.open("w", encoding="utf-8") as log_handle:
            log_handle.write("$ " + " ".join(render_command_preview(command)) + "\n\n")
            log_handle.write(f"Bundle: {spec.bundle_path}\n")
            log_handle.write(f"Contract: {contract_path}\n")
            log_handle.write(f"Prompt file: {prompt_path}\n")
            log_handle.write(f"Schema file: {schema_path}\n")
            log_handle.write(f"Response file: {response_path}\n\n")

            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            if process.stdin is None or process.stdout is None:  # pragma: no cover - defensive
                raise SkillError("Failed to open Codex worker pipes.")
            process.stdin.write(prompt)
            process.stdin.close()

            for line in process.stdout:
                log_handle.write(line)
                log_handle.flush()
                if verbose and not quiet:
                    print(f"[{spec.item_key}] {line.rstrip()}", file=sys.stderr, flush=True)
            returncode = process.wait()

        duration = time.monotonic() - started
        if returncode != 0:
            return WorkerOutcome(
                item_key=spec.item_key,
                bundle_path=spec.bundle_path,
                result_path=spec.result_path,
                log_path=log_path,
                worker_dir=worker_dir,
                ok=False,
                error=f"`codex exec` exited with status {returncode}. See {log_path}.",
                duration_seconds=duration,
            )

        payload = load_response_json(response_path)
        validate_result_payload(payload, spec.payload)
        write_json(spec.result_path, payload)
        return WorkerOutcome(
            item_key=spec.item_key,
            bundle_path=spec.bundle_path,
            result_path=spec.result_path,
            log_path=log_path,
            worker_dir=worker_dir,
            ok=True,
            error=None,
            duration_seconds=duration,
        )
    except Exception as exc:
        return WorkerOutcome(
            item_key=spec.item_key,
            bundle_path=spec.bundle_path,
            result_path=spec.result_path,
            log_path=log_path,
            worker_dir=worker_dir,
            ok=False,
            error=str(exc),
            duration_seconds=time.monotonic() - started,
        )


def merge_and_finalize(root: Path, result_path: Path, item_key: str) -> tuple[bool, str | None]:
    merge_command = [
        sys.executable,
        str(Path(__file__).with_name("merge_paper_result.py")),
        "--root",
        str(root),
        "--result-path",
        str(result_path),
    ]
    merged = subprocess.run(merge_command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if merged.returncode != 0:
        return False, (merged.stderr or merged.stdout).strip() or "merge_paper_result.py failed."

    finalize_command = [
        sys.executable,
        str(Path(__file__).with_name("finalize_paper.py")),
        "--root",
        str(root),
        "--item-key",
        item_key,
    ]
    finalized = subprocess.run(finalize_command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if finalized.returncode != 0:
        return False, (finalized.stderr or finalized.stdout).strip() or "finalize_paper.py failed."
    return True, None


def record_failure(root: Path, item_key: str, error: str) -> None:
    command = [
        sys.executable,
        str(Path(__file__).with_name("finalize_paper.py")),
        "--root",
        str(root),
        "--item-key",
        item_key,
        "--error",
        error,
        "--keep-artifacts-on-error",
    ]
    subprocess.run(command, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def build_response_schema(bundle: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "item_key",
            "paper_label",
            "citation_key",
            "paper_page_path",
            "paper_page_content",
            "evidence_rows",
            "log_entry",
        ],
        "properties": {
            "item_key": {"type": "string", "const": require_string(bundle, "item_key")},
            "paper_label": {"type": "string", "const": require_string(bundle, "paper_label")},
            "citation_key": {"type": "string", "const": require_string(bundle, "citation_key")},
            "paper_page_path": {"type": "string", "const": require_string(bundle, "paper_page_path")},
            "paper_page_content": {"type": "string", "minLength": 1},
            "evidence_rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["concept", "claim", "method", "outcome", "evidence", "pages"],
                    "properties": {
                        "concept": {"type": "string", "minLength": 1},
                        "claim": {"type": "string", "minLength": 1},
                        "method": {"type": "string", "minLength": 1},
                        "outcome": {"type": "string", "minLength": 1},
                        "evidence": {"type": "string", "minLength": 1},
                        "pages": {"type": "string", "minLength": 1},
                    },
                },
            },
            "log_entry": {"type": "string", "minLength": 1},
        },
    }


def build_prompt(bundle: dict[str, Any], *, contract_path: Path) -> str:
    candidate_concepts = bundle.get("candidate_concept_paths") or []
    candidate_lines = "\n".join(f"- {path}" for path in candidate_concepts) if candidate_concepts else "- (none)"
    return (
        "You are distilling exactly one paper bundle for an autolit literature workspace.\n\n"
        "Current working directory is the workspace root.\n"
        "Do not edit files.\n"
        "Do not spawn subagents.\n"
        "Do not browse the web.\n"
        "Return only a JSON object matching the provided schema.\n\n"
        "Read and follow this contract file first:\n"
        f"- {contract_path}\n\n"
        "Then read the bundle JSON and the files it points to:\n"
        f"- {require_string(bundle, 'bundle_path')}\n"
        f"- {require_string(bundle, 'paper_markdown_path')}\n"
        f"- {require_string(bundle, 'metadata_path')}\n"
        f"- {require_string(bundle, 'evidence_matrix_path')}\n"
        f"- {require_string(bundle, 'index_path')}\n"
        f"- {require_string(bundle, 'log_path')}\n"
        "Candidate concept files you may consult for naming consistency only:\n"
        f"{candidate_lines}\n\n"
        "Bundle JSON:\n"
        f"{json.dumps(bundle, indent=2, sort_keys=True)}\n"
    )


def validate_result_payload(payload: Any, bundle: dict[str, Any]) -> None:
    if not isinstance(payload, dict):
        raise SkillError("Codex distiller did not return a JSON object.")
    for key in ("item_key", "paper_label", "citation_key", "paper_page_path", "paper_page_content", "evidence_rows", "log_entry"):
        if key not in payload:
            raise SkillError(f"Codex distiller response is missing '{key}'.")
    for key in ("item_key", "paper_label", "citation_key", "paper_page_path", "paper_page_content", "log_entry"):
        if not isinstance(payload[key], str) or not payload[key].strip():
            raise SkillError(f"Codex distiller returned an invalid '{key}'.")

    if payload["item_key"] != bundle["item_key"]:
        raise SkillError("Codex distiller returned the wrong item_key.")
    if payload["paper_label"] != bundle["paper_label"]:
        raise SkillError("Codex distiller returned the wrong paper_label.")
    if payload["citation_key"] != bundle["citation_key"]:
        raise SkillError("Codex distiller returned the wrong citation_key.")
    if payload["paper_page_path"] != bundle["paper_page_path"]:
        raise SkillError("Codex distiller returned the wrong paper_page_path.")

    paper_page_content = payload["paper_page_content"]
    if not paper_page_content.startswith("---\n"):
        raise SkillError("paper_page_content must start with YAML frontmatter.")
    for snippet in (
        f"item_key: {bundle['item_key']}",
        f"citation_key: {bundle['citation_key']}",
        f"# {bundle['paper_label']}",
    ):
        if snippet not in paper_page_content:
            raise SkillError(f"paper_page_content is missing required content: {snippet}")
    if not re.search(r"(?m)^status:\s*\S.+$", paper_page_content):
        raise SkillError("paper_page_content is missing a non-empty status field in YAML frontmatter.")

    evidence_rows = payload["evidence_rows"]
    if not isinstance(evidence_rows, list):
        raise SkillError("evidence_rows must be a list.")
    for index, row in enumerate(evidence_rows, start=1):
        if not isinstance(row, dict):
            raise SkillError(f"evidence_rows[{index}] must be an object.")
        for key in ("concept", "claim", "method", "outcome", "evidence", "pages"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise SkillError(f"evidence_rows[{index}].{key} must be a non-empty string.")


def load_response_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise SkillError(f"Codex distiller did not write a response file: {path}")
    raw = path.read_text(encoding="utf-8").strip()
    if raw.startswith("```"):
        raw = strip_fences(raw)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SkillError(f"Codex distiller response was not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SkillError("Codex distiller response must decode to a JSON object.")
    return payload


def strip_fences(raw: str) -> str:
    lines = raw.splitlines()
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].startswith("```"):
        return "\n".join(lines[1:-1]).strip()
    return raw


def resolve_codex_bin(codex_bin: str) -> str:
    resolved = shutil.which(codex_bin)
    if resolved:
        return resolved
    candidate = Path(codex_bin).expanduser()
    if candidate.exists():
        return str(candidate.resolve())
    raise SkillError(f"Could not resolve Codex executable: {codex_bin}")


def resolve_workspace_path(root: Path, raw: str) -> Path:
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def require_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SkillError(f"Expected non-empty string for '{key}'.")
    return value


def make_run_id() -> str:
    return utc_now_iso().replace(":", "").replace("+00:00", "Z")


def render_duration(seconds: float) -> str:
    rounded = int(round(seconds))
    minutes, secs = divmod(rounded, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m{secs:02d}s"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def render_command_preview(command: list[str]) -> list[str]:
    preview = list(command[:-1])
    preview.append("<prompt-via-stdin>")
    return preview


def emit_payload(payload: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2))
        return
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
    elif payload.get("note"):
        print(payload["note"])


def log(message: str, *, quiet: bool) -> None:
    if quiet:
        return
    print(message, file=sys.stderr, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
