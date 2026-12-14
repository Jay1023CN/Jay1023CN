#!/usr/bin/env python3
"""Generate the profile cards (assets/hero.svg, activity.svg, projects.svg).

Usage:
  python scripts/generate.py            # live data from the GitHub API (needs GITHUB_TOKEN)
  python scripts/generate.py --sample   # sample numbers, no network, to preview the look

All text (name, tags, motto, status line, projects) lives in profile.json.
Only the Python standard library is required. Pillow is optional: when it is
installed, a large illustration is shrunk before it is embedded.
"""
import argparse
import base64
import datetime as dt
import io
import json
import math
import os
import random
import re
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------- palette & fonts (soft night + pastel, matches a cozy illustration) ----------
C = {
    "bg0": "#0d1330", "bg1": "#17204a", "panel": "#1b2552", "line": "#2d3a74",
    "text": "#f4f6ff", "dim": "#aab4dc", "faint": "#7480b0",
    "sky": "#9cc9ff", "mint": "#8fe3cf", "coral": "#ff8a72", "pink": "#ffb3c7",
    "cream": "#ffe3a3", "lilac": "#c9b6ff", "paper": "#f7f3ff",
}
LEVEL = ["#1f2858", "#33508c", "#5f93dd", C["sky"], C["pink"]]
LANG_COLORS = [C["sky"], C["pink"], C["mint"], C["cream"], C["lilac"], C["coral"]]
MONO = "'JetBrains Mono','SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
ROUND = ("'Nunito','SF Pro Rounded','Varela Round','Segoe UI','PingFang SC',"
         "'Noto Sans CJK SC','DengXian',sans-serif")
CJK = ("'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Source Han Sans SC',"
       "'DengXian','WenQuanYi Zen Hei',sans-serif")
W = 860


def esc(s):
    return escape(str(s), {'"': "&quot;"})


# ---------- data ----------
QUERY = """
query($login: String!) {
  user(login: $login) {
    repos: repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC,
                        orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes { languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
        edges { size node { name } } } }
    }
  }
}
"""


class PublicCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells = {}
        self.counts = {}
        self.tooltip = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "td" and {"id", "data-date", "data-level"} <= attrs.keys():
            self.cells[attrs["id"]] = (attrs["data-date"], int(attrs["data-level"]))
        if tag == "tool-tip":
            self.tooltip = attrs.get("for")

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self.tooltip = None

    def handle_data(self, data):
        if self.tooltip:
            count = re.match(r"(No|[\d,]+) contributions? on\b", data.strip())
            if count:
                value = count[1]
                self.counts[self.tooltip] = 0 if value == "No" else int(value.replace(",", ""))


def fetch_public_days(login):
    username = urllib.parse.quote(login, safe="")
    req = urllib.request.Request(
        f"https://github.com/users/{username}/contributions",
        headers={"Accept-Language": "en-US", "User-Agent": "profile-cards"},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        calendar = PublicCalendar()
        calendar.feed(response.read().decode())
    if len(calendar.cells) < 365 or not calendar.cells.keys() <= calendar.counts.keys():
        sys.exit("GitHub did not return a complete public contribution calendar.")
    return sorted((date, calendar.counts[key], level) for key, (date, level) in calendar.cells.items())


def fetch_public_repo_count(login):
    username = urllib.parse.quote(login, safe="")
    req = urllib.request.Request(
        f"https://api.github.com/users/{username}",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-cards"},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)["public_repos"]


def streaks(days):
    longest = run = 0
    for _, c, _ in days:
        run = run + 1 if c else 0
        longest = max(longest, run)
    current = 0
    for i, (_, c, _) in enumerate(reversed(days)):
        if c:
            current += 1
        elif i == 0:
            continue  # today may still be empty
        else:
            break
    return longest, current


def finish(data):
    data["longest_streak"], data["current_streak"] = streaks(data["days"])
    data["peak_day"] = max((c for _, c, _ in data["days"]), default=0)
    data["active_days"] = sum(1 for _, c, _ in data["days"] if c)
    return data


def fetch_live(cfg):
    token = os.environ.get("GITHUB_TOKEN")
    login = os.environ.get("GH_LOGIN") or cfg.get("login")
    if not token or not login:
        sys.exit("GITHUB_TOKEN and a login (GH_LOGIN or profile.json) are required; "
                 "or run with --sample")
    variables = {"login": login}
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "profile-cards"})
    with urllib.request.urlopen(req, timeout=60) as r:
        payload = json.load(r)
    if payload.get("errors"):
        sys.exit("GitHub API error: " + json.dumps(payload["errors"], ensure_ascii=False))
    u = payload["data"]["user"]
    days = fetch_public_days(login)
    langs = {}
    for repo in u["repos"]["nodes"]:
        for e in repo["languages"]["edges"]:
            langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
    return finish({
        "contribs_year": sum(count for _, count, _ in days),
        "public_repos": fetch_public_repo_count(login),
        "days": days,
        "languages": langs,
    })


