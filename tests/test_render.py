"""Tests for jobfit.render: CV and report PDF generation."""

from __future__ import annotations

from pathlib import Path

from jobfit.cv import load_cv
from jobfit.render import render_pdf, render_report

EXAMPLE_CV = Path(__file__).resolve().parents[1] / "examples" / "cv.example.json"

SCORED = [
    {
        "title": "Data Engineer",
        "company": "Fabrikam Retail",
        "url": "https://example.org/job/1",
        "location": "Lisbon, Portugal",
        "score": 87,
        "rationale": "Strong overlap with the pipeline and SQL skill groups.",
        "date": "2026-03-14",
    },
    {
        "title": "Analytics Engineer",
        "company": "Litware Logistics",
        "url": "https://example.org/job/2",
        "location": "Remote, Europe",
        "score": 64,
        "rationale": "Modelling experience matches; less overlap on warehouse tooling.",
        "date": "2026-03-14",
    },
]

META = {"cv_name": "Jordan Rivera", "generated": "2026-03-14T12:00:00+00:00"}


def _assert_pdf(path: Path) -> None:
    data = path.read_bytes()
    assert data[:4] == b"%PDF"
    assert len(data) > 1000, "PDF unexpectedly small/empty"


def test_render_pdf_example_cv(tmp_path):
    out = tmp_path / "cv.pdf"
    render_pdf(load_cv(EXAMPLE_CV), out)
    _assert_pdf(out)


def test_render_pdf_tolerates_missing_optional_sections(tmp_path):
    # Tailored CVs may drop leadership/publications and lack contact extras.
    cv = {
        "contact": {"name": "Test Person"},
        "profile": "Short profile.",
        "experience": [
            {
                "org": "Some Org",
                "roles": [{"title": "Role", "dates": "2020 - 2021", "bullets": ["Did a thing."]}],
            }
        ],
        "education": [{"degree": "PhD", "institution": "Uni"}],
    }
    out = tmp_path / "tailored.pdf"
    render_pdf(cv, out)
    _assert_pdf(out)


def test_render_pdf_contact_and_experience_only(tmp_path):
    # The minimum the validator accepts must render without any optional section.
    cv = {
        "contact": {"name": "Jordan Rivera"},
        "experience": [
            {
                "org": "Northwind Retail",
                "roles": [{"title": "Data Engineer", "dates": "2020 - 2024", "bullets": ["Built pipelines."]}],
            }
        ],
    }
    out = tmp_path / "minimal.pdf"
    render_pdf(cv, out)
    _assert_pdf(out)


def test_render_pdf_bare_minimum_cv(tmp_path):
    out = tmp_path / "bare.pdf"
    render_pdf({"contact": {"name": "Just A Name"}}, out)
    _assert_pdf(out)


def test_render_report(tmp_path):
    out = tmp_path / "report.pdf"
    render_report(SCORED, out, META)
    _assert_pdf(out)


def test_render_report_empty_scored_list(tmp_path):
    out = tmp_path / "empty_report.pdf"
    render_report([], out, META)


def test_cv_headings_extract_as_whole_words(tmp_path):
    """ATS parsers read PDF text: headings must not be split into letters."""
    import shutil
    import subprocess

    import pytest

    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext not installed")
    out = tmp_path / "cv.pdf"
    render_pdf(load_cv(Path(__file__).parent.parent / "examples" / "cv.example.json"), str(out))
    text = subprocess.run(["pdftotext", str(out), "-"], capture_output=True, text=True, check=True).stdout
    assert "PROFILE" in text
    assert "EXPERIENCE" in text
    assert "P R O F I L E" not in text and "P ro f i l e" not in text
