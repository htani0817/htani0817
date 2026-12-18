# -*- coding: utf-8 -*-
"""プロフィール README の画像（assets/gen/）と README.md の目印の間を作り直す。

公開リポジトリの情報を GitHub GraphQL API から 1 回で取り、
カテゴリ分け・タイル・活動グラフを SVG（ライト／ダーク）で書き出す。
途中で失敗したときは何も書き換えない（前回の画像と README が残る）。

使い方:
    GITHUB_TOKEN=... python3 readme/build.py
"""

import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "readme", "config.json")
README_PATH = os.path.join(ROOT, "README.md")
GEN_DIR = os.path.join(ROOT, "assets", "gen")
GEN_REL = "assets/gen"

MARK_START = "<!-- profile:start -->"
MARK_END = "<!-- profile:end -->"

JST = timezone(timedelta(hours=9))

# 全幅の SVG の幅。タイルはこの半分
W = 880
HALF = W // 2

SANS = ("'Segoe UI','Hiragino Sans','Hiragino Kaku Gothic ProN','Yu Gothic UI',"
        "'Noto Sans JP',Meiryo,system-ui,sans-serif")
MONO = ("ui-monospace,SFMono-Regular,'Cascadia Code',Consolas,"
        "'Liberation Mono',Menlo,monospace")

THEMES = {
    "light": {
        "panel": "#fbfaf8",
        "border": "#e7e4de",
        "text": "#1c1b19",
        "muted": "#6f6b64",
        "faint": "#d9d5cd",
        "accent": "#d4452a",
        "term": "#f3f1ec",
        "empty": "#efece6",
        "ramp": ["#f8d2c8", "#f09a85", "#e2654a", "#b93a22"],
    },
    "dark": {
        "panel": "#11161d",
        "border": "#262d37",
        "text": "#e8e6e3",
        "muted": "#8d949e",
        "faint": "#2c343f",
        "accent": "#ff7b5e",
        "term": "#161c25",
        "empty": "#1a2029",
        "ramp": ["#4a2620", "#7f3527", "#bf4a37", "#ff7b5e"],
    },
}

QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    bio
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount weekday } }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes {
        name
        description
        url
        stargazerCount
        isFork
        isArchived
        createdAt
        pushedAt
        primaryLanguage { name color }
        repositoryTopics(first: 20) { nodes { topic { name } } }
        releases(first: 3, orderBy: {field: CREATED_AT, direction: DESC}) {
          totalCount
          nodes { tagName publishedAt isDraft isPrerelease }
        }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


# ---------------------------------------------------------------- データ取得

def fetch(login, token):
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": "bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "profile-readme-builder",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        data = json.loads(res.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError("GraphQL エラー: " + json.dumps(data["errors"], ensure_ascii=False))
    user = data["data"]["user"]
    if not user:
        raise RuntimeError("ユーザーが見つかりません: " + login)
    return user


def to_jst_date(iso):
    if not iso:
        return ""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(JST).strftime("%Y-%m-%d")


def clean_description(text):
    # 説明文に貼られた URL は表示しない
    text = re.sub(r"https?://\S+", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def classify(repo, categories):
    name = repo["name"].lower()
    topics = set(repo["topics"])
    desc = repo["description"]
    for cat in categories:
        if cat.get("fallback"):
            continue
        if any(name.startswith(p.lower()) for p in cat.get("prefix", [])):
            return cat["slug"]
        if topics & set(cat.get("topics", [])):
            return cat["slug"]
        if any(k in desc for k in cat.get("keywords", [])):
            return cat["slug"]
    for cat in categories:
        if cat.get("fallback"):
            return cat["slug"]
    return categories[-1]["slug"]


def collect(user, cfg):
    repos = []
    exclude = set(cfg.get("exclude", []))
    hide = cfg.get("hide_topic", "profile-hide")
    overrides = cfg.get("descriptions", {})
    for node in user["repositories"]["nodes"]:
        topics = [t["topic"]["name"] for t in node["repositoryTopics"]["nodes"]]
        if node["isFork"] or node["isArchived"] or node["name"] in exclude or hide in topics:
            continue
        releases = [r for r in node["releases"]["nodes"] if not r["isDraft"]]
        repo = {
            "name": node["name"],
            "url": node["url"],
            "description": clean_description(overrides.get(node["name"]) or node["description"]),
            "stars": node["stargazerCount"],
            "created": node["createdAt"],
            "pushed": node["pushedAt"],
            "language": (node["primaryLanguage"] or {}).get("name"),
            "language_color": (node["primaryLanguage"] or {}).get("color"),
            "topics": topics,
            "releases": releases,
            "release_count": node["releases"]["totalCount"],
            "latest_tag": releases[0]["tagName"] if releases else None,
            "languages": [(e["node"]["name"], e["node"]["color"], e["size"])
                          for e in node["languages"]["edges"]],
        }
        repo["category"] = classify(repo, cfg["categories"])
        repos.append(repo)
    # 更新が新しい順（API の並びと同じだが念のため）
    repos.sort(key=lambda r: r["pushed"], reverse=True)
    return repos


# ---------------------------------------------------------------- 文字幅と折り返し

NO_LINE_START = set("、。，．,.)）」』】〕・ー！？!?：:；;…")


def char_width(c, mono=False):
    if unicodedata.east_asian_width(c) in ("W", "F"):
        return 1.0
    if mono:
        return 0.6
    if c == " ":
        return 0.28
    if c in "il.,:;|!'`":
        return 0.28
    if c in "fjrt()[]/":
        return 0.38
    if c in "mwMW":
        return 0.86
    if c.isupper():
        return 0.66
    if c.isdigit():
        return 0.56
    return 0.54


def text_width(text, size, mono=False):
    return sum(char_width(c, mono) for c in text) * size


def tokenize(text):
    # 英数字の語はまとめて 1 つ、それ以外は 1 文字ずつ
    return re.findall(r"[A-Za-z0-9_.+\-/#&]+|\s+|.", text)


def truncate(text, size, max_w, mono=False):
    if text_width(text, size, mono) <= max_w:
        return text
    out = ""
    for c in text:
        if text_width(out + c + "…", size, mono) > max_w:
            break
        out += c
    return out.rstrip() + "…"


def wrap(text, size, max_w, max_lines):
    tokens = tokenize(text)
    lines = []
    line = ""
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        cand = line + tok
        if text_width(cand, size) <= max_w or not line.strip() or tok[0] in NO_LINE_START:
            line = cand
            i += 1
            continue
        lines.append(line.rstrip())
        line = ""
        if len(lines) == max_lines:
            break
        if tok.isspace():
            i += 1
    if len(lines) < max_lines and line.strip():
        lines.append(line.rstrip())
        i = len(tokens)
    if i < len(tokens) and lines:
        # 入りきらなかった分は最後の行を … で切る
        rest = lines[-1] + "".join(tokens[i:])
        lines[-1] = truncate(rest, size, max_w)
    # 1 語が長すぎて幅を超える行も切る
    return [truncate(l, size, max_w) for l in lines]


# ---------------------------------------------------------------- SVG 部品

def svg_doc(width, height, body, title):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        f"<title>{escape(title)}</title>{body}</svg>\n"
    )


def text_el(x, y, s, size, fill, weight=400, family=SANS, anchor="start", extra=""):
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{extra}>{escape(s)}</text>'
    )


def panel(x, y, w, h, t, fill=None):
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" '
        f'fill="{fill or t["panel"]}" stroke="{t["border"]}" stroke-width="1"/>'
    )