def sample_data(target=3892):
    rng = random.Random(1023)
    today = dt.date(2026, 12, 14)
    start = today - dt.timedelta(days=364 + (today.weekday() + 1) % 7)
    days, d = [], start
    while d <= today:
        recent = 1.0 + 2.2 * max(0, (d - (today - dt.timedelta(days=120))).days) / 120
        n = 0 if rng.random() < 0.38 / recent else int(rng.expovariate(1 / (5 * recent))) + 1
        days.append([d.isoformat(), n, 0])
        d += dt.timedelta(days=1)
    raw = sum(c for _, c, _ in days)
    for day in days:
        if day[1]:
            day[1] = max(1, round(day[1] * target / raw))
    diff = target - sum(c for _, c, _ in days)
    busy = sorted(range(len(days)), key=lambda i: -days[i][1])
    i = 0
    while diff:
        step = 1 if diff > 0 else -1
        if days[busy[i % len(busy)]][1] + step >= 1:
            days[busy[i % len(busy)]][1] += step
            diff -= step
        i += 1
    nz = sorted(c for _, c, _ in days if c)
    q = [nz[int(len(nz) * p)] for p in (0.25, 0.5, 0.75)]
    for day in days:
        c = day[1]
        day[2] = 0 if c == 0 else 1 if c <= q[0] else 2 if c <= q[1] else 3 if c <= q[2] else 4
    total = sum(c for _, c, _ in days)
    return finish({
        "contribs_year": total, "public_repos": 17,
        "days": [tuple(x) for x in days],
        "languages": {"TypeScript": 41, "JavaScript": 21, "Python": 16, "C#": 9,
                      "CSS": 6, "Shell": 4},
    })


def language_split(langs, exclude, top=5):
    items = sorted(((k, v) for k, v in langs.items() if k not in exclude and v > 0),
                   key=lambda kv: -kv[1])
    total = sum(v for _, v in items) or 1
    rows = [(k, v / total) for k, v in items[:top]]
    other = sum(v for _, v in items[top:])
    if other:
        rows.append(("Other", other / total))
    pct = [math.floor(f * 100) for _, f in rows]
    for i in sorted(range(len(rows)), key=lambda i: -(rows[i][1] * 100 - pct[i]))[:100 - sum(pct)]:
        pct[i] += 1
    return [(rows[i][0], pct[i]) for i in range(len(rows))]


def fmt(n):
    return f"{n:,}"


# ---------- shared svg bits ----------
def svg_open(h, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{W}" height="{h}" viewBox="0 0 {W} {h}" role="img" aria-label="{esc(title)}">'
            f'<title>{esc(title)}</title>')


