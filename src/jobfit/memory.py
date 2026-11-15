"""Persistence of previously recommended openings, with fuzzy matching.

A SeenStore serializes recommendations to a JSON file and answers the
question "have we already recommended something like this at this
company?". Company matching normalizes away legal suffixes; role
matching is a fuzzy ratio so reworded titles still hit.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass

# Minimum difflib ratio for two role titles to count as the same job.
ROLE_MATCH_RATIO = 0.80

# Legal-form suffixes stripped before comparing company names.
_COMPANY_SUFFIXES = ("gmbh", "ag", "ltd", "inc", "sa", "srl", "aps")


@dataclass
class SeenEntry:
    """One previously recommended opening."""

    company: str
    role: str
    url: str
    date: str
    score: int
    output_dir: str


def _normalize_company(name: str) -> str:
    """Casefolded name with punctuation and legal suffixes removed."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in name.casefold())
    words = cleaned.split()
    while words and words[-1] in _COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words)


def _normalize_role(role: str) -> str:
    """Casefolded role with punctuation collapsed to spaces."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in role.casefold())
    return " ".join(cleaned.split())


class SeenStore:
    """JSON-backed record of previously recommended openings."""

    def __init__(self, path):
        self.path = path
        self._entries: list[SeenEntry] = []
        if path.exists():
            self._entries = self._load()

    def _load(self) -> list[SeenEntry]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Corrupt memory file {self.path}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("seen"), list):
            raise ValueError(
                f"Corrupt memory file {self.path}: expected {{'seen': [...]}}"
            )
        return [SeenEntry(**item) for item in data["seen"]]

    def find_match(self, company: str, role: str) -> SeenEntry | None:
        """First entry with matching company and fuzzy-matching role.

        Company match requires equal normalized names; role match requires
        a SequenceMatcher ratio >= 0.80 on the normalized title or on its
        word-sorted form, so "Analyst, Widget Operations" matches an
        earlier "Widget Operations Analyst" re-post.
        """
        target_company = _normalize_company(company)
        target_role = _normalize_role(role)
        # Word-sorted variant catches re-postings that only reorder words.
        target_words = " ".join(sorted(target_role.split()))
        for entry in self._entries:
            if _normalize_company(entry.company) != target_company:
                continue
            seen_role = _normalize_role(entry.role)
            seen_words = " ".join(sorted(seen_role.split()))
            matcher = difflib.SequenceMatcher
            if (
                matcher(None, target_role, seen_role).ratio() >= ROLE_MATCH_RATIO
                or matcher(None, target_words, seen_words).ratio() >= ROLE_MATCH_RATIO
            ):
                return entry
        return None

    def record(self, entry: SeenEntry) -> None:
        """Append an entry and persist, skipping fuzzy duplicates so
        re-running with --keep-seen cannot pile up repeat entries."""
        if self.find_match(entry.company, entry.role) is None:
            self._entries.append(entry)
        self._persist()

    def all(self) -> list[SeenEntry]:
        """Snapshot of every recorded entry, oldest first."""
        return list(self._entries)

    def _persist(self) -> None:
        payload = {"seen": [asdict(e) for e in self._entries]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