def readable(color, t):
    """ダークモードで暗すぎる色（Lua の濃紺など）を白に寄せて見えるようにする。"""
    if t is not THEMES["dark"] or not re.fullmatch(r"#[0-9a-fA-F]{6}", color or ""):
        return color
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
    if lum >= 0.25:
        return color
    k = 0.45
    r, g, b = (round(v + (255 - v) * k) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def fmt_num(n):
    return f"{n:,}"


# ---------------------------------------------------------------- 各画像

def render_hero(t, cfg, user, repos, counts):
    name = cfg.get("display_name") or user["login"]
    tagline = cfg.get("tagline") or (user.get("bio") or "").strip()
    shorts = [c["short"] for c in cfg["categories"] if c.get("short") and counts.get(c["slug"])]
    summary = "・".join(shorts) + " などを作っています" if shorts else ""

    rows = [(c["slug"] + "/", counts[c["slug"]]) for c in cfg["categories"] if counts.get(c["slug"])]
    releases = sum(r["release_count"] for r in repos)
    term_h = 58 + len(rows) * 24 + 44
    h = max(250, term_h + 48)

    parts = [panel(6, 6, W - 12, h - 12, t)]
    x0 = 40
    parts.append(text_el(x0, 60, "github.com/" + user["login"], 13, t["muted"], family=MONO))
    parts.append(text_el(x0, 116, name, 44, t["text"], 700, extra=' letter-spacing="-0.5"'))
    parts.append(f'<rect x="{x0}" y="134" width="36" height="4" rx="2" fill="{t["accent"]}"/>')
    if tagline:
        parts.append(text_el(x0, 172, tagline, 19, t["text"], 600))
    for i, line in enumerate(wrap(summary, 14, 400, 2)):
        parts.append(text_el(x0, 202 + i * 22, line, 14, t["muted"]))

    # 右側：ターミナル風の一覧（カテゴリと件数は自動で増減する）
    tx, ty, tw = 500, 30, 346
    parts.append(f'<rect x="{tx}" y="{ty}" width="{tw}" height="{term_h}" rx="10" fill="{t["term"]}"/>')
    parts.append(text_el(tx + 22, ty + 30, "$ ls ~/works", 13, t["muted"], family=MONO))
    y = ty + 60
    for slug, n in rows:
        parts.append(text_el(tx + 22, y, slug, 14, t["text"], family=MONO))
        parts.append(text_el(tx + tw - 22, y, str(n), 14, t["accent"], 700, MONO, "end"))
        y += 24
    parts.append(f'<line x1="{tx + 22}" y1="{y - 8}" x2="{tx + tw - 22}" y2="{y - 8}" stroke="{t["faint"]}"/>')
    parts.append(text_el(tx + 22, y + 14, f"{len(repos)} repos · {releases} releases", 13, t["muted"], family=MONO))

    return svg_doc(W, h, "".join(parts), f"{name} — {tagline}")


def render_stats(t, user, repos):
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    weeks = cal["weeks"]
    parts = []

    x0 = 40
    parts.append(
        f'<text x="{x0}" y="54" font-family="{SANS}" font-size="20" font-weight="700" fill="{t["text"]}">Activity'
        f'<tspan dx="14" font-size="13" font-weight="400" fill="{t["muted"]}">過去 1 年</tspan></text>')

    figures = [
        (cal["totalContributions"], "コントリビューション"),
        (cc["totalCommitContributions"], "コミット"),
        (cc["totalPullRequestContributions"], "プルリクエスト"),
        (len(repos), "公開リポジトリ"),
    ]
    for i, (n, label) in enumerate(figures):
        fx = x0 + i * 200
        parts.append(text_el(fx, 104, fmt_num(n), 30, t["text"], 700))
        parts.append(text_el(fx, 128, label, 12, t["muted"]))

    # 草（週ごとの列 × 曜日の行）
    counts = sorted(d["contributionCount"] for w in weeks for d in w["contributionDays"]
                    if d["contributionCount"] > 0)

    def level(n):
        if n <= 0 or not counts:
            return -1
        for i, q in enumerate((0.25, 0.5, 0.75)):
            if n <= counts[min(len(counts) - 1, int(len(counts) * q))]:
                return i
        return 3

    cell, gap = 12, 3
    gy = 176
    last_month = None
    for wi, wk in enumerate(weeks):
        cx = x0 + wi * (cell + gap)
        for d in wk["contributionDays"]:
            lv = level(d["contributionCount"])
            fill = t["empty"] if lv < 0 else t["ramp"][lv]
            cy = gy + d["weekday"] * (cell + gap)
            parts.append(f'<rect x="{cx}" y="{cy}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}"/>')
        first = wk["contributionDays"][0]["date"]
        month = int(first[5:7])
        if month != last_month:
            soon = any(int(w["contributionDays"][0]["date"][5:7]) != month for w in weeks[wi + 1:wi + 3])
            if not (wi == 0 and soon):
                parts.append(text_el(cx, gy - 9, f"{month}月", 11, t["muted"]))
            last_month = month
    gb = gy + 7 * (cell + gap)

    # 凡例
    lx = W - 40
    items = [t["empty"]] + t["ramp"]
    lx -= text_width("多い", 11)
    parts.append(text_el(lx, gb + 18, "多い", 11, t["muted"]))
    for color in reversed(items):
        lx -= cell + gap
        parts.append(f'<rect x="{lx}" y="{gb + 8}" width="{cell}" height="{cell}" rx="2.5" fill="{color}"/>')
    lx -= 6
    parts.append(text_el(lx, gb + 18, "少ない", 11, t["muted"], anchor="end"))

    # 言語（公開リポジトリのコード量の合計）
    totals = {}
    colors = {}
    for r in repos:
        for name, color, size in r["languages"]:
            totals[name] = totals.get(name, 0) + size
            colors[name] = color or "#8b949e"
    langs = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    whole = sum(totals.values()) or 1
    top = langs[:6]
    rest = whole - sum(s for _, s in top)
    if rest > 0:
        top.append(("その他", rest))
        colors["その他"] = t["faint"]

    ly = gb + 54
    parts.append(
        f'<text x="{x0}" y="{ly}" font-family="{SANS}" font-size="13" font-weight="600" fill="{t["text"]}">よく使う言語'
        f'<tspan dx="10" font-size="12" font-weight="400" fill="{t["muted"]}">公開リポジトリのコード量</tspan></text>')
    bar_y, bar_w = ly + 14, W - 80
    parts.append(f'<clipPath id="bar"><rect x="{x0}" y="{bar_y}" width="{bar_w}" height="10" rx="5"/></clipPath>')
    parts.append('<g clip-path="url(#bar)">')
    bx = x0
    for name, size in top:
        seg = bar_w * size / whole
        parts.append(f'<rect x="{bx:.2f}" y="{bar_y}" width="{seg + 0.5:.2f}" height="10" fill="{readable(colors[name], t)}"/>')
        bx += seg
    parts.append("</g>")

    lx, ly2 = x0, bar_y + 36
    for name, size in top:
        label = f"{name}  {size / whole * 100:.1f}%"
        item_w = 16 + text_width(label, 12) + 26
        if lx + item_w > W - 40:
            lx, ly2 = x0, ly2 + 22
        parts.append(f'<circle cx="{lx + 5}" cy="{ly2 - 4}" r="5" fill="{readable(colors[name], t)}"/>')
        parts.append(
            f'<text x="{lx + 16}" y="{ly2}" font-family="{SANS}" font-size="12" fill="{t["text"]}">{escape(name)}'
            f'<tspan dx="6" fill="{t["muted"]}">{size / whole * 100:.1f}%</tspan></text>')
        lx += item_w

    h = ly2 + 34
    body = panel(6, 6, W - 12, h - 12, t) + "".join(parts)
    alt = (f"Activity — 過去1年のコントリビューション {cal['totalContributions']} / "
           f"コミット {cc['totalCommitContributions']} / 言語: "
           + ", ".join(f"{n} {s / whole * 100:.1f}%" for n, s in top))
    return svg_doc(W, h, body, alt), alt


def recent_events(repos, limit):
    # 1 つのリポジトリが埋め尽くさないよう、リポジトリごとに一番新しい出来事だけ使う
    events = []
    for r in repos:
        cands = [(rel["publishedAt"], rel["tagName"], r) for rel in r["releases"] if rel["publishedAt"]]
        cands.append((r["created"], "NEW", r))
        events.append(max(cands, key=lambda e: e[0]))
    events.sort(key=lambda e: e[0], reverse=True)
    return events[:limit]


def render_recent(t, events):
    row_h = 38
    h = 76 + len(events) * row_h + 14
    parts = [panel(6, 6, W - 12, h - 12, t)]
    x0 = 40
    parts.append(text_el(x0, 54, "最近の動き", 20, t["text"], 700))
    y = 96
    for i, (when, label, r) in enumerate(events):
        if i:
            parts.append(f'<line x1="{x0}" y1="{y - 25}" x2="{W - 40}" y2="{y - 25}" stroke="{t["faint"]}"/>')
        parts.append(text_el(x0, y, to_jst_date(when), 13, t["muted"], family=MONO))
        badge = truncate(label, 12, 120, mono=True)
        parts.append(text_el(x0 + 112, y, badge, 12, t["accent"], 700, MONO))
        name_x = x0 + 252
        parts.append(text_el(name_x, y, r["name"], 14, t["text"], 700, MONO))
        dx = name_x + text_width(r["name"], 14, mono=True) + 16
        if r["description"] and dx < W - 120:
            parts.append(text_el(dx, y, truncate(r["description"], 13, W - 40 - dx), 13, t["muted"]))
        y += row_h
    alt = "最近の動き — " + " / ".join(f"{to_jst_date(w)} {r['name']} {l}" for w, l, r in events)
    return svg_doc(W, h, "".join(parts), alt), alt


def render_section(t, label, n):
    h = 60
    parts = [
        f'<text x="10" y="34" font-family="{SANS}" font-size="19" font-weight="700" fill="{t["text"]}">'
        f'{escape(label)}<tspan dx="12" font-family="{MONO}" font-size="14" fill="{t["accent"]}">{n}</tspan></text>',
        f'<line x1="10" y1="48" x2="{W - 10}" y2="48" stroke="{t["faint"]}"/>',
    ]
    return svg_doc(W, h, "".join(parts), f"{label} — {n}")


def render_tile(t, r, width):
    h = 182
    cw = width - 12
    parts = [panel(6, 6, cw, h - 12, t)]
    px = 28
    right = width - 28

    tag = r["latest_tag"]
    tag_w = text_width(tag, 12, mono=True) + 12 if tag else 0
    name_max = right - px - (tag_w + 12 if tag else 0)
    parts.append(text_el(px, 46, truncate(r["name"], 16, name_max, mono=True), 16, t["text"], 700, MONO))
    if tag:
        parts.append(text_el(right, 45, tag, 12, t["accent"], 700, MONO, "end"))

    desc = r["description"] or "説明はまだありません"
    for i, line in enumerate(wrap(desc, 13, right - px, 3)):
        parts.append(text_el(px, 78 + i * 21, line, 13, t["muted"] if r["description"] else t["faint"]))

    fy = h - 30
    fx = px
    if r["language"]:
        parts.append(f'<circle cx="{fx + 5}" cy="{fy - 4}" r="5" fill="{readable(r["language_color"] or t["faint"], t)}"/>')
        parts.append(text_el(fx + 16, fy, r["language"], 12, t["text"]))
        fx += 16 + text_width(r["language"], 12) + 18
    if r["stars"]:
        parts.append(text_el(fx, fy, f"★ {r['stars']}", 12, t["muted"]))
    parts.append(text_el(right, fy, "更新 " + to_jst_date(r["pushed"]), 12, t["muted"], family=MONO, anchor="end"))

    alt = f"{r['name']} — {r['description']}"
    return svg_doc(width, h, "".join(parts), alt), alt


def render_footer(t):
    h = 44
    msg = "このページは公開リポジトリの情報から GitHub Actions で自動的に作り直しています"
    parts = [text_el(W / 2, 26, msg, 12, t["muted"], anchor="middle")]
    return svg_doc(W, h, "".join(parts), msg)


# ---------------------------------------------------------------- 書き出し

def picture(base, alt, width="100%"):
    return (
        f'<picture><source media="(prefers-color-scheme: dark)" srcset="{GEN_REL}/{base}-dark.svg">'
        f'<img src="{GEN_REL}/{base}-light.svg" width="{width}" alt="{escape(alt)}"></picture>'
    )


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_.-]", "-", s).lower()


