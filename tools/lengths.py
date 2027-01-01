"""How long every video on the channels runs: lengths.json {YouTube id or video link: seconds}. The live channels need it, as everyone's
TV works out from the time alone what's on and how far in. Runs after every publish (.github/workflows/lengths.yml) and only looks up
the ones it doesn't have. YouTube refuses GitHub's computers, so there it leaves those to saveLengths() in index.html (the owner's browser, on
publishing); run by hand on a PC it does them too, 50 at a time through a throwaway playlist. A length that can't be found is tried again next time.
   python tools/lengths.py        needs: pip install yt-dlp"""
import json, os, pathlib, shutil, subprocess, time, urllib.parse, urllib.request
import yt_dlp
HERE = pathlib.Path(__file__).resolve().parent.parent
OUT = HERE / "lengths.json"
d = json.loads((HERE / "media.json").read_text(encoding="utf-8"))
have = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
get = lambda u: json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20))
yt, other = set(), set()
for sid, on in d["chanSongs"].items():
    m = d["media"].get(sid) or {}
    if all(x.startswith("cfullrageeps/") for x in on): continue   # full episodes aren't on the live channels
    k = m.get("yt") or m.get("video")
    if k and k not in have: (yt if m.get("yt") else other).add(k)
    for u in (d.get("chanIntros", {}).get(sid) or {}).values():   # the clips that go before songs on a channel
        if isinstance(u, str) and u and u not in have: other.add(u)
yt = [] if os.environ.get("GITHUB_ACTIONS") else sorted(yt); print(len(yt), "YouTube and", len(other), "other lengths to find", flush=True)


def seconds(u):
    p = urllib.parse.urlparse(u); path = [urllib.parse.unquote(x) for x in p.path.split("/") if x]
    if p.netloc.endswith("archive.org") and ("download" in path[:1] or "items" in path[:2]):
        k = path.index("download" if path[0] == "download" else "items") + 1
        for f in get("https://archive.org/metadata/" + urllib.parse.quote(path[k]) + "/files")["result"]:
            if f["name"] == "/".join(path[k + 1:]) and f.get("length"):
                n = 0.0
                for x in str(f["length"]).split(":"): n = n * 60 + float(x)
                return n
    if "vimeo.com" in p.netloc: return get("https://vimeo.com/api/oembed.json?url=" + urllib.parse.quote(u, safe="")).get("duration")
    if shutil.which("ffprobe") and p.path.endswith((".mp4", ".webm", ".m4v")):
        return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", u], capture_output=True, text=True, timeout=30).stdout.strip() or 0)
    if p.path.endswith((".mp4", ".m4v")):   # no ffprobe (GitHub's computers): the length is written near the start of the file
        b = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Range": "bytes=0-1048575"}), timeout=30).read(1048576); i = b.find(b"mvhd") + 4
        if i > 3:
            n = lambda a, z: int.from_bytes(b[i + a:i + z], "big")
            return n(24, 32) / n(20, 24) if b[i] == 1 else n(16, 20) / n(12, 16)


with yt_dlp.YoutubeDL({"socket_timeout": 15, "quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "ignoreerrors": True}) as y:
    for k in range(0, len(yt), 50):
        r = y.extract_info("https://www.youtube.com/watch_videos?video_ids=" + ",".join(yt[k:k + 50]), download=False) or {}
        have.update({e["id"]: e["duration"] for e in r.get("entries") or [] if e and e.get("duration") and e["id"] in yt})
        time.sleep(1.5)
for u in sorted(other):
    try: n = seconds(u)
    except Exception as e: n = None; print(type(e).__name__, end=" ")
    if n: have[u] = round(n, 2)
print("still missing:", [k for k in [*yt, *sorted(other)] if k not in have])
OUT.write_text(json.dumps(have, indent=0, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
