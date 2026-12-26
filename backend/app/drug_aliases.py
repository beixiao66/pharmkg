"""可审计的药品别名映射：只使用已审核条目，只定位候选，不自动选择具体药品。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ALIAS_FILE = Path(__file__).resolve().parents[2] / "data" / "curated" / "drug_aliases.csv"
APPROVED = "approved"


@dataclass(frozen=True)
class AliasEntry:
    alias: str
    target_prefix: str
    source: str
    review_status: str


def normalize_alias(text: str) -> str:
    return "".join(text.split()).lower()


@lru_cache(maxsize=1)
def _load() -> tuple[AliasEntry, ...]:
    if not ALIAS_FILE.exists():
        return ()
    entries: list[AliasEntry] = []
    with ALIAS_FILE.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            entry = AliasEntry(
                alias=normalize_alias(row.get("alias") or ""),
                target_prefix=(row.get("target_prefix") or "").strip(),
                source=(row.get("source") or "").strip(),
                review_status=(row.get("review_status") or "").strip(),
            )
            if entry.alias and entry.target_prefix and entry.source:
                entries.append(entry)
    return tuple(entries)


def match_alias(query: str) -> list[AliasEntry]:
    """返回同名且已审核的映射；多行表示别名歧义，应由调用方全部列出。"""
    key = normalize_alias(query)
    return [entry for entry in _load()
            if entry.alias == key and entry.review_status == APPROVED]