def build(cfg, user, out_dir):
    repos = collect(user, cfg)
    counts = {}
    for r in repos:
        counts[r["category"]] = counts.get(r["category"], 0) + 1

    def write(base, theme_fn):
        alt = ""
        for mode, t in THEMES.items():
            res = theme_fn(t)
            svg, alt = res if isinstance(res, tuple) else (res, alt)
            with open(os.path.join(out_dir, f"{base}-{mode}.svg"), "w", encoding="utf-8", newline="\n") as f:
                f.write(svg)
        return alt

    md = [MARK_START]

    name = cfg.get("display_name") or user["login"]
    tagline = cfg.get("tagline") or (user.get("bio") or "").strip()
    write("hero", lambda t: render_hero(t, cfg, user, repos, counts))
    md.append(picture("hero", f"{name} — {tagline}"))
    md.append("")

    alt = write("stats", lambda t: render_stats(t, user, repos))
    md.append(picture("stats", alt))
    md.append("")

    events = recent_events(repos, cfg.get("recent_count", 7))
    if events:
        alt = write("recent", lambda t: render_recent(t, events))
        md.append(picture("recent", alt))
        md.append("")

    for cat in cfg["categories"]:
        items = [r for r in repos if r["category"] == cat["slug"]]
        if not items:
            continue
        sec = "section-" + cat["slug"]
        write(sec, lambda t, c=cat, n=len(items): render_section(t, c["label"], n))
        md.append(picture(sec, f"{cat['label']} — {len(items)}"))
        tiles = []
        for i, r in enumerate(items):
            # 奇数個のときは最後の 1 枚を全幅にする
            wide = len(items) % 2 == 1 and i == len(items) - 1
            base = "tile-" + safe_name(r["name"])
            alt = write(base, lambda t, rr=r, w=(W if wide else HALF): render_tile(t, rr, w))
            tiles.append(f'<a href="{escape(r["url"])}">{picture(base, alt, "100%" if wide else "50%")}</a>')
        md.append("".join(tiles))
        md.append("")

    links = cfg.get("links") or []
    if links:
        md.append('<p align="center">' + " · ".join(
            f'<a href="{escape(l["url"])}">{escape(l["label"])}</a>' for l in links) + "</p>")
        md.append("")

    write("footer", render_footer)
    md.append(picture("footer", "自動更新の説明"))
    md.append(MARK_END)
    return "\n".join(md)


