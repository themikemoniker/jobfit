"""Command-line interface for jobfit.

Subcommands: fetch (harvest openings from boards), run (score, report, tailor
top jobs into PDFs, remember recommendations), render (CV JSON -> PDF).
Exit codes: 0 ok, 1 data or usage error, 2 no openings left after memory dedup.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

from jobfit.cv import load_cv, validate_cv
from jobfit.fetch import fetch_companies
from jobfit.jobs import load_openings, slugify
from jobfit.match import score_openings
from jobfit.memory import SeenEntry, SeenStore
from jobfit.tailor import tailor_cv, validation_guards

DEFAULT_CV = "cv.json"
DEFAULT_MEMORY = ".jobfit/memory.json"
DEFAULT_OUT_DIR = ".jobfit/out"
# Environment fallback for --llm, so harness configs can set it once.
LLM_ENV = "JOBFIT_LLM"

_RENDER_MODULE = None


def _render():
    # Import the WeasyPrint-dependent render module lazily. On macOS with
    # Homebrew, Pango/GLib dylibs are outside the default dyld search path,
    # so the import fails; we re-exec once with DYLD_FALLBACK_LIBRARY_PATH
    # set, which only takes effect at process start.
    global _RENDER_MODULE
    if _RENDER_MODULE is not None:
        return _RENDER_MODULE
    try:
        # On a broken first attempt WeasyPrint prints a library-banner to
        # stdout; silence it since the re-exec below is the expected fix.
        with redirect_stdout(io.StringIO()):
            from jobfit import render as module
    except OSError:
        if sys.platform != "darwin" or os.environ.get("JOBFIT_DYLD_FIX"):
            raise
        libdir = os.path.join(os.environ.get("HOMEBREW_PREFIX", "/opt/homebrew"), "lib")
        if not os.path.isdir(libdir):
            raise
        prior = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH")
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = libdir + (":" + prior if prior else "")
        os.environ["JOBFIT_DYLD_FIX"] = "1"
        os.execv(sys.executable, [sys.executable, "-m", "jobfit", *sys.argv[1:]])
    _RENDER_MODULE = module
    return module


def render_pdf(cv: dict, out_path: str) -> None:
    # Thin proxy: defers the WeasyPrint import until a PDF is really needed.
    return _render().render_pdf(cv, out_path)


def render_report(scored: list[dict], out_path: str, meta: dict) -> None:
    return _render().render_report(scored, out_path, meta)


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def _resolve_llm(value: str | None) -> str:
    # Explicit --llm wins; otherwise the JOBFIT_LLM environment variable.
    llm = value or os.environ.get(LLM_ENV)
    if not llm:
        raise ValueError(f"no LLM command: pass --llm or set {LLM_ENV}")
    return llm


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobfit",
        description="Match job openings against a CV via a pluggable LLM.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="fetch openings from job boards")
    p_fetch.add_argument("--companies", required=True, help="file with one board spec per line: greenhouse:<board>, lever:<board> or ashby:<board>")
    p_fetch.add_argument("--out", required=True, help="output openings JSON file")

    p_run = sub.add_parser("run", help="score openings and emit report + tailored CVs")
    p_run.add_argument("--jobs", required=True, help="openings JSON file")
    p_run.add_argument(
        "--llm",
        default=None,
        help=f"LLM shell command: reads the prompt on stdin, writes the JSON answer to stdout (default: ${LLM_ENV})",
    )
    p_run.add_argument("--cv", default=DEFAULT_CV, help=f"CV JSON file (default: {DEFAULT_CV} in the current directory)")
    p_run.add_argument("--memory", default=DEFAULT_MEMORY, help="seen-recommendations store")
    p_run.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="output directory for report and tailored CVs")
    p_run.add_argument("--top", type=int, default=5, help="how many top matches to tailor")
    p_run.add_argument("--min-score", type=int, default=40, help="only tailor openings scoring at least this (0-100)")
    p_run.add_argument(
        "--keep-seen",
        action="store_true",
        help="do not skip openings already recorded in the memory store",
    )

    p_render = sub.add_parser("render", help="render a CV JSON file to PDF")
    p_render.add_argument("--cv", default=DEFAULT_CV, help=f"CV JSON file (default: {DEFAULT_CV} in the current directory)")
    p_render.add_argument("--out", required=True, help="output PDF path")
    return parser


def _read_specs(path: str) -> list[str]:
    # One spec per line; blanks and #-comments ignored.
    specs = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            specs.append(line)
    return specs


def _cmd_fetch(args: argparse.Namespace) -> int:
    fetch_companies(_read_specs(args.companies), args.out)
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    llm = _resolve_llm(args.llm)
    cv = load_cv(args.cv)
    problems = validate_cv(cv)
    if problems:
        # The CV still renders; scoring proceeds but the issues are surfaced.
        for problem in problems:
            _warn(f"CV validation: {problem}")

    openings = load_openings(args.jobs)

    memory_path = Path(args.memory)
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    store = SeenStore(memory_path)

    if not args.keep_seen:
        openings = [
            op for op in openings if store.find_match(op.company, op.title) is None
        ]
    if not openings:
        print("No openings left after removing already-seen recommendations.", file=sys.stderr)
        return 2

    scored = score_openings(cv, openings, llm)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    cv_name = (cv.get("contact") or {}).get("name") or Path(args.cv).stem
    meta = {"cv_name": cv_name, "generated": datetime.now().isoformat(timespec="seconds")}
    render_report(scored, str(out_dir / "report.pdf"), meta)
    # Always emit the unmodified CV next to the report for reference.
    render_pdf(cv, str(out_dir / "base_cv.pdf"))

    # Tailor only worthwhile matches: above the score floor, in rank order.
    top = [s for s in scored if s["score"] >= args.min_score][: max(args.top, 0)]
    used_dirs: set[str] = set()
    for item in top:
        job_dir = out_dir / _unique_dir_name(f"{slugify(item['company'])}-{slugify(item['title'])}", used_dirs)
        try:
            tailored = tailor_cv(cv, openings[item["index"]], llm)
        except (RuntimeError, TimeoutError, ValueError) as exc:
            _warn(f"tailoring failed for {item['title']!r} at {item['company']!r}: {exc}")
            continue
        errors = validation_guards(cv, tailored)
        if errors:
            for error in errors:
                _warn(f"skipping tailored CV for {item['title']!r}: {error}")
            continue
        job_dir.mkdir(parents=True, exist_ok=True)
        render_pdf(tailored, str(job_dir / "cv.pdf"))
        store.record(
            SeenEntry(
                company=item["company"],
                role=item["title"],
                url=item["url"],
                date=item["date"],
                score=item["score"],
                output_dir=str(job_dir),
            )
        )
    return 0


def _unique_dir_name(base: str, used: set[str]) -> str:
    # Companies post one title for several teams; number the repeats so no
    # tailored CV overwrites another from the same run.
    name, n = base, 2
    while name in used:
        name, n = f"{base}-{n}", n + 1
    used.add(name)
    return name


def _cmd_render(args: argparse.Namespace) -> int:
    cv = load_cv(args.cv)
    errors = validate_cv(cv)
    if errors:
        for error in errors:
            _warn(f"CV validation: {error}")
        return 1
    render_pdf(cv, args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code (0 ok / 1 data error / 2 empty)."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            return _cmd_fetch(args)
        if args.command == "run":
            # Probe the WeasyPrint import BEFORE any LLM call: the macOS
            # dyld re-exec restarts this command, and a mid-run restart
            # would replay one-shot LLM calls with corrupt state.
            _render()
            return _cmd_run(args)
        _render()
        return _cmd_render(args)
    except (ValueError, RuntimeError, TimeoutError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
