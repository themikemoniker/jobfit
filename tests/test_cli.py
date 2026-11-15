"""End-to-end tests for the jobfit CLI on tmp paths with a fake LLM command.

The fake LLM is stateful: its first invocation (the single batched scoring
call) prints a scoring JSON array; every later invocation (tailoring) prints a
clean tailored CV JSON. A counter file tracks invocations.
"""

from __future__ import annotations

import copy
import json
import shlex
import sys
from pathlib import Path

import pytest

from jobfit import cli
from jobfit.cli import main
from jobfit.memory import SeenEntry, SeenStore

CV = {
    "contact": {"name": "Jordan Rivera", "email": "jordan@example.org"},
    "profile": "Data engineer.",
    "opportunities": ["Data engineer"],
    "skill_groups": [{"title": "Data engineering", "detail": "SQL, dbt, Airflow."}],
    "experience": [
        {
            "org": "Northwind Retail",
            "roles": [{"title": "Data Engineer", "dates": "April 2025 - Present", "bullets": ["Built nightly pipelines."]}],
        }
    ],
    "education": [{"degree": "MSc, Computer Science", "institution": "Example University"}],
    "languages": [{"lang": "English", "level": "fluent"}],
    "mobility": "Europe.",
}

JOBS = {
    "openings": [
        {
            "id": "1",
            "title": "Data Engineer",
            "company": "Fabrikam Retail",
            "url": "https://example.org/1",
            "location": "Lisbon, Portugal",
            "description": "Build and run batch pipelines.",
        },
        {
            "id": "2",
            "title": "Accountant",
            "company": "Sample Ledger Co",
            "url": "https://example.org/2",
            "location": "Berlin, Germany",
            "description": "Bookkeeping.",
        },
    ]
}


def make_llm(state_path: str, scoring: str, tailored: str) -> str:
    """Fake LLM shell command: call 1 -> ``scoring``, calls >= 2 -> ``tailored``."""
    code = (
        "import sys, pathlib\n"
        "sys.stdin.read()\n"
        f"p = pathlib.Path({str(state_path)!r})\n"
        "n = (int(p.read_text()) + 1) if p.exists() else 1\n"
        "p.write_text(str(n))\n"
        f"sys.stdout.write({scoring!r} if n == 1 else {tailored!r})\n"
    )
    return f"{sys.executable} -c {shlex.quote(code)}"


@pytest.fixture()
def workspace(tmp_path):
    cv_path = tmp_path / "cv.json"
    cv_path.write_text(json.dumps(CV), encoding="utf-8")
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps(JOBS), encoding="utf-8")
    return cv_path, jobs_path


def test_run_end_to_end(tmp_path, monkeypatch, workspace):
    cv_path, jobs_path = workspace
    out_dir = tmp_path / "out"
    memory_path = tmp_path / "memory.json"
    state = tmp_path / "llm_state.txt"
    scoring = json.dumps(
        [
            {"index": 0, "score": 92, "rationale": "Great fit."},
            {"index": 1, "score": 8, "rationale": "Irrelevant field."},
        ]
    )
    tailored = copy.deepcopy(CV)
    cmd = make_llm(str(state), scoring, json.dumps(tailored))

    argv = ["jobfit", "run", "--jobs", str(jobs_path), "--llm", cmd, "--cv", str(cv_path),
            "--memory", str(memory_path), "--out-dir", str(out_dir), "--top", "2",
            "--min-score", "0"]
    monkeypatch.setattr(sys, "argv", argv)
    assert cli.main() == 0

    # Full scoring report + reference CV.
    assert (out_dir / "report.pdf").exists()
    assert (out_dir / "base_cv.pdf").exists()

    # One directory per top-N job holding the tailored cv.pdf.
    job_dirs = [d for d in out_dir.iterdir() if d.is_dir()]
    assert len(job_dirs) == 2
    assert all((d / "cv.pdf").exists() for d in job_dirs)
    assert any("fabrikam" in d.name for d in job_dirs)
    assert any("sample" in d.name for d in job_dirs)

    # Memory persisted one entry per recommended job.
    assert memory_path.exists()
    seen = SeenStore(memory_path).all()
    assert {entry.company for entry in seen} == {"Fabrikam Retail", "Sample Ledger Co"}
    assert {entry.score for entry in seen} == {92, 8}

    # ONE batched scoring call + one tailor call per top job.
    assert int(state.read_text()) == 3


