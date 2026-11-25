"""
collect_lines.py - runs on GitHub Actions every ~20 minutes: saves ESPN's men's college basketball lines for games that have not started.

Standard library only.  Polls today's, tomorrow's and the day after's ESPN slates (ESPN dates are US Eastern), so a line is caught the moment it
is first posted (the opening line), and every move after.  Appends to data/lines_<slate date>.csv.

A row is written when it is the first time we see the game with a line, when the total or spread has CHANGED since the last row, or when the game is
within 3 hours of tip (every pull, so the last row before tip is the closing line and its gap to tip is exact).  That keeps the files small.
"""
import csv
import datetime as dt
import json
import re
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

URL = ("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates={date}&groups=50&limit=400")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}
FIELDS = ["ts_utc", "date", "away_loc", "away_name", "away_short", "home_loc", "home_name", "home_short", "tip_utc", "provider", "total", "spread"]
DATA = Path(__file__).parent / "data"
NEAR_TIP_MIN = 180
DAYS_AHEAD = 2


def get(date):
    req = urllib.request.Request(URL.format(date=date), headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("events", [])


def parse_spread(odds, home_abbr):
    """home-perspective spread (negative = home favoured) from ESPN's 'details' string."""
    det = (odds.get("details") or "").strip()
    if not det:
        return None
    if det.upper() in ("EVEN", "PK", "PICK"):
        return 0.0
    m = re.match(r"^(.+?)\s+([+-]?\d+(?:\.\d+)?)$", det)
    if not m:
        return None
    abbr, num = m.group(1).strip(), float(m.group(2))
    return num if abbr.upper() == (home_abbr or "").upper() else -num


def iso_utc(raw):
    try:
        t = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return ""


def row_for(ev, ts, date):
    comp = ev["competitions"][0]
    teams = {c["homeAway"]: c for c in comp["competitors"]}
    h, a = teams["home"], teams["away"]
    state = ((ev.get("status") or {}).get("type") or {}).get("state", "")
    if state != "pre":
        return None
    odds = (comp.get("odds") or [{}])[0]
    total = odds.get("overUnder")
    spread = parse_spread(odds, h["team"].get("abbreviation"))
    if total is None and spread is None:
        return None
    t = lambda c, k: c["team"].get(k) or ""
    return {"ts_utc": ts, "date": date, "away_loc": t(a, "location"), "away_name": t(a, "displayName"), "away_short": t(a, "shortDisplayName"),
            "home_loc": t(h, "location"), "home_name": t(h, "displayName"), "home_short": t(h, "shortDisplayName"),
            "tip_utc": iso_utc(ev.get("date") or comp.get("date")), "provider": (odds.get("provider") or {}).get("name") or "",
            "total": "" if total is None else total, "spread": "" if spread is None else spread}


def last_state(path):
    """{(away_name, home_name): (total, spread)} of the last row already saved for each game."""
    out = {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                out[(r["away_name"], r["home_name"])] = (str(r["total"]), str(r["spread"]))
    return out


def main():
    now = dt.datetime.now(dt.timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    et = now.astimezone(ZoneInfo("America/New_York")).date()
    DATA.mkdir(exist_ok=True)
    wrote = seen = 0
    for k in range(0, DAYS_AHEAD + 1):
        date = (et + dt.timedelta(days=k)).strftime("%Y%m%d")
        try:
            events = get(date)
        except Exception as e:
            print(f"{date}: ESPN error {type(e).__name__}: {e}")
            continue
        path = DATA / f"lines_{date}.csv"
        last = last_state(path)
        new = []
        for ev in events:
            try:
                r = row_for(ev, ts, date)
            except Exception:
                continue
            if r is None:
                continue
            seen += 1
            key = (r["away_name"], r["home_name"])
            tip = dt.datetime.strptime(r["tip_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc) if r["tip_utc"] else None
            near = tip is not None and (tip - now).total_seconds() / 60 <= NEAR_TIP_MIN
            if key not in last or last[key] != (str(r["total"]), str(r["spread"])) or near:
                new.append(r)
        if new:
            is_new = not path.exists()
            with open(path, "a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                if is_new:
                    w.writeheader()
                w.writerows(new)
            wrote += len(new)
    print(f"{ts}: {seen} games with lines not yet started, {wrote} rows written")


if __name__ == "__main__":
    sys.exit(main())
