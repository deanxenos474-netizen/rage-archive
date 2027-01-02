"""Makes rage's "In Memory Of" card (black, white Eurostile, 10 s with a 1 s fade in and out) for a tribute special.
Laid out from the Molly Meldrum card rage aired (clips/Rage Morning Block Clip 1.mp4, 1280x720).
Usage: python -X utf8 memorial_card.py "IAN 'MOLLY' MELDRUM" 1943 2026 out.mp4   (or out.png for a still)
       python -X utf8 memorial_card.py --all    makes every missing card listed in data/tributes.json"""
import json, os, re, subprocess, sys, tempfile
from PIL import Image, ImageChops, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "eurostile-demi.otf")
W, H, SS = 1280, 720, 3          # drawn 3x bigger, then shrunk, for smooth edges
SLANT = 0.21                     # the italic lines lean like Eurostile Oblique

GREY = 229                       # rage's letters are a touch off white
SPACE = -66                      # Eurostile at its natural width, with a narrower word space
# letter spacing in 1/1000 of the size: the font's own pairs, corrected from the 21 cards rage aired on
# In Memoriam 2026 (Fri 1 Jan 2027, the owner's recording). K + any letter not listed: +28
KERN = {x[:2]: int(x[2:]) for x in (
    "AD+8 AR+8 AT-62 AV-40 AW-18 AY-64 BE+7 CH-11 CL-6 CU-6 DY-10 EA+16 EI-9 EL-7 EN-8 ES-7 EV+20 EY+22 "
    "FA-25 GI-6 GL-7 HA+10 HE+10 HR+6 IA+10 IE+8 JO+7 KE+34 KI+23 LE+9 LS+17 LT-90 LV-55 LW-40 LY-100 "
    "NE+7 NY+16 OR+6 PA-45 PH-11 RA+12 RD-9 RI-14 RR-8 RT+7 RU-15 RV+8 RW+12 RY-8 ST+12 TA-60 TE+17 TI+7 "
    "TO+11 VA-36 VI+18 WA-18 WE+16 WI+11 YA-60 ").split()}

def line(text, size, italic, maxw):
    """one line of white text on black, letter by letter with rage's spacing"""
    size *= SS
    f = ImageFont.truetype(FONT, size)
    x, at = 0.0, []
    for i, c in enumerate(text):
        at.append((x, c))
        nx = text[i + 1] if i + 1 < len(text) else ""
        k = SPACE if c == " " else KERN.get(c + nx, 28 if c == "K" and nx.isalpha() else 0)
        x += f.getlength(c) + k * size / 1000
    pad = int(size)
    im = Image.new("L", (int(x) + 2 * pad, 3 * pad), 0)
    for gx, c in at:      # lighter of the two, so touching letters don't cut into each other
        g = Image.new("L", im.size, 0)
        ImageDraw.Draw(g).text((pad + round(gx), pad * 2), c, font=f, fill=255, anchor="ls")
        im = ImageChops.lighter(im, g)
    if italic:
        im = im.transform(im.size, Image.AFFINE, (1, SLANT, -SLANT * im.size[1] / 2, 0, 1, 0), Image.BICUBIC)
    im = im.crop(im.getbbox())
    w = im.size[0] / SS
    return im.resize((round(min(w, maxw)), round(im.size[1] / SS)), Image.LANCZOS)

def card(name, born, died):
    im = Image.new("L", (W, H), 0)
    # (text, size, italic, top of the line, nudge right) measured off the Molly card
    for text, size, it, top, dx in (("In Memory Of", 48, True, 157, 3),
                                   (name.upper(), 82.9, False, 324, 1),
                                   (f"{born} - {died}", 82.9, True, 517, 8)):
        text = re.sub(r"(^|\s)'", r"\1‘", text).replace("'", "’")   # curly quotes: ‘MOLLY’, O’RIORDAN
        ln = line(text, size, it, 1180).point(lambda v: v * GREY // 255)
        im.paste(ln, ((W - ln.size[0]) // 2 + dx, top))
    return im.convert("RGB")

def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return "ffmpeg"

def main(name, born, died, out):
    im = card(name, born, died)
    if out.lower().endswith(".png"):
        im.save(out); return
    with tempfile.TemporaryDirectory() as d:
        png = os.path.join(d, "card.png"); im.save(png)
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-loop", "1", "-framerate", "25", "-i", png,
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-t", "10", "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=9:d=1,format=yuv420p",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-tune", "stillimage",
                        "-c:a", "aac", "-b:a", "32k", "-shortest", "-movflags", "+faststart", out], check=True)

def make_all():
    root = os.path.join(HERE, "..")
    for p in json.load(open(os.path.join(root, "data", "tributes.json"), encoding="utf8"))["people"]:
        if not p.get("card") or not p.get("born"): continue
        out = os.path.join(root, p["card"])
        if os.path.exists(out): continue
        os.makedirs(os.path.dirname(out), exist_ok=True)
        main(p["name"], p["born"], p["died"], out)
        print("made", p["card"])

if __name__ == "__main__":
    make_all() if sys.argv[1:] == ["--all"] else main(*sys.argv[1:5])
