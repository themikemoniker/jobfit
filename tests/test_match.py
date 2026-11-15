"""Tests for jobfit.match: batched LLM scoring with malformed-entry tolerance."""

from __future__ import annotations

import json
import shlex
import sys

from jobfit.jobs import JobOpening
from jobfit.match import score_openings

CV = {
    "contact": {"name": "Jordan"},
    "profile": "Data engineer.",
    "opportunities": ["Data engineer"],
}


def llm_cmd(payload: str, sink: str | None = None) -> str:
    """Build a shell command that discards stdin and prints ``payload``.

    When ``sink`` is given, the prompt received on stdin is appended to that
    file (a form-feed marker precedes each invocation) so tests can inspect
    what the scorer sent and how often it was invoked.
    """
    lines = ["import sys"]
    if sink is None:
        lines.append("sys.stdin.read()")
    else:
        lines += [
            "prompt = sys.stdin.read()",
            f"open({sink!r}, 'a', encoding='utf-8').write(chr(12) + prompt)",
        ]
    lines.append(f"sys.stdout.write({payload!r})")
    code = "\n".join(lines) + "\n"
    return f"{sys.executable} -c {shlex.quote(code)}"


def openings(n: int = 3, description: str = "Generic duties.") -> list[JobOpening]:
    return [
        JobOpening(
            id=str(i),
            title=f"Role {i}",
            company=f"Company {i}",
            url=f"https://example.org/{i}",
            location="Berlin",
            description=description,
        )
        for i in range(n)
    ]


def test_scores_sorted_desc_with_stable_ties():
    payload = (
        '[{"index": 0, "score": 40, "rationale": "meh"},'
        ' {"index": 2, "score": 90, "rationale": "great"},'
        ' {"index": 1, "score": 90, "rationale": "also great"}]'
    )
    scored = score_openings(CV, openings(3), llm_cmd(payload))
    assert [item["score"] for item in scored] == [90, 90, 40]
    # Stable sort: equal scores keep the original opening order.
    assert [item["title"] for item in scored[:2]] == ["Role 1", "Role 2"]
    assert scored[0]["company"] == "Company 1"
    assert scored[0]["rationale"] == "also great"
    assert scored[0]["date"]  # ISO date of scoring is attached


def test_malformed_entries_score_zero():
    payload = (
        '[{"index": 0, "score": "high", "rationale": "bad"},'  # non-numeric score
        '{"index": 1, "score": 95, "rationale": "ok"},'
        '{"index": 9, "score": 99, "rationale": "out of range"},'
        '"garbage",'
        '{"index": 2}]'  # missing score
    )
    scored = score_openings(CV, openings(3), llm_cmd(payload))
    by_title = {item["title"]: item["score"] for item in scored}
    assert by_title == {"Role 0": 0, "Role 1": 95, "Role 2": 0}


def test_unparseable_output_zeroes_everything():
    # LLM answers in prose with no JSON at all: every opening gets score 0.
    scored = score_openings(CV, openings(2), llm_cmd("Sorry, I cannot help with that."))
    assert [item["score"] for item in scored] == [0, 0]
    assert all(item["rationale"] for item in scored)


def test_prompt_embeds_cv_and_numbered_truncated_openings(tmp_path):
    sink = str(tmp_path / "prompt.txt")
    long_desc = "x" * 5000
    payload = json.dumps([{"index": 0, "score": 70, "rationale": "r"}])
    scored = score_openings(CV, openings(1, description=long_desc), llm_cmd(payload, sink))
    assert scored[0]["score"] == 70

    with open(sink, encoding="utf-8") as fh:
        prompt = fh.read()
    assert prompt.count("\x0c") == 1  # exactly ONE batched LLM call
    assert '"profile":"Data engineer."' in prompt  # compact CV embedded
    assert "0. Title: Role 0" in prompt
    assert "Company: Company 0" in prompt
    assert "x" * 2000 in prompt  # first 2000 chars included...
    assert "x" * 2001 not in prompt  # ...and nothing beyond that