BASE_CSS = """
  .float { animation: float 6s ease-in-out infinite; }
  .drift { animation: drift 18s ease-in-out infinite alternate; }
  .tw { animation: tw 3.6s ease-in-out infinite; }
  .blink { animation: blink 1.1s steps(1) infinite; }
  .pulse { animation: pulse 1.8s ease-out infinite; transform-box: fill-box; transform-origin: center; }
  @keyframes float { 0%,100% { transform: translateY(0) } 50% { transform: translateY(-6px) } }
  @keyframes drift { from { transform: translate(0,0) } to { transform: translate(40px,-18px) } }
  @keyframes tw { 0%,100% { opacity: .2 } 50% { opacity: 1 } }
  @keyframes blink { 0%,49% { opacity: 1 } 50%,100% { opacity: 0 } }
  @keyframes pulse { 0% { transform: scale(1); opacity: .7 } 100% { transform: scale(2.8); opacity: 0 } }
  .scan { animation: scan 7s linear infinite; }
  @keyframes scan { from { transform: translateY(0) } to { transform: translateY(560px) } }
  @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }
"""


def card_frame(h, uid, blobs):
    blob_svg = "".join(
        f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}" opacity="{op}" filter="url(#{uid}blur)" class="drift" '
        f'style="animation-delay:-{i*5}s"/>' for i, (x, y, r, col, op) in enumerate(blobs))
    return f"""
<defs>
  <linearGradient id="{uid}bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{C['bg1']}"/><stop offset="1" stop-color="{C['bg0']}"/>
  </linearGradient>
  <pattern id="{uid}grid" width="28" height="28" patternUnits="userSpaceOnUse">
    <path d="M28,0 L0,0 0,28" fill="none" stroke="{C['sky']}" stroke-opacity="0.07" stroke-width="1"/>
  </pattern>
  <linearGradient id="{uid}scan" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{C['sky']}" stop-opacity="0"/><stop offset="1" stop-color="{C['sky']}" stop-opacity="0.08"/>
  </linearGradient>
  <clipPath id="{uid}card"><rect x="1" y="1" width="{W-2}" height="{h-2}" rx="24"/></clipPath>
  <filter id="{uid}blur" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="40"/></filter>
  <filter id="{uid}glow" x="-60%" y="-60%" width="220%" height="220%">
    <feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
</defs>
<rect x="1" y="1" width="{W-2}" height="{h-2}" rx="24" fill="url(#{uid}bg)"/>
<g clip-path="url(#{uid}card)">{blob_svg}
  <rect x="0" y="0" width="{W}" height="{h}" fill="url(#{uid}grid)"/>
  <rect x="0" y="-60" width="{W}" height="60" fill="url(#{uid}scan)" class="scan"/>
</g>
<rect x="1" y="1" width="{W-2}" height="{h-2}" rx="24" fill="none" stroke="{C['line']}" stroke-width="1.5"/>
{hud_corners(14, 14, W - 28, h - 28, C['sky'], 16)}"""


def hud_corners(x, y, w, h, color, L=14, op=0.55):
    """Four L-shaped HUD brackets around a box."""
    d = (f"M{x},{y+L} V{y} H{x+L} M{x+w-L},{y} H{x+w} V{y+L} "
         f"M{x+w},{y+h-L} V{y+h} H{x+w-L} M{x+L},{y+h} H{x} V{y+h-L}")
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-opacity="{op}" stroke-width="2" stroke-linecap="round"/>'


def plus(x, y, s, color, delay=0.0):
    return (f'<path d="M{x-s},{y} H{x+s} M{x},{y-s} V{y+s}" stroke="{color}" stroke-width="1.4" '
            f'stroke-linecap="round" class="tw" style="animation-delay:{delay:.1f}s"/>')


def sparkle(x, y, s, color, cls="tw", delay=0.0):
    p = (f"M{x:.1f},{y-s:.1f} Q{x+s*0.15:.1f},{y-s*0.15:.1f} {x+s:.1f},{y:.1f} Q{x+s*0.15:.1f},{y+s*0.15:.1f} {x:.1f},{y+s:.1f} "
         f"Q{x-s*0.15:.1f},{y+s*0.15:.1f} {x-s:.1f},{y:.1f} Q{x-s*0.15:.1f},{y-s*0.15:.1f} {x:.1f},{y-s:.1f}Z")
    return f'<path d="{p}" fill="{color}" class="{cls}" style="animation-delay:{delay:.1f}s"/>'


