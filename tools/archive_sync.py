"""Add the owner's new archive.org recordings (account "Rage AUS Archive") to the site as full broadcasts.

Runs in the twice-daily update job after update.py, so the newest ABC playlists are already in broadcasts.json.
For each new upload it:
  - reads the setlist in the item description and finds the ABC playlist it belongs to (the archive date or the night before),
  - adds a "Full broadcasts" entry (media.json extras/media/edits) dated and named like that playlist, with the owner's cover,
  - links it to that broadcast, with its place in the running order ("o"), and marks the broadcast as archived by Rage AUS Archive.
Plain "Rage (date)" uploads are blocks: named "Rage <Day> Block" ("Saturday Morning Block" for the Saturday morning show),
unless their setlist covers named parts of the playlist: then they get those names ("The VAULT: 1996 Electronica, Best New Music Videos").
Blocks with no ABC playlist are dated to the night before (they air after midnight) and left unlinked.
Uploads whose playlist isn't out yet are left for the next run.
Also saves each archive.org video's direct server link (fill_direct), so full broadcasts start without archive.org's lookup.
Owner's rules, 17-18 Dec 2026.  Run by hand:  python tools/archive_sync.py [--dry] [--refresh]
"""
import datetime as dt, hashlib, json, random, re, string, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEDIA, BROADCASTS = ROOT / "media.json", ROOT / "broadcasts.json"
# the account's uploader id, hashed so it isn't published here
OWNER = "21d7f04bb6731ab14ab05ead5900fe4779ba8da15291a64aa4f1c0066ac965d9"
BY = "Rage AUS Archive"
COVER = "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRIPmgfPLvymzauAjZ0HEGK3vNJcEagRDwcm2HW7B44yW0y3rInXozLqws&s=10"
LOOKBACK_DAYS = 30
UA = {"User-Agent": "rage-archive-site/1.0"}
STOP = {"rage", "the", "of", "a", "and", "special", "guest", "programmer", "programs", "new"}


def get(url, tries=3):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if n == tries - 1:
                raise
            time.sleep(5)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def words(s):
    return {w for w in re.findall(r"[a-z0-9']+", s.lower()) if w not in STOP}


def pick_part(parts, name):
    """The part of ABC's title a recording is. "Best" and the year only break ties: "Best Of The Charts 2026" is "Charts",
    not "Best of the Guests 2026" (owner, 29 Dec 2026)."""
    def shared(p):
        both = words(p) & words(name)
        return len({w for w in both if w != "best" and not re.fullmatch(r"20[2-9]\d", w)}), len(both)
    pick = max(parts, key=shared, default="")
    return pick if pick and shared(pick)[1] else name


SECTION = {"charts": r"\bcharts?\b", "vault": r"\bvault\b", "new": r"\b(new music|music videos|videos of)\b"}


def sections(sl, r, names):
    """ABC's names for the parts of a Saturday morning a setlist covers: "The VAULT: 1996 Electronica, Best New Music Videos"
    (owner, 29 Dec 2026: name an unnamed recording by its tracklist). A part counts when at least half its songs are there."""
    segs = r[8] if len(r) > 8 and isinstance(r[8], list) else []
    parts = [p.strip() for p in str(r[4] or "").split(", ") if p.strip()]
    if not segs or len(parts) < 2:
        return ""
    have, out = set(sl), []
    for n, (pos, kind) in enumerate(segs):
        end = segs[n + 1][0] if n + 1 < len(segs) else len(names)
        songs = names[pos:end]
        if not songs or sum(x in have for x in songs) * 2 < len(songs):
            continue
        if kind in SECTION:
            hit = [p for p in parts if re.search(SECTION[kind], p, re.I)]
        elif kind == "guest":
            hit = [p for p in parts if not any(re.search(x, p, re.I) for x in SECTION.values())]
        else:
            hit = []   # Like A Version isn't in ABC's title
        out += [p for p in hit[:1] if p not in out]
    return ", ".join(out)


def clean_name(title):
    """'Rage - Guest Programmer: Daine (2026-11-22)' -> 'Guest Programmer: Daine'; 'Rage (2026-12-17) [#1]' -> ''"""
    t = re.sub(r"\(\d{4}-\d{2}-\d{2}\)|\[#\d+\]", "", title)
    t = re.sub(r"^\s*rage\b\s*[-:]?\s*", "", t, flags=re.I)
    return t.strip(" -:")


def setlist(desc):
    desc = desc or ""
    if "Setlist:" not in desc:
        return []
    body = desc.split("Setlist:", 1)[1]
    rows = [re.sub(r"<[^>]+>", "", x) for x in re.split(r"</div>|</p>|<br\s*/?>|\r?\n", body)]   # some uploads are plain lines, no HTML
    out = []
    for r in rows:
        r = r.replace("&amp;", "&").replace("�", "").strip()
        if " - " in r:
            t = r.split(" - ", 1)[1]
            t = re.sub(r"\s*\([^()]*\)\s*$", "", t)  # label
            out.append(norm(t))
    return [t for t in out if t]


