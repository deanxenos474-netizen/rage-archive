"""rage's weekly picks: the ABC's "Feature Video" / "Wild One" pages (abc.net.au/rage/featured-videos, from Apr 2025)
matched to the song and to the Saturday morning where rage played its FEATURE / WILD ONE card before it
(the first Saturday morning New Music airing after the song's debut; owner's finding). Only mornings checked against a
recording (data/picks_proven.json) get cards: the rule missed once (15 Aug 2026).
Writes picks.json: {"cards": {"b-YYYYMMDD-N": [[place in playlist, "<song id>", "f" | "w"], ...]}, "songs": {"<song id>": "f" | "w"}}.
Only from FROM on: no 2025 Saturday morning recording exists to check the cards against (owner, 21 Dec 2026).
Every pick ever listed is kept in data/picks_list.json, in case the ABC drops old ones. Unmatched picks are printed, never guessed.
python tools/picks.py   (run daily by .github/workflows/update.yml, after update.py)"""
import json, re, sys, os, datetime, unicodedata, urllib.request

FROM = 20260101
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = ("https://www.abc.net.au/core-next/api/collection/rage/featured-videos?collectionId=9566760"
       "&rootMetaCollectionId=9566760&metaInMeta=false&offset={off}&size=50")


def fetch():
    items, seen, off = [], set(), 0
    while off < 5000:
        req = urllib.request.Request(API.format(off=off), headers={"User-Agent": "Mozilla/5.0"})
        d = json.load(urllib.request.urlopen(req, timeout=30))
        its = [i for i in ((d.get("collection") or {}).get("items") or []) if isinstance(i, dict) and i.get("articleLink")]
        new = [i for i in its if i["articleLink"] not in seen]
        if not new:
            break
        for i in new:
            seen.add(i["articleLink"])
            items.append({"title": i["cardTitle"], "date": i["cardAttributionPrepared"]["publishedDate"], "link": i["articleLink"]})
        off += 50
    return items


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("_and_", " and ").replace("&", " and ")
    s = re.sub(r"\((?:official|clean|censored|edited)[^)]*\)", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def lead(a):   # the main artist: before ft./featuring/with/x/&/and/,
    return norm(re.split(r"(?i)\s+(?:ft\.?|feat\.?|featuring|with|x|&|and|_and_)\s+|,", a)[0])


def main():
    store = os.path.join(ROOT, "data", "picks_list.json")
    kept = {i["link"]: i for i in (json.load(open(store, encoding="utf-8")) if os.path.exists(store) else [])}
    new = fetch()
    if not new:
        sys.exit("the ABC's list came back empty; nothing changed")
    kept.update({i["link"]: i for i in new})
    items = sorted(kept.values(), key=lambda i: (i["date"], i["link"]), reverse=True)
    json.dump(items, open(store, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=1)
    s = json.load(open(os.path.join(ROOT, "songs.json"), encoding="utf-8"))
    b = json.load(open(os.path.join(ROOT, "broadcasts.json"), encoding="utf-8"))
    A, S = s["artists"], s["songs"]
    by_title = {}
    for i, x in enumerate(S):
        by_title.setdefault(norm(x[1]), []).append(i)
    # every playlist with its link key (date + 1st/2nd... that day, as the site numbers them) and airing dates per song
    ordn, sat, airs, tracks = {}, {}, {}, {}
    for l in b["lists"]:
        ordn[l[0]] = ordn.get(l[0], 0) + 1
        key = f"b-{l[0]}-{ordn[l[0]]}"
        tracks[key] = l[3]
        for i in l[3]:
            airs.setdefault(i, []).append(l[0])
        if re.match(r"(?i)saturday morning", l[1]):
            # the cards play in the New Music part only (owner, 7 Dec 2026): field 8 = [[start index, segment], ...]
            seg = l[8] if len(l) > 8 and l[8] else []
            starts = [p for p, _ in seg]
            for p, name in seg:
                if name != "new":
                    continue
                end = min([q for q in starts if q > p], default=len(l[3]))
                for n in range(p, end):
                    sat.setdefault(l[3][n], []).append((l[0], key, n))
    out, songs, miss = {}, {}, []
    for it in items:
        m = re.match(r"(?i)\s*(feature video|wild one)\s*:\s*(.+?)\s+[-–]\s+(.+?)\s*$", it["title"])
        if not m:
            miss.append((it["title"], "title not understood")); continue
        kind = "f" if m.group(1).lower().startswith("feature") else "w"
        art, tit = m.group(2), m.group(3)
        pub = int(it["date"][:10].replace("-", ""))
        cands = [i for i in by_title.get(norm(tit), []) if lead(A[S[i][0]]) == lead(art) or norm(art) in norm(A[S[i][0]])]
        hits = []
        for i in cands:
            debut = min(airs.get(i, [99999999]))
            for d, key, n in sorted(sat.get(i, [])):
                if d >= debut and abs((datetime.date(d // 10000, d // 100 % 100, d % 100)
                                       - datetime.date(pub // 10000, pub // 100 % 100, pub % 100)).days) <= 14:
                    hits.append((d, key, i, n)); break
        if len(cands) == 1 and (hits[0][0] if len(hits) == 1 else pub) >= FROM:
            songs[S[cands[0]][8]] = kind   # the label: also for picks that never got a Saturday morning card
        if len(hits) != 1:
            miss.append((it["title"], f"{len(cands)} songs, {len(hits)} Saturday mornings near {pub}")); continue
        d, key, i, n = hits[0]
        if d < FROM:
            continue
        out.setdefault(key, []).append([n, S[i][8], kind])   # n = place in that playlist (0 = first song), in case a song plays twice
    # only cards a recording has shown (owner, 21 Dec 2026: 15 Aug's card came before a different song than the ABC's pick);
    # data/picks_proven.json lists the Saturday mornings checked against a recording
    proven = json.load(open(os.path.join(ROOT, "data", "picks_proven.json"), encoding="utf-8"))
    dropped = sum(len(v) for k, v in out.items() if k not in proven)
    out = {k: v for k, v in out.items() if k in proven}
    print(f"{dropped} predicted cards left out until a recording shows them")
    # cards seen in a recording for songs the ABC never listed
    for x in json.load(open(os.path.join(ROOT, "data", "picks_seen.json"), encoding="utf-8")):
        tr, n = tracks.get(x["b"], []), x["song"] - 1
        if n >= len(tr) or norm(S[tr[n]][1]) != norm(x["title"]) or lead(A[S[tr[n]][0]]) != lead(x["artist"]):
            miss.append((f"{x['artist']} - {x['title']}", f"picks_seen.json: not song {x['song']} of {x['b']} any more")); continue
        sid = S[tr[n]][8]
        songs[sid] = x["kind"]
        if not any(c[0] == n for c in out.get(x["b"], [])):
            out.setdefault(x["b"], []).append([n, sid, x["kind"]])
    res = {"cards": {k: sorted(v) for k, v in sorted(out.items())}, "songs": dict(sorted(songs.items()))}
    json.dump(res, open(os.path.join(ROOT, "picks.json"), "w", encoding="utf-8", newline="\n"), separators=(",", ":"))
    print(f"{sum(len(v) for v in out.values())} cards on {len(out)} Saturday mornings, {len(songs)} songs labelled; {len(miss)} picks without a card:")
    for t, why in miss:
        print("  ", t.encode("ascii", "replace").decode(), "|", why)


if __name__ == "__main__":
    main()