def heart(x, y, s, color, delay):
    p = (f"M{x},{y+s*0.9} C{x-s*1.2},{y+s*0.1} {x-s*0.9},{y-s*0.9} {x},{y-s*0.3} "
         f"C{x+s*0.9},{y-s*0.9} {x+s*1.2},{y+s*0.1} {x},{y+s*0.9}Z")
    return f'<path d="{p}" fill="{color}" class="rise" style="animation-delay:{delay:.1f}s"/>'


def pill_text(x, y, text, color, size=12, pad=12, h=26, font=MONO, fill_op=0.14):
    w = len(text) * size * 0.62 + pad * 2
    return w, (f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{h}" rx="{h/2}" fill="{color}" '
               f'fill-opacity="{fill_op}" stroke="{color}" stroke-opacity="0.5"/>'
               f'<text x="{x + w/2:.1f}" y="{y + h/2 + size*0.36:.1f}" text-anchor="middle" '
               f'font-family="{font}" font-size="{size}" font-weight="700" fill="{color}">{esc(text)}</text>')


# ---------- hero ----------
def illustration_href(cfg):
    rel = cfg.get("illustration") or ""
    path = os.path.join(ROOT, rel)
    if not rel or not os.path.isfile(path):
        return None
    raw = open(path, "rb").read()
    low = path.lower()
    mime = ("image/jpeg" if low.endswith((".jpg", ".jpeg"))
            else "image/webp" if low.endswith(".webp") else "image/png")
    try:
        from PIL import Image  # optional
        im = Image.open(io.BytesIO(raw))
        if im.width > 640 or im.height > 640:
            im.thumbnail((640, 640))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, "JPEG", quality=86, optimize=True)
            raw, mime = buf.getvalue(), "image/jpeg"
    except Exception:
        pass
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def photo_frame(cfg, uid):
    href = illustration_href(cfg)
    fx, fy, fw = 574, 34, 246              # square photo box
    if href:
        photo = (f'<image x="{fx}" y="{fy}" width="{fw}" height="{fw}" preserveAspectRatio="xMidYMid slice" '
                 f'href="{href}" clip-path="url(#{uid}photo)"/>')
    else:
        photo = (f'<rect x="{fx}" y="{fy}" width="{fw}" height="{fw}" rx="16" fill="{C["bg1"]}"/>'
                 f'<text x="{fx+fw/2}" y="{fy+fw/2}" text-anchor="middle" font-family="{MONO}" font-size="11" '
                 f'fill="{C["faint"]}">assets/illustration.jpg</text>')
    cap = esc(cfg.get("photo_caption", ""))
    return f"""
<defs><clipPath id="{uid}photo"><rect x="{fx}" y="{fy}" width="{fw}" height="{fw}" rx="16"/></clipPath></defs>
<g class="float">
  <rect x="{fx-5}" y="{fy-5}" width="{fw+10}" height="{fw+10}" rx="20" fill="{C['panel']}" stroke="{C['sky']}" stroke-opacity="0.55" stroke-width="1.5" filter="url(#{uid}glow)"/>
  {photo}
  <rect x="{fx}" y="{fy}" width="{fw}" height="{fw}" rx="16" fill="none" stroke="#000" stroke-opacity="0.15"/>
  {hud_corners(fx-14, fy-14, fw+28, fw+28, C['sky'], 18, 0.9)}
  <rect x="{fx}" y="{fy+fw+16}" width="{fw}" height="26" rx="8" fill="{C['panel']}" stroke="{C['line']}"/>
  <circle cx="{fx+14}" cy="{fy+fw+29}" r="3.5" fill="{C['mint']}"/>
  <circle cx="{fx+14}" cy="{fy+fw+29}" r="3.5" fill="{C['mint']}" class="pulse"/>
  <text x="{fx+26}" y="{fy+fw+33.5}" font-family="{MONO}" font-size="11.5" fill="{C['dim']}">{cap}</text>
  <text x="{fx+fw-10}" y="{fy+fw+33.5}" text-anchor="end" font-family="{MONO}" font-size="11.5" fill="{C['sky']}" class="blink">REC</text>
</g>"""