def test_run_default_min_score_skips_weak_matches(tmp_path, monkeypatch, workspace):
    # With the default score floor, the 8/100 opening gets no tailored CV.
    cv_path, jobs_path = workspace
    out_dir = tmp_path / "out"
    memory_path = tmp_path / "memory.json"
    state = tmp_path / "llm_state.txt"
    scoring = json.dumps(
        [
            {"index": 0, "score": 92, "rationale": "Great fit."},
            {"index": 1, "score": 8, "rationale": "Irrelevant field."},
        ]
    )
    tailored = copy.deepcopy(CV)
    cmd = make_llm(str(state), scoring, json.dumps(tailored))

    argv = ["jobfit", "run", "--jobs", str(jobs_path), "--llm", cmd, "--cv", str(cv_path),
            "--memory", str(memory_path), "--out-dir", str(out_dir)]
    monkeypatch.setattr(sys, "argv", argv)
    assert cli.main() == 0

    job_dirs = [d for d in out_dir.iterdir() if d.is_dir()]
    assert len(job_dirs) == 1
    assert "fabrikam" in job_dirs[0].name
    # Scoring + one tailor call only.
    assert int(state.read_text()) == 2


def test_run_same_title_postings_each_get_their_own_cv(tmp_path):
    # One company often posts the same title for several teams. Each posting
    # must be tailored against its own description and keep its own folder.
    jobs = {"openings": [
        {"id": "a", "title": "Backend Engineer - Data Platform", "company": "Spotify",
         "url": "https://example.org/a", "location": "Stockholm", "description": "TEAM-ALPHA catalog work."},
        {"id": "b", "title": "Backend Engineer - Data Platform", "company": "Spotify",
         "url": "https://example.org/b", "location": "Stockholm", "description": "TEAM-BETA lineage work."},
    ]}
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text(json.dumps(jobs), encoding="utf-8")
    cv_path = tmp_path / "cv.json"
    cv_path.write_text(json.dumps(CV), encoding="utf-8")
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    scoring = json.dumps([{"index": 0, "score": 80, "rationale": "a"}, {"index": 1, "score": 70, "rationale": "b"}])
    # Saves every prompt it receives, then answers like make_llm.
    code = (
        "import sys, pathlib\n"
        f"d = pathlib.Path({str(prompts)!r})\n"
        "n = len(list(d.iterdir())) + 1\n"
        "(d / f'{n}.txt').write_text(sys.stdin.read())\n"
        f"sys.stdout.write({scoring!r} if n == 1 else {json.dumps(CV)!r})\n"
    )
    llm = f"{sys.executable} -c {shlex.quote(code)}"
    out_dir = tmp_path / "out"
    memory_path = tmp_path / "memory.json"
    rc = main(["run", "--jobs", str(jobs_path), "--llm", llm, "--cv", str(cv_path),
               "--memory", str(memory_path), "--out-dir", str(out_dir)])
    assert rc == 0

    job_dirs = sorted(d.name for d in out_dir.iterdir() if d.is_dir())
    assert len(job_dirs) == 2
    assert all((out_dir / name / "cv.pdf").exists() for name in job_dirs)
    tailor_prompts = [(prompts / f"{n}.txt").read_text() for n in (2, 3)]
    assert "TEAM-ALPHA" in tailor_prompts[0] and "TEAM-BETA" not in tailor_prompts[0]
    assert "TEAM-BETA" in tailor_prompts[1] and "TEAM-ALPHA" not in tailor_prompts[1]

    seen = SeenStore(memory_path).all()
    assert sorted(e.url for e in seen) == ["https://example.org/a", "https://example.org/b"]
    assert sorted(Path(e.output_dir).name for e in seen) == job_dirs



