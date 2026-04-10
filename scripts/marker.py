#!/usr/bin/env python3
from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from base import SkillError
from io_utils import ensure_dir, sha256_path

DEFAULT_MARKER_LLM_SERVICE = "marker.services.openai.OpenAIService"
DEFAULT_MARKER_OPENAI_MODEL = "gpt-5.4-mini"


def fingerprint(paper: dict[str, Any]) -> str:
    attachment_key = paper.get("attachment_key")
    attachment_version = paper.get("attachment_version")
    attachment_date_modified = paper.get("attachment_date_modified")
    attachment_path = paper.get("attachment_path")
    if attachment_key and attachment_version and attachment_date_modified:
        return f"{attachment_key}:{attachment_version}:{attachment_date_modified}"
    if attachment_key and attachment_path and attachment_path.exists():
        return f"{attachment_key}:{sha256_path(attachment_path)}"
    raise SkillError(f"Unable to fingerprint attachment for {paper['item_key']}")


def marker_convert(
    pdf_path: Path,
    output_dir: Path,
    *,
    local_command: str,
    openai_api_key: str | None,
    llm_service: str = DEFAULT_MARKER_LLM_SERVICE,
    openai_model: str = DEFAULT_MARKER_OPENAI_MODEL,
    command_cwd: Path | None = None,
    verbose: bool = False,
) -> dict[str, Any]:
    return marker_convert_local(
        pdf_path,
        output_dir,
        local_command=local_command,
        openai_api_key=openai_api_key,
        llm_service=llm_service,
        openai_model=openai_model,
        command_cwd=command_cwd,
        verbose=verbose,
    )


def marker_convert_local(
    pdf_path: Path,
    output_dir: Path,
    *,
    local_command: str,
    openai_api_key: str | None = None,
    llm_service: str = DEFAULT_MARKER_LLM_SERVICE,
    openai_model: str = DEFAULT_MARKER_OPENAI_MODEL,
    command_cwd: Path | None = None,
    verbose: bool = False,
) -> dict[str, Any]:
    ensure_dir(output_dir)
    base_command, resolved_command = resolve_marker_command(local_command, command_cwd)
    command = build_marker_command(base_command, pdf_path, output_dir)
    metadata: dict[str, Any] = {
        "local_command": local_command,
        "resolved_command": resolved_command,
        "llm_enabled": False,
    }

    if openai_api_key:
        llm_command = [
            *command,
            "--use_llm",
            f"--llm_service={llm_service}",
            "--openai_api_key",
            openai_api_key,
            "--openai_model",
            openai_model,
        ]
        try:
            run_marker_command(llm_command, cwd=command_cwd, verbose=verbose)
            metadata["llm_enabled"] = True
            metadata["llm_service"] = llm_service
            metadata["openai_model"] = openai_model
        except FileNotFoundError as exc:
            raise SkillError(f"Local marker command not found: {resolved_command}") from exc
        except subprocess.CalledProcessError as exc:
            metadata["llm_fallback_error"] = marker_failure_details(exc, verbose)
            clear_marker_output(output_dir)
            try:
                run_marker_command(command, cwd=command_cwd, verbose=verbose)
            except subprocess.CalledProcessError as fallback_exc:
                raise SkillError(
                    "Local marker conversion failed with and without LLM support: "
                    f"{marker_failure_details(fallback_exc, verbose)}"
                ) from fallback_exc
    else:
        try:
            run_marker_command(command, cwd=command_cwd, verbose=verbose)
        except FileNotFoundError as exc:
            raise SkillError(f"Local marker command not found: {resolved_command}") from exc
        except subprocess.CalledProcessError as exc:
            raise SkillError(f"Local marker conversion failed: {marker_failure_details(exc, verbose)}") from exc

    markdown_files = sorted(output_dir.rglob("*.md"))
    if not markdown_files:
        raise SkillError("Local marker conversion did not produce a markdown file.")
    markdown_path = markdown_files[0]
    if markdown_path.parent != output_dir:
        flatten_marker_export(markdown_path, output_dir)
    elif markdown_path.name != "paper.md":
        shutil.copy2(markdown_path, output_dir / "paper.md")
    shutil.rmtree(output_dir / "_marker_input", ignore_errors=True)
    return {
        "backend": "local",
        "markdown": (output_dir / "paper.md").read_text(encoding="utf-8"),
        "metadata": metadata,
        "parse_quality_score": None,
        "page_count": None,
        "images": {},
    }


