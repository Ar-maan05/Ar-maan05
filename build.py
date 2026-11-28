#!/usr/bin/env python3
"""Build README.md and assets/ from profile.toml and the merge ledger.

    gh search prs --author Ar-maan05 --merged --limit 1000 \
        --json repository,closedAt,title,number > merged.json
    python3 build.py merged.json

Every image comes in a dark and a light version; the README picks one with
<picture>, so GitHub shows the one that matches the viewer's theme. The fonts
in fonts/ are subset and embedded into each SVG, so the type renders the
same everywhere. Needs fonttools (pip install fonttools).
"""
import argparse
import base64
import datetime as dt
import html
import io
import json
import math
import pathlib
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from typing import NoReturn

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = pathlib.Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
FONTS = {
    "serif": ROOT / "fonts" / "InstrumentSerif-Regular.ttf",
    "italic": ROOT / "fonts" / "InstrumentSerif-Italic.ttf",
    "mono": ROOT / "fonts" / "JetBrainsMono-Regular.ttf",
}
FAMILY = {
    "serif": "'P Serif', Georgia, serif",
    "italic": "'P Italic', Georgia, serif",
    "mono": "'P Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
}
THEMES = {
    "dark": dict(ink="#F0F3F6", muted="#8B949E", rule="#2A313B",
                 tick="#3A424D", gold="#D8B26E"),
    "light": dict(ink="#1F2328", muted="#656D76", rule="#E1E6EB",
                  tick="#C4CCD4", gold="#A47A2C"),
}

# GitHub shows a profile README about 830px wide. Every image shares this
# canvas width so the type scales identically from panel to panel.
W = 920
COL = 190                 # left edge of the title column in rows
MONO_EM = 0.6             # JetBrains Mono advance width


# ---- fonts -----------------------------------------------------------------------

class Metrics:
    def __init__(self):
        self.fonts = {k: TTFont(p) for k, p in FONTS.items()}

    def width(self, kind, s, size):
        f = self.fonts[kind]
        cmap, hmtx = f.getBestCmap() or {}, f["hmtx"]
        upem = getattr(f["head"], "unitsPerEm")
        return sum(hmtx[cmap.get(ord(c), ".notdef")][0] for c in s) * size / upem


def font_face(kind, text):
    opts = subset.Options(flavor="woff")
    opts.layout_features = ["kern", "liga", "lnum"]
    opts.name_IDs = []
    font = TTFont(FONTS[kind], recalcTimestamp=False)   # keep builds byte-identical
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(sorted(set(text))) or " ")
    sub.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff"
    font.save(buf)
    name = {"serif": "P Serif", "italic": "P Italic", "mono": "P Mono"}[kind]
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:'{name}';src:url(data:font/woff;base64,{b64}) format('woff');}}"


# ---- a theme-agnostic canvas ---------------------------------------------------------

class Canvas:
    """Collects elements with colour slots, renders once per theme."""

    def __init__(self, height: float):
        self.h = height
        self.el = []
        self.used = {k: [] for k in FAMILY}

    def text(self, kind, x, y, s, size, color, anchor="start", extra=""):
        self.used[kind].append(s)
        self.el.append((f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FAMILY[kind]}" '
                        f'font-size="{size}" fill="@{color}@" text-anchor="{anchor}" {extra}>'
                        f'{html.escape(s, quote=False)}</text>'))

    def raw(self, svg):
        self.el.append(svg)

    def rect(self, x, y, w, h, color, rx: float = 0):
        self.el.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                       f'rx="{rx}" fill="@{color}@"/>')

    def render(self, theme, label):
        css = "".join(font_face(k, "".join(v)) for k, v in self.used.items() if v)
        body = "\n".join(self.el)
        for key, value in THEMES[theme].items():
            body = body.replace(f"@{key}@", value)
        label = html.escape(label)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {self.h:.0f}" '
                f'width="{W}" height="{self.h:.0f}" role="img" aria-label="{label}">\n'
                f'<title>{label}</title>\n<style>{css}</style>\n{body}\n</svg>\n')


def publish(name, canvas, label, href=None):
    """Write both themes of one image and return the README html for it."""
    for theme in THEMES:
        (ASSETS / f"{name}-{theme}.svg").write_text(canvas.render(theme, label))
    alt = html.escape(label)
    pic = (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">'
           f'<source media="(prefers-color-scheme: light)" srcset="assets/{name}-light.svg">'
           f'<img src="assets/{name}-light.svg" width="100%" alt="{alt}"></picture>')
    return f'<a href="{href}">{pic}</a>' if href else pic


def wrap(s, chars):
    words, lines, cur = s.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + [cur] if cur else lines