def hero_svg(cfg, data):
    uid = "h"
    h = 350
    rng = random.Random(11)
    name = cfg.get("display_name", "YOUR NAME")
    size = min(64, int(400 / max(1, len(name)) / 0.62))
    adv = size * 0.62
    letters = "".join(
        f'<text x="{40 + i*adv:.1f}" y="140" font-family="{MONO}" font-size="{size}" font-weight="800" '
        f'fill="url(#{uid}name)" class="bounce" style="animation-delay:{i*0.12:.2f}s">{esc(ch)}</text>'
        for i, ch in enumerate(name))
    glow = (f'<text x="40" y="140" font-family="{MONO}" font-size="{size}" font-weight="800" fill="{C["lilac"]}" '
            f'opacity="0.5" filter="url(#{uid}big)">{esc(name)}</text>')
    greet = cfg.get("greeting", "hi, i'm jay")
    tags_svg, x = [], 40
    for i, t in enumerate(cfg.get("tags", [])):
        col = [C["sky"], C["pink"], C["mint"], C["cream"], C["lilac"]][i % 5]
        w, s = pill_text(x, 162, t, col, size=11.5, pad=11, h=25)
        tags_svg.append(s)
        x += w + 8
    stats = [("contributions", fmt(data["contribs_year"]), C["sky"]),
             ("public repos", fmt(data["public_repos"]), C["pink"]),
             ("best streak", f'{data["longest_streak"]}d', C["mint"]),
             ("peak day", fmt(data["peak_day"]), C["cream"])]
    tiles = []
    for i, (label, val, col) in enumerate(stats):
        tx = 40 + i * 120
        tiles.append(f"""
<g class="pop" style="animation-delay:{0.2 + i*0.15:.2f}s">
<rect x="{tx}" y="266" width="110" height="60" rx="10" fill="{C['panel']}" fill-opacity="0.9" stroke="{col}" stroke-opacity="0.35"/>
<rect x="{tx}" y="266" width="3" height="60" rx="1.5" fill="{col}"/>
<text x="{tx+14}" y="285" font-family="{MONO}" font-size="10" fill="{col}" fill-opacity="0.85" letter-spacing="0.5">{esc(label.upper())}</text>
<text x="{tx+14}" y="313" font-family="{ROUND}" font-size="23" font-weight="800" fill="{col}">{esc(val)}</text>
</g>""")
    status = cfg.get("status", "")
    stars = "".join(plus(x, y, 4, col, d) for x, y, col, d in
                    [(190, 46, C["sky"], 0), (332, 76, C["lilac"], 1.1), (500, 40, C["sky"], 2.2),
                     (520, 118, C["lilac"], 0.6), (470, 196, C["sky"], 1.8), (300, 30, C["lilac"], 2.9)])
    return svg_open(h, f"{name}: {cfg.get('motto','')}") + f"""
<style>{BASE_CSS}
  .bounce {{ animation: bounce 2.8s ease-in-out infinite; }}
  @keyframes bounce {{ 0%,60%,100% {{ transform: translateY(0) }} 30% {{ transform: translateY(-7px) }} }}
  .rise {{ animation: rise 4.4s ease-in infinite; opacity: 0; }}
  @keyframes rise {{ 0% {{ transform: translateY(14px); opacity: 0 }} 20% {{ opacity: 1 }} 100% {{ transform: translateY(-60px); opacity: 0 }} }}
  .pop {{ animation: pop .7s cubic-bezier(.3,1.6,.5,1) both; transform-box: fill-box; transform-origin: center; }}
  @keyframes pop {{ from {{ transform: scale(.6); opacity: 0 }} to {{ transform: scale(1); opacity: 1 }} }}
</style>
{card_frame(h, uid, [(140, 60, 120, C['lilac'], 0.22), (700, 300, 140, C['sky'], 0.2), (430, 330, 90, C['pink'], 0.16)])}
<defs>
  <linearGradient id="{uid}name" gradientUnits="userSpaceOnUse" x1="40" y1="0" x2="{40 + adv*len(name):.0f}" y2="0">
    <stop offset="0" stop-color="{C['sky']}"/><stop offset="0.5" stop-color="#ffffff"/><stop offset="1" stop-color="{C['pink']}"/>
  </linearGradient>
  <filter id="{uid}big" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="10"/></filter>
  <filter id="{uid}soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="8"/></filter>
</defs>
<g clip-path="url(#{uid}card)">{stars}</g>
<text x="40" y="66" font-family="{MONO}" font-size="15" font-weight="700" fill="{C['coral']}">{esc(greet)} <tspan>▍<animate attributeName="fill-opacity" values="1;0" calcMode="discrete" dur="1.1s" repeatCount="indefinite"/></tspan></text>
{glow}
{letters}
{''.join(tags_svg)}
<text x="40" y="224" font-family="{ROUND}" font-size="19" font-weight="700" fill="{C['text']}"><tspan fill="{C['pink']}" font-size="24">“</tspan>{esc(cfg.get('motto',''))}<tspan fill="{C['pink']}" font-size="24">”</tspan></text>
<circle cx="47" cy="246" r="4" fill="{C['mint']}"/><circle cx="47" cy="246" r="4" fill="{C['mint']}" class="pulse"/>
<text x="60" y="250.5" font-family="{CJK}" font-size="13" fill="{C['dim']}">{esc(status)}</text>
{''.join(tiles)}
{photo_frame(cfg, uid)}
</svg>
"""


