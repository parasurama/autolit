#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from base import SkillError
from io_utils import read_json, write_text
from workspace import discover_workspace_root, ensure_dir, ensure_workspace_layout, load_config


TABLE_HEADER = (
    "# Evidence Matrix\n\n"
    "| Paper | Citation Key | Concept | Claim | Method | Outcome | Evidence | Pages |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge one paper-distill result into the literature wiki.")
    parser.add_argument("--root", default=".", help="Repo root, literature directory, or nested path inside the workspace.")
    parser.add_argument("--result-path", required=True, help="Path to the paper result JSON, relative to the workspace or absolute.")
    args = parser.parse_args()

    try:
        root = discover_workspace_root(Path(args.root))
        config = load_config(root)
        layout = ensure_workspace_layout(root, config)
        result_path = resolve_workspace_path(root, args.result_path)
        result = read_json(result_path)
        if not result:
            raise SkillError(f"Missing or empty result file: {result_path}")

        item_key = require_string(result, "item_key")
        paper_page_path = resolve_workspace_path(root, require_string(result, "paper_page_path"))
        paper_page_content = require_string(result, "paper_page_content")
        paper_label = require_string(result, "paper_label")
        citation_key = require_string(result, "citation_key")

        write_text(paper_page_path, paper_page_content if paper_page_content.endswith("\n") else paper_page_content + "\n")

        merge_evidence_matrix(
            layout["evidence_path"],
            item_key=item_key,
            paper_label=paper_label,
            paper_page_path=require_string(result, "paper_page_path"),
            citation_key=citation_key,
            rows=result.get("evidence_rows", []),
        )
        merge_index(layout["index_path"], paper_label=paper_label, paper_page_path=require_string(result, "paper_page_path"))

        log_entry = require_string(result, "log_entry")
        merge_log(layout["log_path"], log_entry)

        print(
            json.dumps(
                {
                    "root": str(root),
                    "item_key": item_key,
                    "result_path": str(result_path),
                    "paper_page_path": str(paper_page_path),
                },
                indent=2,
            )
        )
    except SkillError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


def require_string(payload: dict, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SkillError(f"Expected non-empty string for '{key}' in paper distill result.")
    return value


def resolve_workspace_path(root: Path, raw: str) -> Path:
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def merge_evidence_matrix(
    matrix_path: Path,
    *,
    item_key: str,
    paper_label: str,
    paper_page_path: str,
    citation_key: str,
    rows: list[dict],
) -> None:
    existing_lines = matrix_path.read_text(encoding="utf-8").splitlines() if matrix_path.exists() else TABLE_HEADER.splitlines()
    marker = f"-{item_key.lower()}.md)"
    kept_rows: list[str] = []
    for line in existing_lines:
        if not line.startswith("|"):
            continue
        if line.startswith("| Paper ") or line.startswith("| --- "):
            continue
        if marker in line:
            continue
        if line.strip():
            kept_rows.append(line)

    rendered_rows = [
        render_matrix_row(
            paper_label=paper_label,
            paper_page_path=paper_page_path,
            citation_key=citation_key,
            row=row,
        )
        for row in rows
    ]
    body = "\n".join([*kept_rows, *rendered_rows]).strip()
    content = TABLE_HEADER + (body + "\n" if body else "")
    write_text(matrix_path, content)


def render_matrix_row(*, paper_label: str, paper_page_path: str, citation_key: str, row: dict) -> str:
    return "| " + " | ".join(
        [
            escape_table(f"[{paper_label}]({paper_page_path.removeprefix('wiki/')})"),
            escape_table(citation_key),
            escape_table(string_or_empty(row.get("concept"))),
            escape_table(string_or_empty(row.get("claim"))),
            escape_table(string_or_empty(row.get("method"))),
            escape_table(string_or_empty(row.get("outcome"))),
            escape_table(string_or_empty(row.get("evidence"))),
            escape_table(string_or_empty(row.get("pages"))),
        ]
    ) + " |"


def merge_index(index_path: Path, *, paper_label: str, paper_page_path: str) -> None:
    content = index_path.read_text(encoding="utf-8") if index_path.exists() else "# Project Index\n"
    entry = f"  - [{paper_label}]({paper_page_path.removeprefix('wiki/')})"
    marker = f"-{Path(paper_page_path).stem.split('-')[-1]}.md)"
    lines = content.splitlines()
    lines = [line for line in lines if not (line.startswith("  - [") and marker in line)]
    if entry in lines:
        write_text(index_path, "\n".join(lines).rstrip() + "\n")
        return

    papers_line = "- Papers: [papers](papers)"
    section_line = "- Paper pages:"
    if section_line not in lines:
        insertion_index = lines.index(papers_line) + 1 if papers_line in lines else len(lines)
        lines.insert(insertion_index, section_line)
        lines.insert(insertion_index + 1, entry)
    else:
        section_index = lines.index(section_line)
        insert_at = section_index + 1
        while insert_at < len(lines) and lines[insert_at].startswith("  - "):
            insert_at += 1
        lines.insert(insert_at, entry)
    write_text(index_path, "\n".join(lines).rstrip() + "\n")


def merge_log(log_path: Path, log_entry: str) -> None:
    content = log_path.read_text(encoding="utf-8") if log_path.exists() else "# Project Log\n"
    lines = content.splitlines()
    if log_entry in lines:
        return
    if lines and lines[-1].strip():
        lines.append("")
    lines.append(log_entry)
    write_text(log_path, "\n".join(lines).rstrip() + "\n")


def escape_table(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def string_or_empty(value: object) -> str:
    return value if isinstance(value, str) else ""


if __name__ == "__main__":
    raise SystemExit(main())