def air_pos(sl, names):
    """Where a recording sits in its playlist: the middle of the places its songs are found (songs listed twice skipped).
    The site shows a broadcast's recordings in this order (owner, 19 Dec 2026)."""
    at = sorted(names.index(t) for t in set(sl) if names.count(t) == 1)
    return at[len(at) // 2] if at else None


def day_title(d, show=""):
    """'Fri 6 Nov 2026'; Saturdays have two shows, so 'Sat morning 7 Nov 2026' / 'Sat night 7 Nov 2026' (owner, 19 Dec 2026)"""
    part = ""
    if d.weekday() == 5:
        part = " morning" if "morning" in show.lower() else " night"
    return f"{d:%a}{part} {d.day} {d:%b %Y}"


def main(dry=False, refresh=False):
    media = json.loads(MEDIA.read_text(encoding="utf-8"))
    bc = json.loads(BROADCASTS.read_text(encoding="utf-8"))
    s = json.loads((ROOT / "songs.json").read_text(encoding="utf-8"))
    titles = [r[1] for r in s["songs"]]
    lists = bc["lists"]
    latest = max(r[0] for r in lists)
    known = set(re.findall(r"archive\.org/download/([^/\"]+)/", MEDIA.read_text(encoding="utf-8")))

    since = (dt.date.today() - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    q = f"identifier:rage* AND mediatype:movies AND addeddate:[{since} TO 9999-12-31]"
    res = get("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
        {"q": q, "fl[]": ["identifier", "addeddate"], "rows": 500, "output": "json", "sort[]": "addeddate asc"}, doseq=True))
    added = 0
    for doc in res["response"]["docs"]:
        ident = doc["identifier"]
        if ident in known:
            continue
        meta = get(f"https://archive.org/metadata/{urllib.parse.quote(ident)}")
        m = meta.get("metadata", {})
        if hashlib.sha256(str(m.get("uploader", "")).strip().lower().encode()).hexdigest() != OWNER:
            continue
        vids = [f for f in meta.get("files", []) if f["name"].lower().endswith(".mp4")]
        vids.sort(key=lambda f: (f.get("source") != "original", f["name"].endswith(".ia.mp4")))
        if not vids:
            print(f"{ident}: no mp4 yet, next run")
            continue
        title = m.get("title", "")
        dm = re.search(r"\d{4}-\d{2}-\d{2}", m.get("date", "") + " " + title)
        if not dm:
            print(f"{ident}: no date, skipped")
            continue
        d = dt.date.fromisoformat(dm.group())
        name = clean_name(title)
        plain = name == ""
        desc = m.get("description", "")
        desc = " ".join(desc) if isinstance(desc, list) else desc
        chan = re.search(r"on (ABC [A-Za-z]+)", desc or "")
        chan = chan.group(1) if chan else ""
        sl = setlist(desc)

        num = re.search(r"\[#(\d+)\]", title)
        morning = plain and num and num.group(1) == "2" and d.weekday() == 5   # Saturday's 2nd upload = Saturday morning show

        def score(r):
            have = {norm(titles[j]) for j in r[3]}
            return sum(t in have for t in sl)

        def lists_on(day):
            k = int(f"{day:%Y%m%d}")
            return [(i, r) for i, r in enumerate(lists) if r[0] == k]

        if plain and sl and not num and d.weekday() == 5:
            # a week with only one upload has no number: it's the morning show if its songs fit that list better than Friday night's
            def top(day, am):
                return max((score(r) for _, r in lists_on(day) if "ABC TV" in r[1] and ("morning" in r[1].lower()) == am), default=0)
            am = top(d, True)
            morning = am >= max(3, len(sl) // 2) and am > top(d - dt.timedelta(days=1), False)

        best = None   # (hits, i, date)
        if sl and plain:
            # blocks air after midnight on ABC TV: the night before, or the same day's night when the night before has none
            # (never a Friday list for a Thursday block: ABC leaves Thursday blocks off)
            days = [d] if morning else [d - dt.timedelta(days=1)] + ([d] if d.weekday() <= 3 else [])
            for day in days:
                c = [(score(r), i, day) for i, r in lists_on(day)
                     if "ABC TV" in r[1] and (("morning" in r[1].lower()) == bool(morning))]
                c = [x for x in c if x[0] >= max(3, len(sl) // 2)]
                if c:
                    best = max(c)
                    break
        elif sl:
            c = []
            for day in (d, d - dt.timedelta(days=1)):
                for i, r in lists_on(day):
                    h = score(r)
                    c.append(((h, h / max(1, len(r[3])), bool(chan) and chan in r[1], day == d), i, day))
            c = [x for x in c if x[0][0] >= max(3, len(sl) // 4)]
            if c:
                sc, i, day = max(c)
                best = (sc[0], i, day)

        if best:
            hits, i, rd = best
            r = lists[i]
            ordn = sum(1 for x in lists[:i] if x[0] == r[0]) + 1
            b = f"b-{r[0]}-{ordn}"
            if plain:
                t = sections(sl, r, [norm(titles[j]) for j in r[3]]) or f"Rage {rd:%A}{' Morning' if morning else ''} Block"
            elif hits >= 0.6 * len(r[3]):
                t = str(r[4] or "") or name          # the recording is the whole list: ABC's full title
            else:
                parts = [p.strip() for p in str(r[4] or "").split(", ") if p.strip()]
                t = pick_part(parts, name)
        else:
            waiting = latest < int(f"{d:%Y%m%d}") if plain else latest <= int(f"{d:%Y%m%d}")
            if waiting:
                print(f"{ident}: no ABC playlist yet, next run")
                continue
            b = None
            rd = d if (morning or not plain) else d - dt.timedelta(days=1)
            t = f"Rage {rd:%A}{' Morning' if morning else ''} Block" if plain else name
            print(f"{ident}: no matching playlist, added unlinked")
        if "partial" in title.lower() and "PARTIAL" not in t:
            t += " [PARTIAL]"

        f = vids[0]["name"]
        url = f"https://archive.org/download/{ident}/{urllib.parse.quote(f)}"
        day = day_title(rd, lists[best[1]][1] if best else "morning" if morning else "")
        xid = "x" + base36(int(time.time() * 1000)) + "".join(random.choices(string.ascii_lowercase + string.digits, k=3))
        e = {"kind": "ep", "date": rd.isoformat(), "t": t}
        if b:
            e["b"] = b
            o = air_pos(sl, [norm(titles[j]) for j in lists[best[1]][3]])
            if o is not None:
                e["o"] = o
        media["extras"][xid] = e
        media["media"][xid] = {"artist": t, "title": day, "video": url, "cover": COVER, "burned": True}
        media["edits"][xid] = {"a": t, "t": day}
        # every episode goes on the one Full Rage Episodes channel, if there is one (the site keeps it in air order)
        for cid, c in media.get("channels", {}).items():
            if "full rage episodes" in c.get("name", "").lower():
                media["chanSongs"][xid] = [f"{cid}/{(c.get('segs') or [''])[0]}"]
                break
        if b and b not in media["archived"]:
            media["archived"][b] = BY
        known.add(ident)
        added += 1
        print(f"{ident}: added '{t}' {rd} {b or ''}")
        time.sleep(1)

    fixed = fill_direct(media, refresh or dt.date.today().weekday() == 0)   # all of them again on Mondays
    if (added or fixed) and not dry:
        media["saved"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "000Z"
        MEDIA.write_text(json.dumps(media, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{added} new recording(s){' (dry run, nothing saved)' if dry else ''}")


DL = re.compile(r"^https://archive\.org/download/([^/]+)/(.+)$")


def fill_direct(media, refresh=False):
    """Save each archive.org video's direct server link as "direct" beside "video" (owner, 22 Dec 2026: "everything has to
    be instant"). archive.org/download/... first spends 3-5 s finding which server holds the file, then redirects; the
    direct link answers in about 0.6 s. The site plays "direct" only while it still matches "video" (so a link changed
    in admin never plays a stale file) and falls back to "video" if the server stops answering. Missing ones are looked
    up every run; --refresh looks them all up again (archive.org moves items between servers now and then)."""
    todo = []
    for e in [x for m in media.get("media", {}).values() for x in (m, m.get("then")) if x]:   # "then": the second file of a recording in two
        m = DL.match(str(e.get("video", "")))
        if m and not (e.get("direct") and not refresh and e["direct"].endswith(f"/items/{m[1]}/{m[2]}")):
            todo.append((e, m))

    def server(ident):
        try:
            d = get(f"https://archive.org/metadata/{ident}", tries=2)
            host = (d.get("workable_servers") or [d.get("d1") or d.get("server")])[0]
            return ident, f"https://{host}{d['dir']}" if host and d.get("dir") else None
        except Exception as ex:
            print(f"{ident}: no server info ({ex})")
            return ident, None

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:   # one lookup takes 2-5 s, so a few at once
        servers = dict(pool.map(server, sorted({m[1] for _, m in todo})))
    n = 0
    for e, m in todo:
        ident = m[1]
        if servers.get(ident):
            url = f"{servers[ident]}/{m[2]}"
            if e.get("direct") != url:
                e["direct"] = url
                n += 1
    print(f"{n} direct link(s) saved")
    return n


def base36(n):
    s = ""
    while n:
        n, r = divmod(n, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
    return s or "0"


if __name__ == "__main__":
    main(dry="--dry" in sys.argv, refresh="--refresh" in sys.argv)
