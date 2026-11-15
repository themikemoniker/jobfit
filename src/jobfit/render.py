"""PDF rendering for CVs and match reports.

Visual design lives in package-data assets (cv_template.html +
cv_style.css, report_template.html) loaded via importlib.resources;
repeated sections are generated here and injected at template markers,
so missing optional sections (empty leadership, no publications, ...)
simply produce nothing. WeasyPrint converts the assembled HTML to PDF.
"""

from __future__ import annotations

import html
import os
import sys
from importlib import resources
from pathlib import Path
from string import Template

try:
    from weasyprint import HTML
except OSError as exc:  # missing Pango/GLib at dlopen time
    if sys.platform != "darwin":
        raise
    # Homebrew's libs are not in the default dyld search path; the CLI
    # re-execs with DYLD_FALLBACK_LIBRARY_PATH set, but direct imports
    # (library use) must set it before starting the interpreter.
    libdir = os.path.join(os.environ.get("HOMEBREW_PREFIX", "/opt/homebrew"), "lib")
    raise OSError(
        f"{exc}\njobfit: set DYLD_FALLBACK_LIBRARY_PATH={libdir} "
        "(see README, macOS WeasyPrint setup) or install pango via Homebrew."
    ) from exc

_PKG = "jobfit"


def _load_asset(name: str) -> str:
    # Read package data via importlib.resources; fall back to a direct
    # file read so the module also works from an uninstalled src tree.
    try:
        return (resources.files(_PKG) / name).read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError, NotADirectoryError):
        return (Path(__file__).resolve().parent / name).read_text(encoding="utf-8")


def _esc(value: object) -> str:
    return html.escape(str(value))


def _bullet_list(items: list, css_class: str = "") -> str:
    cls = f' class="{css_class}"' if css_class else ""
    lis = "".join(f"<li>{_esc(item)}</li>" for item in items)
    return f"<ul{cls}>{lis}</ul>" if lis else ""


def _contact_line(contact: dict) -> str:
    # One dense line: location, phone, email, then each link as an anchor.
    parts = []
    for key in ("location", "phone", "email"):
        if contact.get(key):
            parts.append(_esc(contact[key]))
    for link in contact.get("links") or []:
        label = link.get("label") or link.get("url") or ""
        url = link.get("url") or ""
        if label:
            parts.append(f'<a href="{_esc(url)}">{_esc(label)}</a>')
    return " &middot; ".join(parts)


def _paired_list(groups: list) -> str:
    # Skill groups / funding: bold title, detail sentence after it.
    out = []
    for group in groups:
        title = _esc(group.get("title", ""))
        detail = _esc(group.get("detail", ""))
        out.append(f"<p><strong>{title}.</strong> {detail}</p>" if title else f"<p>{detail}</p>")
    return "\n".join(out)


def _experience_html(experience: list) -> str:
    blocks = []
    for exp in experience:
        head = f"<strong>{_esc(exp.get('org', ''))}</strong>"
        if exp.get("location"):
            head += f" &middot; {_esc(exp['location'])}"
        blocks.append(f'<p class="org">{head}</p>')
        for role in exp.get("roles") or []:
            dates = role.get("dates")
            # Dates floated right sit on the same line as the role title.
            dates_html = f'<span class="dates">{_esc(dates)}</span>' if dates else ""
            title_html = f'<span class="role-title">{_esc(role.get("title", ""))}</span>'
            bullets = _bullet_list(role.get("bullets") or [])
            blocks.append(f'<div class="role"><p class="role-head">{dates_html}{title_html}</p>{bullets}</div>')
    return "\n".join(blocks)


def _education_html(education: list) -> str:
    out = []
    for edu in education:
        line = f"<strong>{_esc(edu.get('degree', ''))}</strong>"
        if edu.get("institution"):
            line += f" &mdash; {_esc(edu['institution'])}"
        extras = [str(edu[key]) for key in ("year", "note") if edu.get(key)]
        if extras:
            line += " &middot; " + " &middot; ".join(_esc(x) for x in extras)
        out.append(f"<p>{line}</p>")
    return "\n".join(out)


def _publications_html(publications: object) -> str:
    # Tolerates {"note", "items"}, a bare list, or a note-only dict so
    # tailored CVs can drop or shrink the section freely.
    parts: list[str] = []
    items: list = []
    if isinstance(publications, dict):
        if publications.get("note"):
            parts.append(f'<p class="pub-note">{_esc(publications["note"])}</p>')
        items = publications.get("items") or []
    elif isinstance(publications, list):
        items = publications
    lis = []
    for item in items:
        text = _esc(item.get("text", ""))
        if item.get("note"):
            text += f' <span class="pub-item-note">{_esc(item["note"])}</span>'
        lis.append(f"<li>{text}</li>")
    if lis:
        parts.append('<ul class="publications">' + "".join(lis) + "</ul>")
    return "\n".join(parts)