# ---------- activity ----------
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def activity_svg(cfg, data):
    uid = "a"
    weeks = int(cfg.get("weeks", 26))
    days = data["days"]
    last = dt.date.fromisoformat(days[-1][0])
    start = last - dt.timedelta(days=(last.weekday() + 1) % 7) - dt.timedelta(weeks=weeks - 1)
    by_date = {d: (c, lv) for d, c, lv in days}
    gap = 7
    cell = (W - 80 - (weeks - 1) * gap) / weeks
    gx, gy = 40, 116
    rects, months, active, total = [], [], 0, 0
    prev_month = None
    for w in range(weeks):
        col_first = start + dt.timedelta(days=w * 7)
        if col_first.month != prev_month:
            if w < weeks - 2 and (w > 0 or col_first.day <= 14):
                months.append(f'<text x="{gx + w*(cell+gap):.1f}" y="{gy-12}" font-family="{MONO}" font-size="11" '
                              f'fill="{C["faint"]}">{MONTHS[col_first.month-1]}</text>')
            prev_month = col_first.month
        for r in range(7):
            day = start + dt.timedelta(days=w * 7 + r)
            if day > last:
                continue
            c, lv = by_date.get(day.isoformat(), (0, 0))
            total += c
            active += 1 if c else 0
            x, y = gx + w * (cell + gap), gy + r * (cell + gap)
            cls = f' class="wave" style="animation-delay:{w*0.09 + r*0.03:.2f}s"' if lv else ""
            glow = f' filter="url(#{uid}glow)"' if lv == 4 else ""
            rects.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell:.1f}" height="{cell:.1f}" rx="4" '
                         f'fill="{LEVEL[lv]}"{glow}{cls}><title>{day.isoformat()}: {c}</title></rect>')
    grid_bottom = gy + 7 * cell + 6 * gap
    lx = W - 40 - 5 * 18 - 40
    legend = [f'<text x="{lx-10}" y="{grid_bottom+29:.1f}" text-anchor="end" font-family="{MONO}" font-size="11" fill="{C["faint"]}">less</text>']
    for i, col in enumerate(LEVEL):
        legend.append(f'<rect x="{lx + i*18}" y="{grid_bottom+18:.1f}" width="13" height="13" rx="4" fill="{col}"/>')
    legend.append(f'<text x="{lx + 5*18 + 4}" y="{grid_bottom+29:.1f}" font-family="{MONO}" font-size="11" font-weight="700" fill="{C["pink"]}">more</text>')
    streak = data["current_streak"]
    note = f"streak: {streak} days, still running" if streak >= 2 else "status: compiling the next thing"
    legend.append(f'<circle cx="46" cy="{grid_bottom+25:.1f}" r="4" fill="{C["mint"]}"/>'
                  f'<circle cx="46" cy="{grid_bottom+25:.1f}" r="4" fill="{C["mint"]}" class="pulse"/>'
                  f'<text x="58" y="{grid_bottom+29:.1f}" font-family="{MONO}" font-size="12" fill="{C["mint"]}">'
                  f'{esc("> " + note)}</text>')
    split = language_split(data["languages"], set(cfg.get("exclude_languages", [])))
    sy = grid_bottom + 74
    bar_y, bar_w, bar_x = sy + 16, W - 80, 40
    segs, x = [], bar_x
    gapw = 5
    usable = bar_w - gapw * (len(split) - 1)
    for i, (name, p) in enumerate(split):
        w = max(8, usable * p / 100)
        if i == len(split) - 1:
            w = bar_x + bar_w - x
        col = LANG_COLORS[i % len(LANG_COLORS)]
        segs.append(f'<rect x="{x:.1f}" y="{bar_y}" width="{w:.1f}" height="14" rx="7" fill="{col}" class="grow" '
                    f'style="animation-delay:{0.15*i:.2f}s"><title>{esc(name)} {p}%</title></rect>')
        x += w + gapw
    leg, colw = [], bar_w / 3
    for i, (name, p) in enumerate(split):
        col = LANG_COLORS[i % len(LANG_COLORS)]
        cx = bar_x + (i % 3) * colw
        cy = bar_y + 44 + (i // 3) * 28
        leg.append(f'<circle cx="{cx+6:.1f}" cy="{cy-5}" r="5.5" fill="{col}"/>'
                   f'<text x="{cx+20:.1f}" y="{cy}" font-family="{ROUND}" font-size="15" font-weight="600" fill="{C["text"]}">{esc(name)}</text>'
                   f'<text x="{cx+colw-26:.1f}" y="{cy}" text-anchor="end" font-family="{MONO}" font-size="13.5" fill="{C["dim"]}">{p}%</text>')
    rows = math.ceil(len(split) / 3)
    h = int(bar_y + 44 + (rows - 1) * 28 + 28)
    _, head = pill_text(40, 30, f"activity · last {weeks} weeks", C["sky"], size=14, pad=16, h=34)
    return svg_open(h, f"Activity, last {weeks} weeks: {total} contributions on {active} days") + f"""
<style>{BASE_CSS}
  .wave {{ animation: wave 5s ease-in-out infinite; }}
  @keyframes wave {{ 0%,70%,100% {{ opacity: 1 }} 35% {{ opacity: .45 }} }}
  .grow {{ animation: grow 1.2s cubic-bezier(.2,.8,.2,1) both; transform-box: fill-box; transform-origin: left center; }}
  @keyframes grow {{ from {{ transform: scaleX(0) }} to {{ transform: scaleX(1) }} }}
</style>
{card_frame(h, uid, [(760, 40, 120, C['sky'], 0.16), (120, h-40, 120, C['pink'], 0.12)])}
{head}
<text x="{W-40}" y="52" text-anchor="end" font-family="{MONO}" font-size="13.5" fill="{C['dim']}"><tspan fill="{C['text']}" font-weight="700">{fmt(total)}</tspan> contribs · <tspan fill="{C['text']}" font-weight="700">{active}</tspan> active days</text>
{''.join(months)}
{''.join(rects)}
{''.join(legend)}
<text x="40" y="{sy:.1f}" font-family="{ROUND}" font-size="16" font-weight="800" fill="{C['text']}">languages i speak <tspan font-family="{MONO}" font-size="12.5" font-weight="400" fill="{C['faint']}">// by code size</tspan></text>
{''.join(segs)}
{''.join(leg)}
</svg>
"""


# ---------- projects ----------
def projects_svg(cfg):
    uid = "p"
    items = cfg.get("projects", [])
    row_h, row_gap, top = 76, 12, 90
    h = top + len(items) * (row_h + row_gap) - row_gap + 32
    out = []
    for i, it in enumerate(items):
        col = C.get(it.get("color", "sky"), C["sky"])
        y = top + i * (row_h + row_gap)
        icon = esc(it.get("icon", "✦"))
        out.append(f"""
<g class="slide" style="animation-delay:{0.12*i:.2f}s">
<rect x="40" y="{y}" width="{W-80}" height="{row_h}" rx="16" fill="{C['panel']}" fill-opacity="0.85" stroke="{C['line']}"/>
<rect x="56" y="{y+row_h/2-22}" width="48" height="44" rx="10" fill="{col}" fill-opacity="0.12" stroke="{col}" stroke-opacity="0.5"/>
<text x="80" y="{y+row_h/2+4}" text-anchor="middle" font-family="{MONO}" font-size="{11 if len(icon) > 2 else 13}" font-weight="700" fill="{col}">{icon}</text>
<text x="118" y="{y+33}" font-family="{ROUND}" font-size="19" font-weight="800" fill="{C['text']}">{esc(it.get('title',''))}</text>
<text x="118" y="{y+57}" font-family="{CJK}" font-size="14" fill="{C['dim']}">{esc(it.get('desc',''))}</text>
<text x="{W-62}" y="{y+33}" text-anchor="end" font-family="{MONO}" font-size="12" fill="{col}" opacity="0.8">[{i+1:02d}]</text>
<text x="{W-62}" y="{y+57}" text-anchor="end" font-family="{MONO}" font-size="11.5" fill="{C['faint']}">{esc(it.get('meta',''))}</text>
</g>""")
    _, head = pill_text(40, 30, f"{cfg.get('projects_header','things i build')} · {len(items):02d}",
                        C["pink"], size=14, pad=16, h=34)
    side = esc(cfg.get("projects_side_label", ""))
    return svg_open(h, "Projects: " + "; ".join(it.get("title", "") for it in items)) + f"""
<style>{BASE_CSS}
  .slide {{ animation: slide .8s cubic-bezier(.2,.9,.3,1.2) both; }}
  @keyframes slide {{ from {{ transform: translateX(-24px); opacity: 0 }} to {{ transform: translateX(0); opacity: 1 }} }}
</style>
{card_frame(h, uid, [(780, h-30, 130, C['lilac'], 0.16), (60, 40, 100, C['mint'], 0.1)])}
{head}
<text x="{W-40}" y="52" text-anchor="end" font-family="{MONO}" font-size="13.5" fill="{C['dim']}">{side}</text>
{''.join(out)}
</svg>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="use sample numbers, no network")
    ap.add_argument("--out", default=os.path.join(ROOT, "assets"))
    ap.add_argument("--sample-total", type=int, default=3892)
    args = ap.parse_args()
    cfg = json.load(open(os.path.join(ROOT, "profile.json"), encoding="utf-8"))
    data = sample_data(args.sample_total) if args.sample else fetch_live(cfg)
    os.makedirs(args.out, exist_ok=True)
    for fname, svg in (("hero.svg", hero_svg(cfg, data)),
                       ("activity.svg", activity_svg(cfg, data)),
                       ("projects.svg", projects_svg(cfg))):
        with open(os.path.join(args.out, fname), "w", encoding="utf-8") as f:
            f.write(svg)
        print("wrote", os.path.join(args.out, fname))


if __name__ == "__main__":
    main()