# ---- panels ---------------------------------------------------------------------------

def hero(p, merges):
    c = Canvas(470)
    cx = W / 2
    total = len(merges)
    kernel = sum(1 for r, _ in merges if r == "torvalds/linux")
    top_score = max((a["figure"] for a in p["advisories"]), key=float)
    c.text("serif", cx, 122, p["person"]["name"], 124, "ink", "middle", 'letter-spacing="-1.5"')
    for i, line in enumerate(p["person"]["tagline"]):
        c.text("italic", cx, 170 + i * 30, line, 25, "muted", "middle")

    stats = [(str(total), "merged upstream"),
             (str(len(p["advisories"])), f"security advisories, top cvss {top_score}"),
             (str(kernel), "commit in mainline linux" if kernel == 1 else "commits in mainline linux")]
    col = W / 3
    for i, (num, label) in enumerate(stats):
        x = col * i + col / 2
        c.text("serif", x, 314, num, 76, "ink", "middle")
        c.text("mono", x, 342, label, 12.5, "muted", "middle")
        if i:
            c.rect(col * i, 250, 1, 100, "rule")

    # ---- the running total: every merge is a bead on the curve ------------------------
    highlight = set(p["highlight"])
    ordered = sorted(merges, key=lambda r: (r[1], r[0] in highlight))
    first, last = ordered[0][1], ordered[-1][1]
    start = dt.date(first.year, first.month, 1)
    end = last + dt.timedelta(days=4)
    x1, top, base = W - 70, 430, 650

    def X(d):
        return (d - start).days / (end - start).days * x1

    def Y(n):
        return base - n / total * (base - top)

    for v in (50, 100):
        if v < total:
            c.raw(f'<path d="M0 {Y(v):.1f} H{x1}" stroke="@rule@" stroke-width="1" '
                  f'stroke-dasharray="2 4" fill="none"/>')
            c.text("mono", x1 + 14, Y(v) + 4, str(v), 11.5, "muted")

    line = [f"M0 {base}"]
    for i, (_, d) in enumerate(ordered):
        line.append(f"H{X(d):.1f} V{Y(i + 1):.1f}")
    line.append(f"H{x1}")
    path = " ".join(line)
    c.raw('<defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">'
          '<stop offset="0" stop-color="@ink@" stop-opacity="0.13"/>'
          '<stop offset="1" stop-color="@ink@" stop-opacity="0"/></linearGradient></defs>')
    c.raw(f'<path d="{path} V{base} Z" fill="url(#fill)"/>')
    c.raw(f'<path d="{path}" stroke="@ink@" stroke-width="1.4" stroke-linejoin="round" '
          f'fill="none" opacity="0.9"/>')
    for i, (repo, d) in enumerate(ordered):
        if repo in highlight:
            c.raw(f'<circle cx="{X(d):.1f}" cy="{Y(i + 1):.1f}" r="3.2" fill="@gold@"/>')
    c.raw(f'<circle cx="{x1}" cy="{Y(total):.1f}" r="3.2" fill="@ink@"/>')
    c.text("serif", x1 + 12, Y(total) + 12, str(total), 36, "ink")
    c.text("mono", x1 + 14, Y(total) + 32, last.strftime("%b %d").lower().replace(" 0", " "),
           11.5, "muted")

    c.rect(0, base, x1, 1, "rule")
    m = start
    while m <= last:
        c.rect(X(m), base, 1, 6, "rule")
        c.text("mono", X(m) + 6, base + 24, m.strftime("%b").lower(), 12, "muted")
        m = dt.date(m.year + m.month // 12, m.month % 12 + 1, 1)

    def note(i, title, place):
        d = ordered[i][1]
        x, y = X(d), Y(i + 1)
        when = d.strftime("%b %d").lower().replace(" 0", " ")
        if place == "below":
            ly = y + 46
            c.raw(f'<path d="M{x:.1f} {y + 7:.1f} V{ly - 18:.1f}" stroke="@muted@" '
                  f'stroke-dasharray="2 3" fill="none"/>')
            c.text("italic", x + 8, ly, title, 19, "ink")
            c.text("mono", x + 8, ly + 18, when, 11.5, "muted")
        else:
            ly = y - 62
            anchor = "end" if place == "left" else "start"
            dx = -8 if place == "left" else 8
            c.raw(f'<path d="M{x:.1f} {y - 7:.1f} V{ly + 24:.1f}" stroke="@muted@" '
                  f'stroke-dasharray="2 3" fill="none"/>')
            c.text("italic", x + dx, ly, title, 19, "ink", anchor)
            c.text("mono", x + dx, ly + 18, when, 11.5, "muted", anchor)

    first_systemd = next((i for i, (r, _) in enumerate(ordered) if r == "systemd/systemd"), None)
    if first_systemd is not None:
        note(first_systemd, "first systemd merge", "right")
    kernel_i = next((i for i, (r, _) in enumerate(ordered) if r == "torvalds/linux"), None)
    if kernel_i is not None:
        note(kernel_i, "mainline linux", "left")
    if total >= 100:
        note(99, "100th merge", "below")
    c.text("mono", cx, base + 58, "every merge upstream, as a running total. "
           "gold marks systemd and linux.", 12, "muted", "middle")
    c.h = base + 78

    label = (f"{p['person']['name']}. {' '.join(p['person']['tagline'])} {total} merged upstream "
             f"since {first.strftime('%B %Y')}, {len(p['advisories'])} security advisories with a "
             f"top cvss of {top_score}, {stats[2][0]} {stats[2][1]}.")
    return publish("hero", c, label)


def header(name, number, title, note):
    c = Canvas(104)
    c.text("mono", 0, 70, number, 13, "gold")
    c.text("italic", 38, 72, title, 38, "ink")
    if note:
        c.text("mono", W, 70, note, 12.5, "muted", "end")
    c.rect(0, 92, W, 1, "rule")
    return publish(name, c, title)


def index(p, merges, m):
    """Every project merged into, sized by merge count."""
    counts = {}
    for repo, _ in merges:
        counts[repo] = counts.get(repo, 0) + 1
    names = p.get("names", {})
    highlight = set(p["highlight"])
    top = max(counts.values())
    items = []
    for repo, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].split("/")[1].lower())):
        label = names.get(repo, repo.split("/")[1])
        size = round(24 + 44 * math.sqrt((n - 1) / max(top - 1, 1)), 1)
        w = m.width("serif", label, size) + 6 + len(str(n)) * 12 * MONO_EM
        items.append((label, n, size, w, repo in highlight))

    gap, rows, row, roww = 34, [], [], 0.0
    for it in items:
        if row and roww + gap + it[3] > W:
            rows.append((row, roww))
            row, roww = [], 0.0
        roww += (gap if row else 0) + it[3]
        row.append(it)
    rows.append((row, roww))

    c = Canvas(0)
    y = 18.0
    for row, roww in rows:
        tall = max(it[2] for it in row)
        y += tall * 1.02
        x = (W - roww) / 2
        for label, n, size, w, hi in row:
            c.text("serif", x, y, label, size, "gold" if hi else "ink")
            nw = m.width("serif", label, size)
            c.text("mono", x + nw + 5, y - size * 0.56, str(n), 12, "muted")
            x += w + gap
        y += 10
    y += 30
    c.text("mono", W / 2, y, f"{len(merges)} merges in {len(counts)} projects. "
           "size is merge count, gold is systemd and linux.", 12.5, "muted", "middle")
    c.h = y + 22
    label = f"{len(merges)} merges in {len(counts)} projects: " + ", ".join(
        f"{it[0]} {it[1]}" for it in items) + "."
    return publish("index", c, label, p["person"]["site"])


