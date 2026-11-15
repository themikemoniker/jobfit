"""Persistence of previously recommended openings, with fuzzy matching.

A SeenStore serializes recommendations to a JSON file and answers the
question "have we already recommended something like this at this
company?". Company matching normalizes away legal suffixes. Role matching
tolerates reordered words, synonyms and typos, but not a changed word:
"Backend Engineer" and "Senior Data Engineer" on one team are different jobs.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass

# Minimum difflib ratio for two title words to count as one word with a typo.
WORD_TYPO_RATIO = 0.80

# Words shorter than this must match exactly; short words are too easy to confuse.
_TYPO_MIN_LENGTH = 4

# Words that name the same thing in job titles, mapped to one spelling.
_ROLE_SYNONYMS = {"developer": "engineer", "dev": "engineer", "sr": "senior", "jr": "junior"}

# Gender markers that European postings append, e.g. "(m/f/d)" or "(m/w/x)".
_GENDER_MARKERS = {"m", "f", "d", "w", "x"}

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


def _role_words(role: str) -> list[str]:
    """Sorted title words with synonyms unified and gender markers dropped."""
    words = (_ROLE_SYNONYMS.get(w, w) for w in _normalize_role(role).split())
    return sorted(w for w in words if w not in _GENDER_MARKERS)


def _same_role(a: str, b: str) -> bool:
    """True when both titles have the same words, in any order, allowing typos.

    Every word must pair with one word of the other title: equal, or a typo of
    it (long words only). An added or swapped word makes a different job.
    """
    left, right = _role_words(a), _role_words(b)
    if len(left) != len(right):
        return False
    unmatched = list(right)
    for word in left:
        if word in unmatched:
            unmatched.remove(word)
            continue
        typo = next(
            (
                other
                for other in unmatched
                if min(len(word), len(other)) >= _TYPO_MIN_LENGTH
                and difflib.SequenceMatcher(None, word, other).ratio() >= WORD_TYPO_RATIO
            ),
            None,
        )
        if typo is None:
            return False
        unmatched.remove(typo)
    return True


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
        """First entry at the same company whose role is the same job.

        Company match requires equal normalized names. Role match ignores word
        order, punctuation, gender markers and typos, and treats developer and
        engineer as one word, so a reworded re-posting still hits.
        """
        target_company = _normalize_company(company)
        for entry in self._entries:
            if _normalize_company(entry.company) == target_company and _same_role(role, entry.role):
                return entry
        return None

    def record(self, entry: SeenEntry) -> None:
        """Append an entry and persist, skipping a posting already recorded.

        A posting is identified by its URL. Without a URL it falls back to
        company plus normalized title. Distinct postings that share a title
        are all kept, so --keep-seen reruns cannot pile up repeat entries
        while each recommendation stays on record.
        """
        if not any(self._same_posting(entry, seen) for seen in self._entries):
            self._entries.append(entry)
        self._persist()

    @staticmethod
    def _same_posting(a: SeenEntry, b: SeenEntry) -> bool:
        if _normalize_company(a.company) != _normalize_company(b.company):
            return False
        if a.url and b.url:
            return a.url == b.url
        return _normalize_role(a.role) == _normalize_role(b.role)

    def all(self) -> list[SeenEntry]:
        """Snapshot of every recorded entry, oldest first."""
        return list(self._entries)

    def _persist(self) -> None:
        payload = {"seen": [asdict(e) for e in self._entries]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