def clear_marker_output(output_dir: Path) -> None:
    for child in output_dir.iterdir():
        if child.name == "input.pdf":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def run_marker_command(command: list[str], *, cwd: Path | None, verbose: bool) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    if verbose:
        return subprocess.run(command, check=True, cwd=cwd)
    return subprocess.run(command, check=True, capture_output=True, text=True, cwd=cwd)


def marker_failure_details(exc: subprocess.CalledProcessError, verbose: bool) -> str:
    if not verbose:
        details = (exc.stderr or exc.stdout or "").strip()
        if details:
            return details
    return f"command exited with status {exc.returncode}"


def flatten_marker_export(markdown_path: Path, output_dir: Path) -> None:
    export_dir = markdown_path.parent
    for child in export_dir.iterdir():
        if child == markdown_path:
            continue
        if child.name.endswith("_meta.json"):
            continue
        target = output_dir / child.name
        if child.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(child, target)
        else:
            shutil.copy2(child, target)
    shutil.copy2(markdown_path, output_dir / "paper.md")
    shutil.rmtree(export_dir, ignore_errors=True)


def resolve_marker_command(local_command: str, command_cwd: Path | None) -> tuple[list[str], str]:
    tokens = shlex.split(local_command)
    if not tokens:
        raise SkillError("Marker local_command cannot be empty.")

    candidates = marker_command_candidates(tokens, command_cwd)
    for candidate in candidates:
        executable = candidate[0]
        if "/" in executable or "\\" in executable:
            if command_cwd and not Path(executable).is_absolute():
                candidate_path = command_cwd / executable
            else:
                candidate_path = Path(executable)
            if candidate_path.exists():
                return candidate, " ".join(candidate)
            continue
        if shutil.which(executable):
            return candidate, " ".join(candidate)

    attempted = ", ".join(" ".join(candidate) for candidate in candidates)
    raise SkillError(f"Could not find a usable Marker command. Attempted: {attempted}")


def marker_command_candidates(tokens: list[str], command_cwd: Path | None) -> list[list[str]]:
    candidates: list[list[str]] = []
    if len(tokens) == 1 and tokens[0] in {"marker", "marker_single"} and command_cwd:
        command_name = tokens[0]
        for relative_command in (
            f".venv/bin/{command_name}",
            f".venv/Scripts/{command_name}",
            f".venv/Scripts/{command_name}.exe",
        ):
            if (command_cwd / relative_command).exists():
                candidates.append([relative_command])
        if (command_cwd / "pyproject.toml").exists() or (command_cwd / "uv.lock").exists():
            candidates.append(["uv", "run", command_name])
    candidates.append(tokens)

    deduped: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for candidate in candidates:
        key = tuple(candidate)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)
    return deduped


def build_marker_command(base_command: list[str], pdf_path: Path, output_dir: Path) -> list[str]:
    executable_name = Path(base_command[0]).name
    if executable_name.startswith("marker_single"):
        return [
            *base_command,
            str(pdf_path),
            "--output_dir",
            str(output_dir),
            "--output_format",
            "markdown",
        ]

    input_dir = ensure_dir(output_dir / "_marker_input")
    staged_pdf = input_dir / pdf_path.name
    shutil.copy2(pdf_path, staged_pdf)
    return [
        *base_command,
        str(input_dir),
        "--output_dir",
        str(output_dir),
    ]