def test_run_skips_seen_openings_and_returns_2(tmp_path, workspace):
    cv_path, jobs_path = workspace
    memory_path = tmp_path / "memory.json"
    # Pre-seed memory with exact matches for every opening.
    store = SeenStore(memory_path)
    store.record(SeenEntry(company="Fabrikam Retail", role="Data Engineer", url="", date="2026-01-01", score=80, output_dir=""))
    store.record(SeenEntry(company="Sample Ledger Co", role="Accountant", url="", date="2026-01-01", score=10, output_dir=""))

    llm = make_llm(str(tmp_path / "state.txt"), "[]", "{}")
    rc = main(["run", "--jobs", str(jobs_path), "--llm", llm, "--cv", str(cv_path),
               "--memory", str(memory_path), "--out-dir", str(tmp_path / "out")])
    assert rc == 2  # everything deduped away
    assert not (tmp_path / "out" / "report.pdf").exists()

    # --keep-seen ignores the memory store and runs anyway.
    rc = main(["run", "--jobs", str(jobs_path), "--llm", llm, "--cv", str(cv_path),
               "--memory", str(memory_path), "--out-dir", str(tmp_path / "out2"), "--keep-seen"])
    assert rc == 0
    assert (tmp_path / "out2" / "report.pdf").exists()


def test_run_uses_jobfit_llm_env_when_flag_absent(tmp_path, monkeypatch, workspace):
    cv_path, jobs_path = workspace
    state = tmp_path / "llm_state.txt"
    scoring = json.dumps([{"index": 0, "score": 10, "rationale": "Weak."}])
    cmd = make_llm(str(state), scoring, json.dumps(CV))
    monkeypatch.setenv("JOBFIT_LLM", cmd)

    rc = main(["run", "--jobs", str(jobs_path), "--cv", str(cv_path),
               "--memory", str(tmp_path / "m.json"), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    assert (tmp_path / "out" / "report.pdf").exists()
    assert int(state.read_text()) == 1  # scoring call only, nothing above the floor


def test_run_without_any_llm_command_exits_1(tmp_path, monkeypatch, workspace, capsys):
    cv_path, jobs_path = workspace
    monkeypatch.delenv("JOBFIT_LLM", raising=False)
    out_dir = tmp_path / "out"
    rc = main(["run", "--jobs", str(jobs_path), "--cv", str(cv_path),
               "--memory", str(tmp_path / "m.json"), "--out-dir", str(out_dir)])
    assert rc == 1
    assert "JOBFIT_LLM" in capsys.readouterr().err
    assert not out_dir.exists()


def test_run_bad_jobs_json_returns_1(tmp_path, workspace):
    cv_path, _ = workspace
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text("{not json", encoding="utf-8")
    rc = main(["run", "--jobs", str(jobs_path), "--llm", "true", "--cv", str(cv_path),
               "--memory", str(tmp_path / "m.json"), "--out-dir", str(tmp_path / "o")])
    assert rc == 1


def test_render_aborts_on_invalid_cv(tmp_path):
    cv_path = tmp_path / "cv.json"
    cv_path.write_text(json.dumps({"profile": "no contact or experience"}), encoding="utf-8")
    out = tmp_path / "cv.pdf"
    rc = main(["render", "--cv", str(cv_path), "--out", str(out)])
    assert rc == 1
    assert not out.exists()


def test_render_valid_cv(tmp_path):
    cv_path = tmp_path / "cv.json"
    cv_path.write_text(json.dumps(CV), encoding="utf-8")
    rc = main(["render", "--cv", str(cv_path), "--out", str(tmp_path / "cv.pdf")])
    assert rc == 0
    assert (tmp_path / "cv.pdf").exists()


def test_render_minimal_cv_from_default_cv_json(tmp_path, monkeypatch):
    # contact + experience only, read from cv.json in the working directory.
    minimal = {
        "contact": {"name": "Jordan Rivera"},
        "experience": [{"org": "Northwind Retail", "roles": [{"title": "Engineer", "dates": "2020 - 2024", "bullets": []}]}],
    }
    (tmp_path / "cv.json").write_text(json.dumps(minimal), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    rc = main(["render", "--out", str(tmp_path / "cv-check.pdf")])
    assert rc == 0
    assert (tmp_path / "cv-check.pdf").exists()


def test_fetch_subcommand(tmp_path, monkeypatch):
    specs = tmp_path / "companies.txt"
    specs.write_text("# boards\n\nlever:acme\n", encoding="utf-8")
    out_path = tmp_path / "openings.json"
    captured = {}

    def fake_fetch_companies(specs, out_path):
        captured["specs"] = list(specs)
        captured["out"] = out_path

    # CLI imports fetch_companies at module import time; patch there.
    monkeypatch.setattr(cli, "fetch_companies", fake_fetch_companies)
    rc = cli.main(["fetch", "--companies", str(specs), "--out", str(out_path)])
    assert rc == 0
    assert captured == {"specs": ["lever:acme"], "out": str(out_path)}
