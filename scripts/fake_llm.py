"""Offline stand-in for an LLM command, for smoke-testing jobfit without an API.

Reads the prompt on stdin and answers according to which jobfit prompt it is.
The batched scoring prompt gets scores chosen by keyword in each opening title
(one opening is answered with a malformed entry, which jobfit scores as 0).
The tailoring prompt gets the input CV back with only the profile reworded.
Standard library only, no state kept between calls.

Usage: jobfit run --llm 'python3 scripts/fake_llm.py' ...
"""

import json
import re
import sys

prompt = sys.stdin.read()


def keyword_score(title: str) -> int:
    lowered = title.lower()
    if "data" in lowered:
        return 92
    if "analytics" in lowered:
        return 55
    return 15


if "=== JOB OPENINGS ===" in prompt:
    answers = []
    for match in re.finditer(r"^(\d+)\. Title: (.*)$", prompt, re.MULTILINE):
        index, title = int(match.group(1)), match.group(2)
        if "pilot" in title.lower():
            answers.append({"index": index})  # malformed on purpose: scores 0
        else:
            answers.append({"index": index, "score": keyword_score(title), "rationale": f"Keyword fit for {title}."})
    print(json.dumps(answers))
else:
    # Tailoring call: the CV is one compact JSON line between these markers.
    start = prompt.index("=== CV (JSON) ===\n") + len("=== CV (JSON) ===\n")
    end = prompt.index("\n\n=== JOB OPENING ===")
    cv = json.loads(prompt[start:end])
    # Keep every fact, reword only the profile.
    cv["profile"] = "Reworded for this opening. " + cv.get("profile", "")
    print(json.dumps(cv))
