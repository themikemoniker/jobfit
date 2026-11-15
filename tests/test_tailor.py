"""Tests for jobfit.tailor: LLM tailoring plus anti-fabrication guards."""

from __future__ import annotations

import copy
import json
import shlex
import sys

import pytest

from jobfit.jobs import JobOpening
from jobfit.tailor import tailor_cv, validation_guards

CV = {
    "contact": {"name": "Jordan Rivera"},
    "profile": "Data engineer with pipeline experience.",
    "opportunities": ["Data engineer"],
    "skill_groups": [{"title": "Data engineering", "detail": "dbt, Airflow, SQL."}],
    "experience": [
        {
            "org": "Northwind Retail",
            "roles": [
                {"title": "Senior Data Engineer", "dates": "March 2022 - Present", "bullets": ["Owned nightly sales pipelines."]},
                {"title": "Tech Lead", "dates": "2024 - Present", "bullets": ["Mentored juniors."]},
            ],
        },
        {
            "org": "Contoso Logistics",
            "roles": [
                {"title": "Analytics Engineer", "dates": "January 2019 - May 2020", "bullets": ["Modelled shipment data."]}
            ],
        },
    ],
    "education": [
        {"degree": "MSc, Computer Science", "institution": "Example University"},
        {"degree": "BSc, Information Systems", "institution": "Sample Polytechnic"},
    ],
}


def llm_cmd(payload: str) -> str:
    """Shell command that ignores the prompt on stdin and prints ``payload``."""
    code = "import sys\nsys.stdin.read()\n" + f"sys.stdout.write({payload!r})\n"
    return f"{sys.executable} -c {shlex.quote(code)}"


def opening() -> JobOpening:
    return JobOpening(
        id="1",
        title="Data Engineer",
        company="Fabrikam Retail",
        url="https://example.org/1",
        location="Lisbon, Portugal",
        description="Build and run batch pipelines.",
    )


def test_tailor_cv_returns_same_schema_dict():
    tailored = copy.deepcopy(CV)
    tailored["profile"] = "Pipeline-focused data engineer."
    result = tailor_cv(CV, opening(), llm_cmd(json.dumps(tailored)))
    assert result["profile"] == "Pipeline-focused data engineer."
    assert result["contact"]["name"] == CV["contact"]["name"]
    assert result["education"] == CV["education"]


def test_tailor_cv_rejects_non_object_output():
    # A JSON array (e.g. scoring output fed to the tailor by mistake) must fail.
    with pytest.raises(ValueError):
        tailor_cv(CV, opening(), llm_cmd("[1, 2]"))


def test_guards_pass_clean_rewording_and_reordering():
    tailored = copy.deepcopy(CV)
    tailored["profile"] = "Data engineer with eight years of pipeline work."
    tailored["opportunities"] = ["Analytics engineer"]
    # Reorder employers, roles and education; reword titles and bullets.
    tailored["experience"].reverse()
    tailored["experience"][1]["roles"][0]["title"] = "Lead Data Engineer"
    tailored["experience"][0]["roles"][0]["bullets"] = ["Dimensional model design."]
    tailored["education"] = list(reversed(tailored["education"]))
    assert validation_guards(CV, tailored) == []


def test_guards_catch_invented_employer():
    tailored = copy.deepcopy(CV)
    tailored["experience"].append(
        {"org": "Lumen Marrow GmbH", "roles": [{"title": "X", "dates": "2020 - 2021", "bullets": []}]}
    )
    errors = validation_guards(CV, tailored)
    assert errors and any("invented" in error for error in errors)


def test_guards_catch_changed_role_dates():
    tailored = copy.deepcopy(CV)
    tailored["experience"][0]["roles"][0]["dates"] = "June 2024 - Present"
    errors = validation_guards(CV, tailored)
    assert errors and any("dates" in error for error in errors)


def test_guards_catch_dropped_employer_and_education():
    tailored = copy.deepcopy(CV)
    tailored["experience"] = tailored["experience"][:1]  # Contoso dropped
    tailored["education"] = tailored["education"][:1]  # BSc dropped
    errors = validation_guards(CV, tailored)
    assert any("removed" in error for error in errors)
    assert any("education" in error for error in errors)


def test_guards_catch_changed_contact_name():
    tailored = copy.deepcopy(CV)
    tailored["contact"] = {"name": "Someone Else"}
    errors = validation_guards(CV, tailored)
    assert errors and any("contact.name" in error for error in errors)
