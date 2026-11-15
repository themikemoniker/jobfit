"""Tests for jobfit.cv: loading and validation of CV JSON."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobfit.cv import load_cv, validate_cv

# The fictional example CV doubles as the reference for the full format.
EXAMPLE_CV = Path(__file__).resolve().parents[1] / "examples" / "cv.example.json"


def test_load_cv_returns_dict():
    cv = load_cv(EXAMPLE_CV)
    assert isinstance(cv, dict)
    assert cv["contact"]["name"] == "Jordan Rivera"


def test_load_cv_rejects_bad_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cv(path)


def test_load_cv_rejects_non_object(tmp_path):
    path = tmp_path / "array.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cv(path)


def test_example_cv_validates_clean():
    assert validate_cv(load_cv(EXAMPLE_CV)) == []


def test_only_contact_and_experience_are_required():
    errors = validate_cv({})
    assert errors == [
        "missing top-level key: contact",
        "missing top-level key: experience",
    ]


def test_contact_and_experience_alone_are_valid():
    cv = {
        "contact": {"name": "Jordan Rivera"},
        "experience": [{"org": "Northwind Retail", "roles": [{"title": "Engineer", "dates": "2020 - 2021", "bullets": []}]}],
    }
    assert validate_cv(cv) == []


def test_missing_contact_name_is_reported():
    errors = validate_cv({"contact": {}, "experience": []})
    assert any("contact" in e and "name" in e for e in errors)


def test_missing_experience_is_reported():
    errors = validate_cv({"contact": {"name": "Jordan Rivera"}})
    assert "missing top-level key: experience" in errors


def test_missing_experience_fields_are_reported_with_position():
    cv = {
        "contact": {"name": "Test"},
        "experience": [
            {"org": "Org A", "roles": [{"title": "Role", "dates": "2020"}]},
            {"roles": [{"title": "Role", "dates": "2020", "bullets": ["x"]}]},
        ],
    }
    errors = validate_cv(cv)
    assert any("experience[0].roles[0]" in e and "bullets" in e for e in errors)
    assert any("experience[1]" in e and "org" in e for e in errors)


def test_missing_education_fields_are_reported():
    cv = {"contact": {"name": "Test"}, "experience": [], "education": [{"degree": "PhD"}]}
    errors = validate_cv(cv)
    assert any("education[0]" in e and "institution" in e for e in errors)


def test_missing_roles_is_reported():
    cv = {"contact": {"name": "Test"}, "experience": [{"org": "Org"}]}
    errors = validate_cv(cv)
    assert any("experience[0]" in e and "roles" in e for e in errors)