def update_readme(block):
    if os.path.exists(README_PATH):
        with open(README_PATH, encoding="utf-8") as f:
            current = f.read()
    else:
        current = ""
    if MARK_START in current and MARK_END in current:
        head, rest = current.split(MARK_START, 1)
        _, tail = rest.split(MARK_END, 1)
        new = head + block + tail
    else:
        # 目印がまだ無いときは README 全体を置き換える
        new = block + "\n"
    with open(README_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("GITHUB_TOKEN が設定されていません")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)

    user = fetch(cfg["user"], token)

    # 一時フォルダに全部書き出してから入れ替える（途中で失敗しても前回分が残る）
    tmp = tempfile.mkdtemp(prefix="profile-gen-")
    try:
        block = build(cfg, user, tmp)
        # フォルダごと消すと同期ソフトなどに掴まれて失敗することがあるので、中身だけ入れ替える
        os.makedirs(GEN_DIR, exist_ok=True)
        fresh = set(os.listdir(tmp))
        for name in os.listdir(GEN_DIR):
            if name not in fresh:
                os.remove(os.path.join(GEN_DIR, name))
        for name in fresh:
            shutil.copyfile(os.path.join(tmp, name), os.path.join(GEN_DIR, name))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    update_readme(block)
    print(f"作り直しました: {len(os.listdir(GEN_DIR))} ファイル")


if __name__ == "__main__":
    main()
