#!/usr/bin/env python3
"""Generate the self-hosted "Recent Public Activity" SVG card for the profile README.

Reads only PUBLIC data:
  * GitHub public repositories of ``artaasd95`` (forks, the profile repo and the
    Pages repo are excluded; anything flagged private is dropped defensively).
  * Public ORCID works for 0009-0005-0841-6953, limited to works published after 2025.
  * When none qualify, the ORCID footer is omitted entirely.

Writes ``assets/activity-dark.svg`` and ``assets/activity-light.svg``.
Standard library only. If a source is unavailable, the existing SVGs are kept
untouched and the script exits cleanly (exit code 0).
"""

from __future__ import annotations

import html
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

GITHUB_USER = "artaasd95"
ORCID_ID = "0009-0005-0841-6953"
EXCLUDED_REPOS = {"artaasd95", "artaasd95.github.io"}
MAX_REPOS = 4
MIN_PUBLICATION_YEAR = 2025  # show only ORCID works with year > 2025
TIMEOUT_S = 20

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DARK = os.path.join(ROOT, "assets", "activity-dark.svg")
OUT_LIGHT = os.path.join(ROOT, "assets", "activity-light.svg")

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

LANGUAGE_LABELS = {
    "cuda": "CUDA",
    "jupyter notebook": "Jupyter",
    "html": "HTML",
    "css": "CSS",
}

THEMES = {
    "dark": {
        "surface": "#1C1D20",
        "border": "#2E3138",
        "divider": "#23252A",
        "row_divider": "#262930",
        "accent": "#CEA660",
        "primary": "#F6F5F1",
        "secondary": "#A0A5B1",
        "muted": "#7E838F",
    },
    "light": {
        "surface": "#FAF9F6",
        "border": "#E2DFD6",
        "divider": "#E8E5DD",
        "row_divider": "#ECEAE3",
        "accent": "#90692E",
        "primary": "#1C1D20",
        "secondary": "#5A5E69",
        "muted": "#7A7D86",
    },
}

SANS = ("-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', "
        "Helvetica, Arial, sans-serif")
MONO = ("ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, "
        "'Liberation Mono', monospace")

# Layout (px)
WIDTH = 840
PAD_X = 32
HEADER_H = 54
ROW_H = 60
FOOTER_H = 96
BOTTOM_PAD = 14  # breathing room under the last row when the ORCID footer is omitted


def warn(msg: str) -> None:
    print(f"[activity-card] warning: {msg}", file=sys.stderr)


