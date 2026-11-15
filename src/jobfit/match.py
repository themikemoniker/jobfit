"""Score job openings against a CV with a single batched LLM call.

Consumes the pluggable LLM shell command (via :mod:`jobfit.llm`) and returns
scored dicts ready for the report renderer, sorted best-fit first.
"""

from __future__ import annotations

import json
from datetime import date

from jobfit.llm import extract_json, run_llm

# Cap per-opening description text so the prompt stays within a sane size.
_DESCRIPTION_CHARS = 2000

_PROMPT_TEMPLATE = """\
You are a strict job-fit assessor. Rate how well the candidate described by the \
CV matches each numbered job opening, from the candidate's perspective.

Scoring guidance:
- 80-100: strong fit for the candidate's stated opportunities and skills.
- 50-79: plausible fit with some gaps.
- 20-49: weak fit, mostly adjacent.
- 0-19: not a fit at all.

Return ONLY a JSON array, no markdown fences, no prose before or after it, \
with exactly one object per opening in this shape:
[{{"index": <opening number as integer>, "score": <integer 0-100>, \
"rationale": "<2-3 sentence justification for the candidate>"}}]

=== CANDIDATE CV (JSON) ===
{cv_json}

=== JOB OPENINGS ===
{openings}
"""


def _opening_block(index: int, title: str, company: str, location: str, description: str) -> str:
    # One numbered block per opening; long descriptions are truncated.
    lines = [
        f"{index}. Title: {title}",
        f"   Company: {company}",
        f"   Location: {location}",
        f"   Description: {description[:_DESCRIPTION_CHARS]}",
    ]
    return "\n".join(lines)


def _parse_entry(item: object) -> tuple[int, int, str] | None:
    """Return (index, score, rationale) for a valid entry, else None."""
    if not isinstance(item, dict):
        return None
    index = item.get("index")
    # bool is an int subclass; reject it explicitly.
    if isinstance(index, bool) or not isinstance(index, int):
        return None
    raw_score = item.get("score")
    if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
        return None
    if not 0 <= raw_score <= 100:
        return None
    rationale = item.get("rationale")
    if not isinstance(rationale, str):
        rationale = ""
    return index, int(raw_score), rationale.strip()


def score_openings(cv: dict, openings: list, llm_command: str) -> list[dict]:
    """Score every opening against ``cv`` in ONE batched LLM call.

    Returns one dict per opening with keys ``index`` (position in
    ``openings``), ``title``, ``company``, ``url``,
    ``location``, ``score`` (int 0-100), ``rationale`` and ``date`` (ISO date
    of scoring), sorted by score descending (stable). Openings the LLM did not
    validly score receive score 0.
    """
    if not openings:
        return []

    opening_blocks = "\n\n".join(
        _opening_block(i, op.title, op.company, op.location, op.description)
        for i, op in enumerate(openings)
    )
    prompt = _PROMPT_TEMPLATE.format(cv_json=json.dumps(cv, ensure_ascii=False, separators=(",", ":")), openings=opening_blocks)

    # Parse failure (fences, prose-wrapped JSON, not a list) degrades to all-zero
    # scores rather than aborting the whole report; per-entry malformation is
    # handled entry by entry below.
    parsed: object = None
    try:
        parsed = extract_json(run_llm(llm_command, prompt))
    except ValueError:
        parsed = None

    valid: dict[int, tuple[int, str]] = {}
    if isinstance(parsed, list):
        for item in parsed:
            entry = _parse_entry(item)
            if entry is None:
                continue
            index, score, rationale = entry
            # Out-of-range indices cannot be attached to any opening.
            if 0 <= index < len(openings):
                valid[index] = (score, rationale)

    today = date.today().isoformat()
    scored: list[dict] = []
    for i, op in enumerate(openings):
        score, rationale = valid.get(i, (0, "No valid score was returned for this opening."))
        scored.append(
            {
                "index": i,
                "title": op.title,
                "company": op.company,
                "url": op.url,
                "location": op.location,
                "score": score,
                "rationale": rationale,
                "date": today,
            }
        )
    # sort() is stable: ties keep the original opening order.
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored
