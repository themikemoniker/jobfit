"""Fetch job openings from public Greenhouse, Lever and Ashby job boards.

Pure stdlib: urllib for HTTP, regex + html.unescape for HTML stripping.
fetch_companies fans out over "greenhouse:<board>"/"lever:<board>"/"ashby:<board>" specs,
tolerates per-board failures, dedupes by (id, company) and dumps the result
with jobfit.jobs.dump_openings.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request

from jobfit.jobs import JobOpening, dump_openings

_GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
_LEVER_URL = "https://api.lever.co/v0/postings/{board}?mode=json"
_ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{board}"

_TIMEOUT = 30
_HEADERS = {"User-Agent": "jobfit/0.1"}

# Tags whose content must go entirely, tags that start a new line, any other tag.
_SCRIPT_STYLE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>")
_BLOCK_TAG = re.compile(r"(?i)<\s*(?:br|/p|/div|/li|/h[1-6]|/tr)\s*/?>")
_ANY_TAG = re.compile(r"<[^>]+>")
_RUN_OF_SPACES = re.compile(r"[ \t]+")


def _get_json(url: str) -> object:
    """GET url and parse the JSON body."""
    request = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def _strip_html(raw: str) -> str:
    """Regex-based HTML-to-text: drop script/style, newline on block tags,
    drop remaining tags, unescape entities, tidy whitespace."""
    # Greenhouse/Lever ship the HTML entity-encoded ("&lt;p&gt;"), so
    # unescape first; a second pass catches double-encoded entities.
    text = html.unescape(raw)
    text = _SCRIPT_STYLE.sub(" ", text)
    text = _BLOCK_TAG.sub("\n", text)
    text = _ANY_TAG.sub(" ", text)
    text = html.unescape(text)
    lines = (_RUN_OF_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _board_company(board: str) -> str:
    """Company display name derived from the board token, e.g. 'acme-corp' -> 'Acme Corp'."""
    return board.replace("-", " ").replace("_", " ").title()


def fetch_greenhouse(board: str) -> list[JobOpening]:
    """Fetch all postings from a Greenhouse board."""
    data = _get_json(_GREENHOUSE_URL.format(board=board))
    postings = data.get("jobs", []) if isinstance(data, dict) else []
    openings = []
    for posting in postings:
        location = posting.get("location") or {}
        openings.append(
            JobOpening(
                id=str(posting.get("id", "")),
                title=posting.get("title", ""),
                company=_board_company(board),
                url=posting.get("absolute_url", "") or "",
                location=location.get("name", "") or "",
                description=_strip_html(posting.get("content") or ""),
            )
        )
    return openings


def fetch_lever(board: str) -> list[JobOpening]:
    """Fetch all postings from a Lever board."""
    data = _get_json(_LEVER_URL.format(board=board))
    postings = data if isinstance(data, list) else []
    openings = []
    for posting in postings:
        categories = posting.get("categories") or {}
        openings.append(
            JobOpening(
                id=str(posting.get("id", "")),
                title=posting.get("text", ""),
                company=_board_company(board),
                url=posting.get("hostedUrl", "") or "",
                location=categories.get("location", "") or "",
                description=posting.get("descriptionPlain", "") or "",
            )
        )
    return openings


def fetch_ashby(board: str) -> list[JobOpening]:
    """Fetch all listed postings from an Ashby job board."""
    data = _get_json(_ASHBY_URL.format(board=board))
    postings = data.get("jobs", []) if isinstance(data, dict) else []
    openings = []
    for posting in postings:
        if not isinstance(posting, dict) or posting.get("isListed") is False:
            continue
        location = posting.get("location") or ""
        # isRemote is true for hybrid postings too; workplaceType is the reliable field.
        workplace = str(posting.get("workplaceType") or "").lower()
        if workplace == "remote" and "remote" not in location.lower():
            location = f"Remote - {location}" if location else "Remote"
        elif workplace == "hybrid" and "hybrid" not in location.lower():
            location = f"Hybrid - {location}" if location else "Hybrid"
        openings.append(
            JobOpening(
                id=str(posting.get("id", "")),
                title=posting.get("title", ""),
                company=_board_company(board),
                url=posting.get("jobUrl", "") or "",
                location=location,
                description=posting.get("descriptionPlain", "") or _strip_html(posting.get("descriptionHtml") or ""),
            )
        )
    return openings


_FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
}


def fetch_companies(specs: list[str], out_path: str) -> None:
    """Fetch several boards into one openings file.

    Specs look like "greenhouse:acme", "lever:acme" or "ashby:acme". A failed board prints a
    warning to stderr and the rest continue. Results are deduped by (id, company).
    """
    by_key: dict[tuple[str, str], JobOpening] = {}
    for spec in specs:
        prefix, _, board = spec.partition(":")
        if not board or prefix.lower() not in _FETCHERS:
            raise ValueError(f"unknown spec: {spec!r} (expected 'greenhouse:<board>', 'lever:<board>' or 'ashby:<board>')")
        fetcher = _FETCHERS[prefix.lower()]
        try:
            openings = fetcher(board)
        except Exception as exc:  # noqa: BLE001 - one bad board must not stop the others
            print(f"warning: failed to fetch {prefix}:{board}: {exc}", file=sys.stderr)
            continue
        for opening in openings:
            by_key.setdefault((opening.id, opening.company), opening)
    dump_openings(list(by_key.values()), out_path)
