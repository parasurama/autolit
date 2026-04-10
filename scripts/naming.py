#!/usr/bin/env python3
from __future__ import annotations

import re
from typing import Any


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return slug or "untitled"


def title_words(value: str, max_words: int = 8) -> list[str]:
    words = re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z0-9]+)?", value)
    return words[:max_words] or ["Untitled"]


def first_author_last_name(authors: list[str]) -> str:
    if not authors:
        return "Unknown"
    author = authors[0].strip()
    if not author:
        return "Unknown"
    if "," in author:
        return author.split(",", 1)[0].strip() or "Unknown"
    parts = [part for part in re.split(r"\s+", author) if part]
    return parts[-1] if parts else "Unknown"


def paper_short_title(title: str, max_words: int = 8) -> str:
    return " ".join(title_words(title, max_words=max_words))


def paper_label(title: str, authors: list[str], year: str | None, max_words: int = 8) -> str:
    year_label = year or "n.d."
    return f"{first_author_last_name(authors)} {year_label} - {paper_short_title(title, max_words=max_words)}"


def paper_slug(title: str, authors: list[str], year: str | None, item_key: str, max_words: int = 8) -> str:
    year_slug = (year or "nd").strip() or "nd"
    return (
        f"{slugify(first_author_last_name(authors))}-"
        f"{slugify(year_slug)}-"
        f"{slugify(paper_short_title(title, max_words=max_words))}-"
        f"{item_key.lower()}"
    )


def paper_page_path(layout: dict[str, Any], paper: dict[str, Any]):
    return layout["papers_dir"] / f"{paper_slug(paper['title'], paper['authors'], paper.get('year'), paper['item_key'])}.md"


def source_snapshot_name(paper: dict[str, Any]) -> str:
    return paper_slug(paper["title"], paper["authors"], paper.get("year"), paper["item_key"])