def row(name, r, last=False):
    chars = int((W - COL - 110) / (14.5 * MONO_EM))
    lines = wrap(r["text"], chars)
    h = max(112, 76 + 22 * (len(lines) - 1) + 36)
    c = Canvas(h)
    color = "gold" if r.get("accent") else "ink"
    if r.get("italic"):
        c.text("italic", 0, 62, r["figure"], 40, color)
    else:
        c.text("serif", 0, 64, r["figure"], 56, color)
    c.text("mono", 0, 88, r["label"], 12, "muted")
    c.text("serif", COL, 48, r["title"], 30, "ink")
    for i, line in enumerate(lines):
        c.text("mono", COL, 76 + 22 * i, line, 14.5, "muted")
    c.text("mono", W, 46, f"{r['link']} ->", 12.5, "muted", "end")
    if not last:
        c.rect(COL, h - 1, W - COL, 1, "rule")
    label = f"{r['figure']} {r['label']}. {r['title']}: {r['text']}"
    return publish(name, c, label, r["url"])


def footer(p):
    c = Canvas(150)
    c.rect(0, 30, W, 1, "rule")
    c.text("italic", W / 2, 96, "every merge, with a debug replay of each fix, lives in the ledger",
           28, "ink", "middle")
    site = p["person"]["site"].removeprefix("https://")
    c.text("mono", W / 2, 128, f"{site} ->", 13, "muted", "middle")
    return publish("footer", c, f"every merge, with a debug replay of each fix, lives in the ledger at {site}",
                   p["person"]["site"])


# ---- assembly -------------------------------------------------------------------------

def fail(msg) -> NoReturn:
    print(f"build.py: {msg}", file=sys.stderr)
    sys.exit(1)