def fetch_json(url: str, headers: dict) -> object:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def clean(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


# ---------------------------------------------------------------- GitHub
def github_headers() -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{GITHUB_USER}-profile-activity-card",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def tidy_description(desc, name: str) -> str:
    desc = clean(desc)
    if not desc:
        return "Public repository"
    # Drop a trailing echo of the repo name, e.g. "Risk-Aware Decision Agent-RADA".
    for sep in (" - ", " — ", "-", ": ", " | "):
        suffix = sep + name
        if desc.lower().endswith(suffix.lower()) and len(desc) > len(suffix):
            desc = desc[: -len(suffix)].rstrip(" -—:|")
            break
    return desc or "Public repository"


def month_year(iso: str) -> str:
    try:
        dt = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return ""
    return f"{MONTHS[dt.month - 1]} {dt.year}"


def fetch_recent_repos() -> list:
    repos: list = []
    page = 1
    while True:
        url = (f"https://api.github.com/users/{GITHUB_USER}/repos"
               f"?type=public&per_page=100&page={page}")
        batch = fetch_json(url, github_headers())
        if not isinstance(batch, list):
            raise RuntimeError("unexpected GitHub response")
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    picked = []
    for repo in repos:
        if not isinstance(repo, dict):
            continue
        name = clean(repo.get("name"))
        if not name:
            continue
        if repo.get("private") or repo.get("visibility", "public") != "public":
            continue
        if repo.get("fork"):
            continue
        if name.lower() in EXCLUDED_REPOS:
            continue
        owner = clean((repo.get("owner") or {}).get("login")).lower()
        if owner and owner != GITHUB_USER.lower():
            continue
        picked.append(repo)

    picked.sort(key=lambda r: str(r.get("pushed_at") or r.get("updated_at") or ""),
                reverse=True)

    result = []
    for repo in picked[:MAX_REPOS]:
        name = clean(repo.get("name"))
        lang_raw = clean(repo.get("language"))
        lang = LANGUAGE_LABELS.get(lang_raw.lower(), lang_raw) if lang_raw else ""
        try:
            stars = int(repo.get("stargazers_count") or 0)
        except (TypeError, ValueError):
            stars = 0
        result.append({
            "name": name,
            "description": tidy_description(repo.get("description"), name),
            "language": lang,
            "stars": stars if stars > 0 else 0,
            "updated": month_year(repo.get("pushed_at") or repo.get("updated_at") or ""),
        })
    return result


# ---------------------------------------------------------------- ORCID
def fetch_latest_publication():
    url = f"https://pub.orcid.org/v3.0/{ORCID_ID}/works"
    data = fetch_json(url, {"Accept": "application/json",
                            "User-Agent": f"{GITHUB_USER}-profile-activity-card"})
    if not isinstance(data, dict):
        raise RuntimeError("unexpected ORCID response")
    pubs = []
    for group in data.get("group") or []:
        summaries = group.get("work-summary") or []
        work = next((w for w in summaries
                     if not w.get("visibility") or w.get("visibility") == "public"), None)
        if not work:
            continue
        title = clean(((work.get("title") or {}).get("title") or {}).get("value"))
        if not title:
            continue
        date = work.get("publication-date") or {}
        year = clean((date.get("year") or {}).get("value"))
        month = clean((date.get("month") or {}).get("value"))
        day = clean((date.get("day") or {}).get("value"))
        # Rule: only show ORCID publications from 2026 onward (year > 2025).
        try:
            year_int = int(year) if year else None
        except ValueError:
            year_int = None
        if year_int is None or year_int <= MIN_PUBLICATION_YEAR:
            continue
        pubs.append({
            "title": title,
            "venue": clean((work.get("journal-title") or {}).get("value")),
            "year": year,
            "_sort": f"{year.zfill(4)}-{month.zfill(2)}-{day.zfill(2)}",
        })
    if not pubs:
        return None
    pubs.sort(key=lambda p: (p["_sort"], p["title"]), reverse=True)
    best = pubs[0]
    return {"title": best["title"], "venue": best["venue"], "year": best["year"]}


# ---------------------------------------------------------------- text fitting
_NARROW = set("iljtfrI.,:;'!|`()[] ")
_WIDE = set("mwMW@%—")


def text_width(text: str, size: float, weight: str = "regular", mono: bool = False,
               spacing: float = 0.0) -> float:
    """Conservative estimate of rendered text width (slightly over-estimates)."""
    if mono:
        units = 0.62 * len(text)
    else:
        units = 0.0
        for ch in text:
            if ch in _NARROW:
                units += 0.34
            elif ch in _WIDE:
                units += 0.92
            elif ch.isupper() or ch.isdigit():
                units += 0.70
            else:
                units += 0.56
        if weight == "bold":
            units *= 1.07
    return units * size + spacing * max(len(text) - 1, 0)


def fit(text: str, max_width: float, size: float, weight: str = "regular",
        mono: bool = False, spacing: float = 0.0) -> str:
    text = clean(text)
    if text_width(text, size, weight, mono, spacing) <= max_width:
        return text
    ell = "…"
    cut = text
    while cut and text_width(cut.rstrip() + ell, size, weight, mono, spacing) > max_width:
        cut = cut[:-1]
    cut = cut.rstrip()
    space = cut.rfind(" ")
    if space > len(cut) * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.—-|") + ell


def esc(text: str) -> str:
    return html.escape(text, quote=True)


# ---------------------------------------------------------------- SVG
def render_svg(theme_name: str, repos: list, publication) -> str:
    t = THEMES[theme_name]
    n_rows = max(len(repos), 1)
    rows_top = HEADER_H
    footer_top = rows_top + n_rows * ROW_H
    height = footer_top + (FOOTER_H if publication else BOTTOM_PAD)
    right = WIDTH - PAD_X

    out = []
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
        f'viewBox="0 0 {WIDTH} {height}" role="img" '
        f'aria-labelledby="card-title card-desc">'
    )
    out.append('<title id="card-title">Recent public activity — Arta Asadi</title>')
    desc_bits = [f"{r['name']} ({r['updated']})" if r["updated"] else r["name"] for r in repos]
    desc_text = "Recently updated public repositories: " + ", ".join(desc_bits) + "."
    if publication:
        desc_text += f" Latest ORCID publication: {publication['title']}"
        if publication.get("year"):
            desc_text += f" ({publication['year']})"
        desc_text += "."
    out.append(f'<desc id="card-desc">{esc(desc_text)}</desc>')

    # Card surface
    out.append(
        f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{height - 1}" rx="10" '
        f'fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
    )

    # Header
    hy = 33
    out.append(f'<circle cx="{PAD_X + 3.5}" cy="{hy - 4}" r="3.5" fill="{t["accent"]}"/>')
    out.append(
        f'<text x="{PAD_X + 16}" y="{hy}" font-family="{SANS}" font-size="11.5" '
        f'font-weight="600" letter-spacing="1.8" fill="{t["accent"]}">RECENT PUBLIC ACTIVITY</text>'
    )
    out.append(
        f'<text x="{right}" y="{hy}" text-anchor="end" font-family="{MONO}" font-size="10.5" '
        f'letter-spacing="0.8" fill="{t["muted"]}">{"SYNCED WEEKLY · GITHUB &amp; ORCID" if publication else "SYNCED WEEKLY · GITHUB"}</text>'
    )
    out.append(
        f'<line x1="{PAD_X}" y1="{HEADER_H}" x2="{right}" y2="{HEADER_H}" '
        f'stroke="{t["divider"]}" stroke-width="1"/>'
    )

    # Repository rows
    if not repos:
        out.append(
            f'<text x="{PAD_X}" y="{rows_top + ROW_H / 2 + 5}" font-family="{SANS}" '
            f'font-size="13" fill="{t["secondary"]}">No public repositories to display.</text>'
        )
    for i, r in enumerate(repos):
        top = rows_top + i * ROW_H
        name_y = top + 26
        desc_y = top + 45

        meta_parts = []
        if r["language"]:
            meta_parts.append(r["language"])
        if r["stars"]:
            meta_parts.append(f"★ {r['stars']}")
        if r["updated"]:
            meta_parts.append(r["updated"])
        meta = " · ".join(meta_parts)
        meta_w = text_width(meta, 11.5, mono=True) if meta else 0

        name = fit(r["name"], right - PAD_X - meta_w - 28, 15, "bold")
        out.append(
            f'<text x="{PAD_X}" y="{name_y}" font-family="{SANS}" font-size="15" '
            f'font-weight="600" fill="{t["primary"]}">{esc(name)}</text>'
        )
        if meta:
            out.append(
                f'<text x="{right}" y="{name_y}" text-anchor="end" font-family="{MONO}" '
                f'font-size="11.5" fill="{t["secondary"]}">{esc(meta)}</text>'
            )
        desc = fit(r["description"], right - PAD_X - 8, 12.5)
        out.append(
            f'<text x="{PAD_X}" y="{desc_y}" font-family="{SANS}" font-size="12.5" '
            f'fill="{t["secondary"]}">{esc(desc)}</text>'
        )
        if i < len(repos) - 1:
            y = top + ROW_H
            out.append(
                f'<line x1="{PAD_X}" y1="{y}" x2="{right}" y2="{y}" '
                f'stroke="{t["row_divider"]}" stroke-width="1"/>'
            )

    # Footer: ORCID publication (only when a post-2025 work exists)
    if publication:
        out.append(
            f'<line x1="{PAD_X}" y1="{footer_top}" x2="{right}" y2="{footer_top}" '
            f'stroke="{t["divider"]}" stroke-width="1"/>'
        )
        label_y = footer_top + 28
        cx, cy = PAD_X + 3.5, label_y - 4.5
        out.append(
            f'<rect x="{PAD_X}" y="{label_y - 8}" width="7" height="7" fill="none" '
            f'stroke="{t["accent"]}" stroke-width="1.2" transform="rotate(45 {cx} {cy})"/>'
        )
        out.append(
            f'<text x="{PAD_X + 18}" y="{label_y}" font-family="{SANS}" font-size="10.5" '
            f'font-weight="600" letter-spacing="1.6" fill="{t["accent"]}">ORCID PUBLICATIONS</text>'
        )
        out.append(
            f'<text x="{right}" y="{label_y}" text-anchor="end" font-family="{MONO}" '
            f'font-size="10.5" letter-spacing="0.6" fill="{t["muted"]}">{ORCID_ID}</text>'
        )
        # Title on its own line (full width); venue and year quietly beneath it.
        title = fit(publication["title"], right - PAD_X, 13.5, "bold")
        out.append(
            f'<text x="{PAD_X}" y="{footer_top + 54}" font-family="{SANS}" font-size="13.5" '
            f'font-weight="600" fill="{t["primary"]}">{esc(title)}</text>'
        )
        venue_parts = [p for p in (publication.get("venue"), publication.get("year")) if p]
        if venue_parts:
            venue = fit(" · ".join(venue_parts), right - PAD_X, 11.5, mono=True)
            out.append(
                f'<text x="{PAD_X}" y="{footer_top + 74}" font-family="{MONO}" '
                f'font-size="11.5" fill="{t["secondary"]}">{esc(venue)}</text>'
            )

    out.append("</svg>")
    return "\n".join(out) + "\n"


def write_atomic(path: str, content: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    os.replace(tmp, path)


def main() -> int:
    repos = None
    publication = None
    orcid_ok = False

    try:
        repos = fetch_recent_repos()
        print(f"[activity-card] GitHub: {len(repos)} public repo(s) selected.")
    except Exception as exc:  # network, HTTP, JSON errors -> keep existing card
        warn(f"GitHub unavailable ({exc}); keeping existing SVGs.")

    try:
        publication = fetch_latest_publication()
        orcid_ok = True
        print(f"[activity-card] ORCID: {'1 publication' if publication else 'no public works after 2025'}.")
    except Exception as exc:
        warn(f"ORCID unavailable ({exc}); keeping existing SVGs.")

    if repos is None or not orcid_ok:
        return 0

    try:
        os.makedirs(os.path.dirname(OUT_DARK), exist_ok=True)
        write_atomic(OUT_DARK, render_svg("dark", repos, publication))
        write_atomic(OUT_LIGHT, render_svg("light", repos, publication))
        print("[activity-card] Wrote assets/activity-dark.svg and assets/activity-light.svg.")
    except OSError as exc:
        warn(f"could not write SVGs ({exc}); leaving existing files as they are.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
