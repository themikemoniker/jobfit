"""Tests for jobfit.fetch: board mapping with mocked urlopen, spec handling."""

from __future__ import annotations

import json
import urllib.error
from unittest.mock import patch

import pytest

from jobfit.fetch import fetch_companies, fetch_greenhouse, fetch_lever

GREENHOUSE_PAYLOAD = {
    "jobs": [
        {
            "id": 42,
            "title": "Kestrel Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/42",
            "location": {"name": "Berlin, Germany"},
            "content": "<p>Build <b>APIs</b> &amp; services</p><script>evil()</script>",
        }
    ]
}

LEVER_PAYLOAD = [
    {
        "id": "abc-123",
        "text": "Platform Engineer",
        "hostedUrl": "https://jobs.lever.co/acme/abc-123",
        "categories": {"location": "Remote, EU"},
        "descriptionPlain": "Ship platform tooling.",
    }
]


class FakeResponse:
    """Minimal urlopen return value: context manager exposing read()."""

    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_fetch_greenhouse_maps_fields():
    with patch("urllib.request.urlopen", return_value=FakeResponse(GREENHOUSE_PAYLOAD)) as mock:
        openings = fetch_greenhouse("acme")
    (opening,) = openings
    assert opening.id == "42"  # numeric id coerced to str
    assert opening.title == "Kestrel Engineer"
    assert opening.company == "Acme"  # board title-cased
    assert opening.url == "https://boards.greenhouse.io/acme/jobs/42"
    assert opening.location == "Berlin, Germany"
    assert "Build APIs & services" in opening.description
    assert "evil()" not in opening.description  # script body stripped
    requested = mock.call_args[0][0].full_url
    assert requested == "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"


def test_fetch_lever_maps_fields():
    with patch("urllib.request.urlopen", return_value=FakeResponse(LEVER_PAYLOAD)) as mock:
        openings = fetch_lever("acme")
    (opening,) = openings
    assert opening.id == "abc-123"
    assert opening.title == "Platform Engineer"  # lever 'text' field
    assert opening.company == "Acme"
    assert opening.url == "https://jobs.lever.co/acme/abc-123"
    assert opening.location == "Remote, EU"
    assert opening.description == "Ship platform tooling."
    requested = mock.call_args[0][0].full_url
    assert requested == "https://api.lever.co/v0/postings/acme?mode=json"


def test_unknown_spec_prefix_raises(tmp_path):
    with pytest.raises(ValueError):
        fetch_companies(["rss:acme"], str(tmp_path / "out.json"))


def test_fetch_companies_merges_and_dedupes(tmp_path):
    out = tmp_path / "out.json"
    # Same id on both boards from the same company name: deduped to one entry.
    gh = {"jobs": [{"id": 7, "title": "A", "absolute_url": "u1", "location": {"name": "X"}, "content": "c"}]}
    lv = [{"id": "7", "text": "B", "hostedUrl": "u2", "categories": {"location": "Y"}, "descriptionPlain": "d"}]

    def fake_urlopen(request, timeout=30):
        url = request.full_url
        if "boards-api.greenhouse.io" in url:
            return FakeResponse(gh)
        if "api.lever.co" in url:
            return FakeResponse(lv)
        raise urllib.error.URLError(f"unexpected url {url}")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        fetch_companies(["greenhouse:acme", "lever:acme"], str(out))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["openings"]) == 1


def test_failed_board_tolerated_with_warning(tmp_path, capsys):
    out = tmp_path / "out.json"

    def fake_urlopen(request, timeout=30):
        url = request.full_url
        if "boards-api.greenhouse.io" in url:
            raise urllib.error.URLError("board down")
        return FakeResponse(LEVER_PAYLOAD)

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        fetch_companies(["greenhouse:broken", "lever:acme"], str(out))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [o["title"] for o in data["openings"]] == ["Platform Engineer"]
    err = capsys.readouterr().err
    assert "warning" in err and "greenhouse:broken" in err
