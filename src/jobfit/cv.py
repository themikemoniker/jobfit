"""CV loading and structural validation.

`load_cv` parses a CV JSON file into a dict; `validate_cv` returns a list
of human-readable problems (missing required keys, malformed sections).
An empty list means the CV is structurally valid.
"""

from __future__ import annotations

import json
from pathlib import Path

# Top-level keys a CV must carry. Every other section is optional: the
# renderer skips empty or absent sections, and the tailor keeps whatever
# the input had. See examples/cv.example.json for the full format.
REQUIRED_TOP_KEYS = (
    "contact",
    "experience",
)


def load_cv(path: str | Path) -> dict:
    """Read a CV JSON file and return it as a dict.

    Raises ValueError when the file is not valid JSON or the top level
    is not an object (json.JSONDecodeError already subclasses ValueError).
    """
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"CV file must contain a JSON object: {path}")
    return data


def validate_cv(cv: dict) -> list[str]:
    """Return a list of validation errors; [] means the CV is valid.

    Checks required top-level keys plus the nested structure the
    renderer and tailor guards depend on: contact.name, each experience
    entry's org/roles and each role's title/dates/bullets, and each
    education entry's degree/institution. Nested checks run only on
    sections that are present. Error strings always name the offending
    key and its position so tailored-CV failures are greppable.
    """
    errors: list[str] = []

    for key in REQUIRED_TOP_KEYS:
        if key not in cv:
            errors.append(f"missing top-level key: {key}")

    contact = cv.get("contact")
    if isinstance(contact, dict):
        if not contact.get("name"):
            errors.append("contact: missing key: name")
    elif contact is not None:
        errors.append("contact: expected an object")

    for i, exp in enumerate(cv.get("experience") or []):
        if not isinstance(exp, dict):
            errors.append(f"experience[{i}]: expected an object")
            continue
        for key in ("org", "roles"):
            if not exp.get(key):
                errors.append(f"experience[{i}]: missing key: {key}")
        for j, role in enumerate(exp.get("roles") or []):
            if not isinstance(role, dict):
                errors.append(f"experience[{i}].roles[{j}]: expected an object")
                continue
            for key in ("title", "dates", "bullets"):
                if key not in role:
                    errors.append(f"experience[{i}].roles[{j}]: missing key: {key}")

    for i, edu in enumerate(cv.get("education") or []):
        if not isinstance(edu, dict):
            errors.append(f"education[{i}]: expected an object")
            continue
        for key in ("degree", "institution"):
            if not edu.get(key):
                errors.append(f"education[{i}]: missing key: {key}")

    return errors
