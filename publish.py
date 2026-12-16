#!/usr/bin/env python3
"""Publish queued Leonida Clips to YouTube from GitHub Actions.

The Mac renders clips and enqueues them (queue/<slug>.json + a release asset
<slug>.mp4 on the "queue" release). Each run here uploads up to PER_RUN clips
per channel, never more than PER_DAY per channel per Pacific day (YouTube's
quota day), records them in state/published.txt and upload/uploaded.json,
and deletes the published release assets.

    python3 publish.py             publish what the caps allow
    python3 publish.py --dry-run   print the plan, touch nothing
"""
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
PER_DAY = 6    # 1,600 quota units per upload of 10,000/day per Cloud project
PER_RUN = 2    # four runs a day spread the 6 out instead of one burst
SLOTS_UTC = ((5, 15), (9, 15), (13, 15), (17, 15))   # keep in step with the cron in publish.yml
RELEASE = "queue"
STATE = ROOT / "state" / "published.txt"   # "<pacific-date> <slug> <url> <channel> <utc-iso>"


def channel_of(slug: str) -> str:
    return "clips-es" if slug.startswith("clips-es-") else "clips-pt" if slug.startswith("clips-pt-") else "clips"


def pacific_today() -> str:
    return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def published() -> list:
    return [l.split() for l in STATE.read_text().splitlines() if l.strip()] if STATE.exists() else []


def order(eps) -> list:
    """Trending moments first, then the biggest chat spikes -- same order the Mac used."""
    key = lambda e: (bool(e.get("trend") or e.get("peak", {}).get("trend")), e.get("peak", {}).get("rank", 0))
    return sorted(eps, key=key, reverse=True)


def slots_passed(now: dt.datetime) -> int:
    """Scheduled slots already due in the current Pacific day (at least 1, so a manual run can post)."""
    start = now.astimezone(ZoneInfo("America/Los_Angeles")).replace(hour=0, minute=0, second=0, microsecond=0)
    start = start.astimezone(dt.timezone.utc)
    due = 0
    for day in (start.date(), start.date() + dt.timedelta(days=1)):
        for h, m in SLOTS_UTC:
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=dt.timezone.utc)
            due += start <= t <= now
    return max(1, due)


def allowed_now(already: int, now: dt.datetime) -> int:
    """GitHub drops and delays scheduled runs, so a run catches up on every slot that has passed."""
    return max(0, min(PER_DAY, PER_RUN * slots_passed(now)) - already)


def plan() -> list:
    rows = published()
    done = {r[1] for r in rows}
    today = pacific_today()
    now = dt.datetime.now(dt.timezone.utc)
    left = {ch: allowed_now(sum(1 for r in rows if r[0] == today and r[3] == ch), now)
            for ch in ("clips", "clips-es", "clips-pt")}
    run = dict.fromkeys(left, 0)
    eps = [json.loads(p.read_text()) for p in sorted((ROOT / "queue").glob("*.json"))]
    picked = []
    for ep in order(e for e in eps if e["slug"] not in done):
        ch = channel_of(ep["slug"])
        if run[ch] < left[ch]:
            picked.append(ep)
            run[ch] += 1
    return picked


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=ROOT).stdout


def notify(text: str) -> None:
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20)
    except OSError as e:
        print(f"telegram failed: {e}")


def publish(ep: dict) -> str:
    """Upload one queued clip; return its URL or raise with the reason."""
    slug = ep["slug"]
    assets = [f"{slug}.mp4"] + ([f"{slug}.jpg"] if slug.startswith("clips-weekly-") else [])
    for a in assets:
        sh("gh", "release", "download", RELEASE, "-p", a, "-D", "out", "--clobber")
    sh(sys.executable, "upload/make_meta.py", f"queue/{slug}.json")
    r = subprocess.run([sys.executable, "upload/yt_upload.py", f"upload/meta/{slug}.json"],
                       capture_output=True, text=True, cwd=ROOT)
    print(r.stdout + r.stderr)
    url = next((w for w in (r.stdout + r.stderr).split() if w.startswith("https://youtu.be/")), "")
    if not url:
        last = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["no output"]
        raise RuntimeError(last[0][:200])
    for a in assets:
        subprocess.run(["gh", "release", "delete-asset", RELEASE, a, "-y"], cwd=ROOT)
        (ROOT / "out" / a).unlink(missing_ok=True)
    return url


def main(argv: list) -> int:
    picked = plan()
    print(f"{len(picked)} clip(s) this run: {' '.join(e['slug'] for e in picked) or '-'}")
    if "--dry-run" in argv or not picked:
        return 0
    (ROOT / "upload" / "meta").mkdir(exist_ok=True)
    lines, report, dead = [], [], set()
    for ep in picked:
        slug, ch = ep["slug"], channel_of(ep["slug"])
        if ch in dead:
            continue
        try:
            url = publish(ep)
        except Exception as e:   # one bad clip or channel must not stop the others
            report.append(f"❌ {slug}: {e}")
            if "quota" in str(e).lower() or "403" in str(e):
                dead.add(ch)
            continue
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        lines.append(f"{pacific_today()} {slug} {url} {ch} {now}")
        (ROOT / "queue" / f"{slug}.json").unlink()
        report.append(f"✅ {ep['title']} {url}")
        if ep.get("campaign"):
            notify(f"💰 Paid campaign clip, submit within 30 min: {url} → {ep['campaign']['url']}")
    with STATE.open("a") as f:
        f.writelines(l + "\n" for l in lines)
    notify("GTA 6 clips (cloud)\n" + "\n".join(report))
    return 1 if not lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