def _languages_line(languages: list) -> str:
    return " &middot; ".join(
        f"{_esc(entry.get('lang', ''))} ({_esc(entry.get('level', ''))})"
        for entry in languages
        if entry.get("lang")
    )


def _build_sections(cv: dict) -> str:
    """Generate each non-empty section body in fixed report order."""
    sections: list[str] = []

    def add(title: str, body: str) -> None:
        if body:
            sections.append(f"<section><h2>{title}</h2>{body}</section>")

    if cv.get("profile"):
        add("Profile", f"<p>{_esc(cv['profile'])}</p>")

    if cv.get("opportunities"):
        add("Target Opportunities", '<p class="oneline">' + " &middot; ".join(_esc(o) for o in cv["opportunities"]) + "</p>")

    if cv.get("skill_groups"):
        add("Core Skills", '<div class="group">' + _paired_list(cv["skill_groups"]) + "</div>")

    if cv.get("experience"):
        add("Experience", _experience_html(cv["experience"]))

    if cv.get("education"):
        add("Education", _education_html(cv["education"]))

    if cv.get("additional_skills"):
        add("Additional Skills", '<div class="group">' + _paired_list(cv["additional_skills"]) + "</div>")

    if cv.get("leadership"):
        add("Leadership &amp; Outreach", _bullet_list(cv["leadership"]))

    if cv.get("funding"):
        add("Funding &amp; Awards", '<div class="group">' + _paired_list(cv["funding"]) + "</div>")

    if cv.get("publications"):
        add("Publications", _publications_html(cv["publications"]))

    if cv.get("languages"):
        add("Languages", '<p class="oneline">' + _languages_line(cv["languages"]) + "</p>")

    if cv.get("mobility"):
        add("Mobility", f"<p>{_esc(cv['mobility'])}</p>")

    return "\n".join(sections)


def _header_blocks(cv: dict) -> dict:
    """Assemble the header placeholders; absent pieces become ''."""
    contact = cv.get("contact") or {}
    contact_line = _contact_line(contact)
    tagline = contact.get("tagline")
    mobility_note = contact.get("mobility_note")
    return {
        "title": _esc(contact.get("name", "CV")),
        "name": _esc(contact.get("name", "")),
        "tagline_block": f'<p class="tagline">{_esc(tagline)}</p>' if tagline else "",
        "contact_block": f'<p class="contact">{contact_line}</p>' if contact_line else "",
        "mobility_note_block": f'<p class="mobility-note">{_esc(mobility_note)}</p>' if mobility_note else "",
    }


def render_pdf(cv: dict, out_path: str | Path) -> None:
    """Render a CV dict to a PDF at `out_path`.

    Only contact.name, profile and experience are expected in practice;
    every other section is optional and silently skipped when missing.
    """
    template = _load_asset("cv_template.html")
    mapping = _header_blocks(cv)
    mapping["css"] = _load_asset("cv_style.css")
    mapping["sections"] = _build_sections(cv)
    document = Template(template).substitute(mapping)
    HTML(string=document).write_pdf(str(out_path))


def render_report(scored: list[dict], out_path: str | Path, meta: dict) -> None:
    """Render the ranked match report PDF.

    `scored` items carry title, company, url, location, score, rationale
    and date; `meta` carries cv_name and a generated ISO timestamp.
    """
    rows: list[str] = []
    rationales: list[str] = []
    for rank, item in enumerate(scored, start=1):
        rows.append(
            "<tr>"
            f'<td class="rank">{rank}</td>'
            f'<td class="score">{_esc(item.get("score", 0))}</td>'
            f"<td>{_esc(item.get('title', ''))}</td>"
            f"<td>{_esc(item.get('company', ''))}</td>"
            f"<td>{_esc(item.get('location', ''))}</td>"
            "</tr>"
        )
        heading = f"{rank}. {_esc(item.get('title', ''))} &mdash; {_esc(item.get('company', ''))}"
        extras = [f"{item.get('score', 0)}/100"]
        if item.get("date"):
            extras.append(_esc(item["date"]))
        heading += f" ({', '.join(extras)})"
        url = item.get("url") or ""
        url_html = f'<p class="url"><a href="{_esc(url)}">{_esc(url)}</a></p>' if url else ""
        rationales.append(
            f'<div class="job"><h3>{heading}</h3>{url_html}'
            f'<p class="rationale">{_esc(item.get("rationale", ""))}</p></div>'
        )

    empty = '<p class="empty">No scored openings.</p>'
    document = Template(_load_asset("report_template.html")).substitute(
        {
            "cv_name": _esc(meta.get("cv_name", "")),
            "generated": _esc(meta.get("generated", "")),
            "rows": "\n".join(rows) or '<tr><td colspan="5" class="empty">No scored openings.</td></tr>',
            "rationales": "\n".join(rationales) or empty,
        }
    )
    HTML(string=document).write_pdf(str(out_path))