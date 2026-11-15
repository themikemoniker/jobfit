"""Tests for jobfit.jobs: JobOpening IO round trip, validation, slugify."""

from __future__ import annotations

import json

import pytest

from jobfit.jobs import JobOpening, dump_openings, load_openings, slugify

OPENING = {
    "id": "123",
    "title": "Senior Python Engineer",
    "company": "Acme",
    "url": "https://jobs.acme.com/123",
    "location": "Berlin",
    "description": "Build things.",
}


def test_dump_load_round_trip(tmp_path):
    path = tmp_path / "openings.json"
    openings = [JobOpening(**OPENING)]
    dump_openings(openings, str(path))
    loaded = load_openings(str(path))
    assert loaded == openings


def test_load_accepts_bare_list(tmp_path):
    path = tmp_path / "bare.json"
    path.write_text(json.dumps([OPENING]), encoding="utf-8")
    loaded = load_openings(str(path))
    assert len(loaded) == 1
    assert loaded[0].title == "Senior Python Engineer"


def test_load_accepts_openings_wrapper(tmp_path):
    path = tmp_path / "wrapped.json"
    path.write_text(json.dumps({"openings": [OPENING]}), encoding="utf-8")
    assert [o.company for o in load_openings(str(path))] == ["Acme"]


def test_missing_optional_keys_default_empty(tmp_path):
    path = tmp_path / "partial.json"
    path.write_text(json.dumps([{"title": "T", "company": "C"}]), encoding="utf-8")
    opening = load_openings(str(path))[0]
    assert (opening.id, opening.url, opening.location, opening.description) == ("", "", "", "")


def test_missing_title_or_company_raises(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{"title": "T"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_openings(str(path))


def test_bad_json_raises_value_error(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_openings(str(path))


def test_non_list_top_level_raises(tmp_path):
    path = tmp_path / "obj.json"
    path.write_text(json.dumps({"nope": True}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_openings(str(path))


def test_numeric_id_coerced_to_str(tmp_path):
    path = tmp_path / "numid.json"
    path.write_text(json.dumps([{**OPENING, "id": 456}]), encoding="utf-8")
    assert load_openings(str(path))[0].id == "456"


def test_slugify():
    assert slugify("Senior Python Engineer") == "senior-python-engineer"
    assert slugify("  Acme -- Corp (Berlin)  ") == "acme-corp-berlin"
    # Non-ASCII letters are not in [a-z0-9] and collapse to dashes.
    assert slugify("Ünïcode Symbols") == "n-code-symbols"


def test_slugify_strips_edge_dashes():
    assert slugify("!!!") == ""
    assert slugify("--Hello, World!--") == "hello-world"