def load_merges(path, p):
    owner = p["person"]["login"]
    try:
        rows = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError) as e:
        fail(f"cannot read {path}: {e}")
    if not isinstance(rows, list) or not rows:
        fail(f"{path} has no merged pull requests; refusing to build from an empty ledger")
    for r in rows:
        if not isinstance(r, dict) or "repository" not in r or "closedAt" not in r:
            fail(f"{path} does not look like `gh search prs --json repository,closedAt` output")
    out = [(r["repository"]["nameWithOwner"], r["closedAt"][:10]) for r in rows
           if r["repository"]["nameWithOwner"].split("/")[0] != owner]
    out += [(e["repo"], e["date"]) for e in p.get("extra_merges", [])]
    return [(repo, dt.date.fromisoformat(d)) for repo, d in out]


def check_count(merges, allow_drop):
    """A short search result must never shrink the published numbers."""
    stats = ROOT / "stats.json"
    if not stats.exists():
        return
    before = json.loads(stats.read_text()).get("merges", 0)
    if len(merges) < before and not allow_drop:
        fail(f"merge count dropped from {before} to {len(merges)}; this is usually a partial "
             "search result. rerun later, or pass --allow-drop if a repo really went private")


def verify(readme):
    for f in ASSETS.glob("*.svg"):
        try:
            ET.parse(f)
        except ET.ParseError as e:
            fail(f"{f.name} is not valid SVG: {e}")
    for ref in set(re.findall(r'(?:src|srcset)="(assets/[^"]+)"', readme)):
        if not (ROOT / ref).exists():
            fail(f"README.md points at missing {ref}")
    if any(ord(ch) > 127 for ch in readme):
        fail("README.md contains non-ASCII characters")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("merged", nargs="?", default="merged.json")
    ap.add_argument("--allow-drop", action="store_true",
                    help="accept a lower merge count than the last build")
    a = ap.parse_args()
    p = tomllib.loads((ROOT / "profile.toml").read_text())
    merges = load_merges(a.merged, p)
    check_count(merges, a.allow_drop)
    m = Metrics()
    ASSETS.mkdir(exist_ok=True)
    for old in ASSETS.glob("*.svg"):
        old.unlink()

    person = p["person"]
    first = min(d for _, d in merges)
    site = person["site"].removeprefix("https://")
    parts = [
        hero(p, merges),
        (f'<p align="center">{html.escape(person["school"], quote=False)}<br>'
         f'<a href="{person["site"]}">{site}</a> / '
         f'<a href="{person["linkedin"]}">linkedin</a> / '
         f'<a href="mailto:{person["email"]}">{person["email"]}</a></p>'),
        header("h1", "01", "where my code ships", f"since {first.strftime('%B %Y').lower()}")
        + "\n" + index(p, merges, m),
        header("h2", "02", "security advisories", "reported privately, published once fixed")
        + "\n" + "\n".join(row(f"advisory-{i + 1}", r, i == len(p["advisories"]) - 1)
                           for i, r in enumerate(p["advisories"])),
        header("h3", "03", "selected merges", "picked from the ledger")
        + "\n" + "\n".join(row(f"merge-{i + 1}", r, i == len(p["merges"]) - 1)
                           for i, r in enumerate(p["merges"])),
        header("h4", "04", "projects", "my own work")
        + "\n" + "\n".join(row(f"project-{i + 1}", r, i == len(p["projects"]) - 1)
                           for i, r in enumerate(p["projects"])),
        "<p>also " + ", ".join(f'<a href="{x["url"]}">{x["title"]}</a>' for x in p["also"][:-1])
        + f' and <a href="{p["also"][-1]["url"]}">{p["also"][-1]["title"]}</a>.</p>',
        footer(p),
        "<!-- generated by build.py from profile.toml; edit those, not this file -->",
    ]
    readme = "\n\n".join(parts) + "\n"
    (ROOT / "README.md").write_text(readme)
    verify(readme)

    extra = len(p.get("extra_merges", []))
    stats = {
        "merges": len(merges),
        "pull_requests": len(merges) - extra,
        "other_commits": extra,
        "projects": len({r for r, _ in merges}),
        "first": min(d for _, d in merges).isoformat(),
        "last": max(d for _, d in merges).isoformat(),
    }
    (ROOT / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    n = len(list(ASSETS.glob("*.svg")))
    size = sum(f.stat().st_size for f in ASSETS.glob("*.svg")) // 1024
    print(f"README.md + {n} svgs ({size} KiB), {stats['merges']} merges in "
          f"{stats['projects']} projects, latest {stats['last']}")


if __name__ == "__main__":
    main()
