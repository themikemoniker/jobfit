---
name: jobfit
description: Match job openings against the user's CV and produce a ranked report PDF plus a tailored CV PDF per strong match, using the jobfit CLI. Use when the user wants jobs that fit their CV, a CV tailored to job postings, or to run jobfit.
---

# jobfit

jobfit scores job openings against a CV with an LLM, writes a ranked `report.pdf`, and writes a tailored `cv.pdf` for each strong match.
It remembers past recommendations and skips them on later runs.
The matching, tailoring guards and PDF rendering are deterministic code; you supply the openings and run the commands.

## Rules

- The tailoring guard is not optional. Never edit a tailored CV by hand to get past a guard error, and never disable `validation_guards`. Report the error and skip that opening.
- The CV is sent to whichever LLM command is configured for the run. Say so before the first run, and do not paste the CV anywhere else.
- Keep every fact from the user's CV verbatim when converting it. Do not add employers, dates, degrees, numbers or skills the user did not state.

## Workflow

1. Check the CLI: run `jobfit --help`. If it is missing, install it with `uv tool install git+https://github.com/Sipty/jobfit`, and install Pango first if WeasyPrint fails (see the README).
2. Get `cv.json` in the working directory.
   - If it exists, go to step 3.
   - If not, read the user's CV (PDF, DOCX or text) and convert it to the JSON format in `cv.example.json` (next to this file). Required keys: `contact.name` and `experience` (each entry has `org` and `roles`, each role has `title`, `dates` and `bullets`). Every other section is optional; include only the sections the CV has.
   - Validate and check the layout: `jobfit render --cv cv.json --out cv-check.pdf`. Ask the user to open `cv-check.pdf` and confirm the content before continuing. Exit code 1 means validation failed; fix the JSON and render again.
3. Get the target roles and locations from the user if you do not already have them. Keep them in your harness memory, not in `cv.json`.
4. Find openings. Use your own web search, or `jobfit fetch --companies companies.txt --out openings.json` for public Greenhouse, Lever and Ashby boards. Write the openings as `{"openings": [{"id", "title", "company", "url", "location", "description"}]}`. `title` and `company` are required; `description` should be the posting text.
5. Run jobfit with the headless command of the harness you are running in:

   | Harness | `--llm` command |
   |---|---|
   | Claude Code | `claude -p --model haiku` |
   | Codex CLI | `codex exec -` |
   | omp | `omp -p` |
   | Hermes | `hermes -z "$(cat)"` |
   | Gemini CLI | `gemini -p "$(cat)"` |
   | Ollama | `ollama run <model>` |

   ```sh
   jobfit run --jobs openings.json --llm 'claude -p --model haiku' --top 3
   ```

   A run makes one scoring call for all openings, then one tailoring call per tailored opening.
   Exit code 2 means every opening was already recommended; widen the search or rerun with `--keep-seen` only if the user asks.
6. Report the results to the user:
   - the path to `.jobfit/out/report.pdf`
   - the paths to each `<company>-<role>/cv.pdf`
   - the top three matches with their scores and one-line rationales
   - any guard errors, with the opening they affected

## Options worth knowing

- `--min-score N` (default 40): only tailor openings at or above this score.
- `--top N` (default 5): tailor at most this many openings.
- `--out-dir DIR` (default `.jobfit/out`): where the outputs go.
- `JOBFIT_LLM`: environment variable used when `--llm` is not given.
