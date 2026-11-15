"""Tailor a CV to a single job opening via an LLM, with anti-fabrication guards.

The LLM may reword, reorder, tighten or drop CV content, but must never invent
facts. :func:`validation_guards` verifies the hard invariants (employers, role
dates, education, contact name) so the caller can reject bad output.
"""

from __future__ import annotations

import json
from collections import Counter

from jobfit.llm import extract_json, run_llm

_PROMPT_TEMPLATE = """\
You are an expert CV tailor. Adapt the candidate's CV (JSON, schema below) to \
the given job opening so it emphasises the most relevant experience, skills \
and profile wording.

Allowed: rewording, reordering, tightening, dropping irrelevant sections or \
bullets, and re-emphasising existing achievements for this role.

Keywords: hiring systems filter on the words the opening uses. Where the CV \
already shows a skill, tool or kind of work that the opening asks for, name it \
with the opening's own wording (for example "data pipelines" instead of "ETL \
jobs", or "stakeholder management" instead of "working with teams"), and make \
sure it appears in the profile or skills. Never add a skill, tool or keyword \
the CV does not already support.

Strictly forbidden: inventing or altering employers, job titles, dates, \
tools, numbers, qualifications, publications or personal details. Every fact \
in your output must be traceable to the input CV.

Return ONLY the tailored CV as a single JSON object with the SAME schema and \
the same top-level keys as the input (keep a key with an empty list/value if \
you drop everything in it). No markdown fences, no prose before or after.

=== CV (JSON) ===
{cv_json}

=== JOB OPENING ===
Title: {title}
Company: {company}
Location: {location}

Description:
{description}
"""


def tailor_cv(cv: dict, opening, llm_command: str) -> dict:
    """Return an LLM-tailored copy of ``cv`` targeted at ``opening``.

    Raises ValueError if the LLM output is not a JSON object.
    """
    prompt = _PROMPT_TEMPLATE.format(
        cv_json=json.dumps(cv, ensure_ascii=False, separators=(",", ":")),
        title=opening.title,
        company=opening.company,
        location=opening.location,
        description=opening.description[:2000],
    )
    tailored = extract_json(run_llm(llm_command, prompt))
    if not isinstance(tailored, dict):
        raise ValueError("LLM returned a non-object CV; expected a JSON object")
    return tailored


def _org_key(org: object) -> str:
    # Casefold + collapse whitespace so trivial formatting drift does not trip
    # the guard; real renamed employers still differ.
    return " ".join(str(org).split()).casefold() if org else ""


def validation_guards(original: dict, tailored: dict) -> list[str]:
    """Return a list of hard-fabrication errors in ``tailored``; [] when clean.

    Guards: same experience employer names (multiset, order-free), same role
    dates per employer, same education entries (degree + institution), and an
    unchanged contact name.
    """
    errors: list[str] = []

    # Contact name must survive tailoring untouched.
    orig_name = (original.get("contact") or {}).get("name")
    tail_name = (tailored.get("contact") or {}).get("name")
    if orig_name != tail_name:
        errors.append(
            f"contact.name changed: original {orig_name!r} vs tailored {tail_name!r}"
        )

    def experience_index(cv: dict) -> dict[str, list[str]]:
        # org -> sorted role-date strings (sorted so role reordering is fine).
        index: dict[str, list[str]] = {}
        for entry in cv.get("experience") or []:
            if not isinstance(entry, dict):
                continue
            dates = [
                str(role.get("dates"))
                for role in entry.get("roles") or []
                if isinstance(role, dict)
            ]
            index.setdefault(_org_key(entry.get("org")), []).extend(dates)
        return {org: sorted(dates) for org, dates in index.items()}

    orig_exp = experience_index(original)
    tail_exp = experience_index(tailored)
    if Counter(orig_exp) != Counter(tail_exp):
        # Distinguish missing/extra employers from moved dates for a useful message.
        missing = sorted(set(orig_exp) - set(tail_exp))
        extra = sorted(set(tail_exp) - set(orig_exp))
        if missing:
            errors.append(f"experience employer(s) removed: {missing}")
        if extra:
            errors.append(f"experience employer(s) invented/renamed: {extra}")
        for org in sorted(set(orig_exp) & set(tail_exp)):
            if orig_exp[org] != tail_exp[org]:
                errors.append(
                    f"role dates changed for {org!r}: "
                    f"original {orig_exp[org]!r} vs tailored {tail_exp[org]!r}"
                )

    def education_index(cv: dict) -> list[tuple[str, str]]:
        # Multiset of (degree, institution); order-free to allow reordering.
        return sorted(
            (_org_key(e.get("degree")), _org_key(e.get("institution")))
            for e in cv.get("education") or []
            if isinstance(e, dict)
        )

    orig_edu = education_index(original)
    tail_edu = education_index(tailored)
    if Counter(orig_edu) != Counter(tail_edu):
        errors.append(
            f"education entries changed: original {orig_edu!r} vs tailored {tail_edu!r}"
        )

    return errors
