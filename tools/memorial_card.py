"""Makes rage's "In Memory Of" card (black, white Eurostile, 10 s with a 1 s fade in and out) for a tribute special.
Laid out from the Molly Meldrum card rage aired (clips/Rage Morning Block Clip 1.mp4, 1280x720).
Usage: python -X utf8 memorial_card.py "IAN 'MOLLY' MELDRUM" 1943 2026 out.mp4   (or out.png for a still)
       python -X utf8 memorial_card.py --all    makes every missing card listed in data/tributes.json"""
import json, os, re, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "eurostile-demi.otf")
W, H, SS = 1280, 720, 3          # drawn 3x bigger, then shrunk, for smooth edges
SLANT = 0.21                     # the italic lines lean like Eurostile Oblique

def line(text, cap, sx, italic, maxw):
    """one line of white text on black: cap = capital height in px, sx = horizontal squeeze"""
    f = ImageFont.truetype(FONT, int(cap / 0.75 * SS))
    l, t, r, b = f.getbbox(text)
    pad = int(cap * SS)
    im = Image.new("L", (r - l + 2 * pad, b - t + 2 * pad), 0)
    ImageDraw.Draw(im).text((pad - l, pad - t), text, font=f, fill=255)
    if italic:
        im = im.transform(im.size, Image.AFFINE, (1, SLANT, -SLANT * im.size[1] / 2, 0, 1, 0), Image.BICUBIC)
    im = im.crop(im.getbbox())
    w = im.size[0] * sx
    if w > maxw * SS: sx *= maxw * SS / w           # long names are squeezed to fit the screen
    return im.resize((max(1, round(im.size[0] * sx / SS)), max(1, round(im.size[1] / SS))), Image.LANCZOS)

def card(name, born, died):
    im = Image.new("L", (W, H), 0)
    # (text, capital height, squeeze, italic, top of the line) measured off the Molly card
    for text, cap, sx, it, top in (("In Memory Of", 36, 0.95, True, 157),
                                   (name.upper(), 64, 0.95, False, 323),
                                   (f"{born} - {died}", 64, 0.92, True, 517)):
        text = re.sub(r"(^|\s)'", r"\1‘", text).replace("'", "’")   # curly quotes: ‘MOLLY’, O’RIORDAN
        ln = line(text, cap, sx, it, 1180)
        im.paste(ln, ((W - ln.size[0]) // 2, top))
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
