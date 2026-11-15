"""Pluggable LLM shell integration and JSON extraction.

The LLM itself is never hardcoded: callers supply a shell command whose
stdin receives the prompt and whose stdout carries the (possibly wrapped)
JSON answer. This module runs that command and salvages JSON from the
response text.
"""

from __future__ import annotations

import json
import subprocess

# Hard cap on stderr echoed in a failure message, so a chatty LLM wrapper
# does not produce a megabyte-long exception.
_STDERR_TAIL = 2000

DEFAULT_TIMEOUT = 300


def run_llm(command: str, prompt: str, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Run `command` as a shell pipeline, feeding `prompt` via stdin.

    Returns captured stdout. Raises RuntimeError on a nonzero exit
    (message carries the stderr tail) and TimeoutError when the
    subprocess exceeds `timeout` seconds.
    """
    try:
        proc = subprocess.run(
            command,
            shell=True,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,  # the returncode is inspected below for a clear error
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"LLM command exceeded {timeout}s: {command}") from exc
    if proc.returncode != 0:
        stderr_tail = (proc.stderr or "")[-_STDERR_TAIL:]
        raise RuntimeError(
            f"LLM command failed (exit {proc.returncode}): {command}\n{stderr_tail}"
        )
    return proc.stdout


def extract_json(text: str) -> object:
    """Extract the first balanced JSON object or array from `text`.

    Tolerates markdown code fences and surrounding prose. Raises
    ValueError when no JSON value parses.
    """
    stripped = _strip_fences(text)
    # Fast path: response is bare JSON (with or without fences stripped).
    for candidate in (stripped, text):
        try:
            return json.loads(candidate)
        except ValueError:
            pass
    # Slow path: scan candidate start positions in text order, so an array
    # like "[{...}, {...}]" in prose wins over its first inner object.
    for start, char in enumerate(stripped):
        if char not in "{[":
            continue
        end = _balanced_end(stripped, start)
        if end is not None:
            try:
                return json.loads(stripped[start : end + 1])
            except ValueError:
                pass
    raise ValueError(f"No JSON found in LLM response: {text[:200]!r}")


def _balanced_end(text: str, start: int) -> int | None:
    """Index of the delimiter closing the value opened at `start`, or None.

    Tracks string literals so braces inside strings do not skew depth.
    """
    open_char = text[start]
    close_char = {"{": "}", "[": "]"}[open_char]
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == open_char:
            depth += 1
        elif ch == close_char:
            depth -= 1
            if depth == 0:
                return i
    return None


def _strip_fences(text: str) -> str:
    """Return content inside ```...``` fences, or the text unchanged."""
    if "```" not in text:
        return text
    lines = text.splitlines()
    inner: list[str] = []
    inside = False
    opened = False
    for line in lines:
        if line.lstrip().startswith("```"):
            if inside:
                inside = False  # closing fence
            else:
                inside = True
                opened = True
            continue
        if inside:
            inner.append(line)
    if opened and inner:
        return "\n".join(inner)
    return text
