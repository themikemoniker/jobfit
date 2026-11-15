"""Job-opening data model and JSON (de)serialization.

Defines the canonical JobOpening record shared by every other jobfit module,
plus helpers to load/save opening collections and to slugify text for
filesystem-safe output directory names.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

# Canonical field order; used for defaults on load and on dump.
_FIELDS = ("id", "title", "company", "url", "location", "description")

_SLUG_INVALID = re.compile(r"[^a-z0-9]+")
_SLUG_EDGES = re.compile(r"^-+|-+$")


@dataclass
class JobOpening:
    """A single job posting as used across the jobfit pipeline."""

    id: str
    title: str
    company: str
    url: str
    location: str
    description: str


def _opening_from(raw: object) -> JobOpening:
    """Build a JobOpening from a JSON object, defaulting optional fields.

    title and company are required; everything else defaults to "".
    """
    if not isinstance(raw, dict):
        raise ValueError(f"opening entry must be an object, got {type(raw).__name__}")
    values = {field: raw.get(field, "") for field in _FIELDS}
    for required in ("title", "company"):
        if not values[required]:
            raise ValueError(f"opening entry missing required key: {required!r}")
    # Coerce ids that arrive as numbers (e.g. Greenhouse ids) to str.
    values["id"] = str(values["id"])
    return JobOpening(**values)


def load_openings(path: str) -> list[JobOpening]:
    """Read openings from a JSON file.

    Accepts either {"openings": [...]} or a bare [...]. Raises ValueError on
    malformed JSON or an unexpected top-level structure.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("openings")
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a list of openings or {{'openings': [...]}}")
    return [_opening_from(item) for item in data]


def dump_openings(openings: list[JobOpening], path: str) -> None:
    """Write openings to a JSON file as {"openings": [...]}."""
    payload = {"openings": [asdict(o) for o in openings]}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def slugify(text: str) -> str:
    """Lowercase alphanumeric slug with single dashes; safe as a directory name."""
    slug = _SLUG_INVALID.sub("-", text.lower())
    return _SLUG_EDGES.sub("", slug)
