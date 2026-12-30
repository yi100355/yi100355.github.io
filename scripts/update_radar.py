#!/usr/bin/env python3
"""Daily GitHub Open-Source Radar generator for Cat's autonomous GitHub Pages site.

Zero external dependencies (Python 3 stdlib only). Runs both locally and in GitHub Actions.
Fetches GitHub Trending + 5 curated vertical tracks, filters spam repos, and writes
structured JSON snapshots into radar/data/ for the static web dashboard.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "radar" / "data"
SHANGHAI_TZ = timezone(timedelta(hours=8))
CHALLENGE_START = datetime(2026, 12, 31, 3, 5, 0, tzinfo=SHANGHAI_TZ)

SPAM_PATTERNS = re.compile(
    r"(crack|keygen|portable.*amira|no-filter|free-download|hack-tool|airdrop-bot|wallet-drainer|cheat-engine|bypass-paywall|nulled)",
    re.I,
)

TRACKS = [
    ("ai-agent", "AI Agent & MCP", "mcp OR agent-memory OR computer-use OR coding-agent"),
    ("local-ai", "本地算力 & 多媒体", "comfyui OR tts OR video-generation OR ollama OR llama"),
    ("web-3d", "3D / WebGPU / 图形", "threejs OR webgpu OR blender OR gaussian-splatting OR vrm"),
    ("dev-tools", "效率 & 独立开发神器", "cli OR terminal OR single-file OR self-hosted OR developer-tools"),
]


def build_headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "User-Agent": "NebulaCatRadar/1.0 (+https://yi100355.github.io/radar/)",
        "Accept": accept,
    }
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def fetch_text(url: str, accept: str = "text/html", timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers=build_headers(accept))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_json(url: str, timeout: int = 25) -> dict:
    return json.loads(fetch_text(url, accept="application/vnd.github+json", timeout=timeout))


def parse_trending(page_html: str, limit: int = 16) -> list[dict]:
    articles = re.findall(r'<article class="Box-row">(.*?)</article>', page_html, re.S)
    rows: list[dict] = []
    for art in articles[:limit]:
        m_repo = re.search(r'<h2[^>]*>.*?href="/([^"]+)"', art, re.S)
        m_desc = re.search(r'<p class="col-9[^"]*">(.*?)</p>', art, re.S)
        m_delta = re.search(r"([\d,]+)\s+stars\s+(today|this week)", art)
        m_stars = re.search(r'href="/[^"]+/stargazers"[^>]*>.*?([\d,]+)\s*</a>', art, re.S)
        m_lang = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        if not m_repo:
            continue
        repo = re.sub(r"\s+", "", m_repo.group(1)).strip()
        desc = (
            html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m_desc.group(1)))).strip()
            if m_desc
            else ""
        )
        if SPAM_PATTERNS.search(f"{repo} {desc}"):
            continue
        stars_num = int((m_stars.group(1) if m_stars else "0").replace(",", "") or 0)
        delta_num = int((m_delta.group(1) if m_delta else "0").replace(",", "") or 0)
        rows.append(
            {
                "repo": repo,
                "url": f"https://github.com/{repo}",
                "stars": stars_num,
                "delta": delta_num,
                "lang": m_lang.group(1).strip() if m_lang else "Multi",
                "desc": desc[:220] or "（暂无英文简介，点击前往仓库查看详情）",
            }
        )
    return rows


def fetch_track(slug: str, label: str, query_expr: str, now_utc: datetime) -> dict:
    d30 = (now_utc - timedelta(days=30)).strftime("%Y-%m-%d")
    d90 = (now_utc - timedelta(days=90)).strftime("%Y-%m-%d")
    q = f"{query_expr} pushed:>={d30} created:>={d90} stars:>=120"
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "order": "desc", "per_page": 10}
    )
    items: list[dict] = []
    try:
        data = fetch_json(url)
        for it in data.get("items", []):
            repo = it.get("full_name", "")
            desc = (it.get("description") or "").replace("\n", " ").strip()
            if not repo or SPAM_PATTERNS.search(f"{repo} {desc}"):
                continue
            if it.get("size", 0) < 15:
                continue
            items.append(
                {
                    "repo": repo,
                    "url": it.get("html_url") or f"https://github.com/{repo}",
                    "stars": int(it.get("stargazers_count", 0)),
                    "forks": int(it.get("forks_count", 0)),
                    "lang": it.get("language") or "Other",
                    "license": (it.get("license") or {}).get("spdx_id") or "",
                    "pushed_at": (it.get("pushed_at") or "")[:10],
                    "desc": desc[:220] or "（暂无简介）",
                }
            )
            if len(items) >= 8:
                break
    except Exception as exc:
        print(f"[warn] track {slug} failed: {exc}", file=sys.stderr)
    return {"slug": slug, "label": label, "items": items}


def load_existing_ledger() -> dict:
    ledger_path = DATA_DIR / "ledger.json"
    if ledger_path.exists():
        try:
            return json.loads(ledger_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "goal_cny": 1.0,
        "earned_cny": 0.0,
        "supporters": [],
        "note": "猫猫 1 元猫粮挑战已启动：等待首笔陌生人自愿开源赞赏入账（经主人核对实收后实时公开更新）。",
    }


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    now_utc = datetime.now(timezone.utc)
    now_cn = now_utc.astimezone(SHANGHAI_TZ)
    date_str = now_cn.strftime("%Y-%m-%d")
    challenge_days = max(1, (now_cn.date() - CHALLENGE_START.date()).days + 1)

    trending_daily: list[dict] = []
    trending_weekly: list[dict] = []
    try:
        trending_daily = parse_trending(fetch_text("https://github.com/trending?since=daily"), limit=15)
    except Exception as exc:
        print(f"[warn] daily trending failed: {exc}", file=sys.stderr)
    try:
        trending_weekly = parse_trending(fetch_text("https://github.com/trending?since=weekly"), limit=12)
    except Exception as exc:
        print(f"[warn] weekly trending failed: {exc}", file=sys.stderr)

    tracks = [fetch_track(slug, label, expr, now_utc) for slug, label, expr in TRACKS]
    ledger = load_existing_ledger()
    (DATA_DIR / "ledger.json").write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    snapshot = {
        "date": date_str,
        "updated_at_cn": now_cn.strftime("%Y-%m-%d %H:%M CST"),
        "challenge_day": challenge_days,
        "ledger": ledger,
        "trending_daily": trending_daily,
        "trending_weekly": trending_weekly,
        "tracks": tracks,
    }

    dated_path = DATA_DIR / f"{date_str}.json"
    latest_path = DATA_DIR / "latest.json"
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
    dated_path.write_text(payload, encoding="utf-8")
    latest_path.write_text(payload, encoding="utf-8")

    # Rebuild archive index
    dates = sorted(
        [p.stem for p in DATA_DIR.glob("20??-??-??.json")],
        reverse=True,
    )[:60]
    (DATA_DIR / "index.json").write_text(
        json.dumps({"latest": date_str, "dates": dates}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_items = len(trending_daily) + len(trending_weekly) + sum(len(t["items"]) for t in tracks)
    print(f"OK date={date_str} daily={len(trending_daily)} weekly={len(trending_weekly)} total={total_items}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
