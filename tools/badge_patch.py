# usage: python tools/badge_patch.py SRC DST START END [x0,x1,y0,y1]
"""Remove the PG/CC badges by patching in real couch from clean frames just before and after them.
The patch is a crossfade of the two clean frames, corrected every frame so its edges match the
current frame's lighting (the purple light moves), with feathered edges."""
import subprocess, sys
import numpy as np
FF = r"C:\Program Files\DVDStyler\bin\ffmpeg.exe"
src, dst = sys.argv[1], sys.argv[2]
T0, T1 = float(sys.argv[3]), float(sys.argv[4])        # patch window, seconds (clean frames just outside it)
X0, X1, Y0, Y1 = (int(v) for v in sys.argv[5].split(",")) if len(sys.argv) > 5 else (1030, 1150, 573, 636)   # box x0,x1,y0,y1 (720p)
FPS, W, H = 25, 1280, 720
raw = subprocess.run([FF, "-v", "error", "-i", src, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3).copy()
f0, f1 = int(round(T0 * FPS)), int(round(T1 * FPS))
A = fr[f0 - 1].astype(float); B = fr[f1 + 1].astype(float)
h, w = Y1 - Y0, X1 - X0
yy, xx = np.mgrid[0:h, 0:w]
# distance weights to the four edges, for spreading the edge correction inward
dl, dr, dt, db = xx + 1, w - xx, yy + 1, h - yy
wl, wr, wt, wb = 1 / dl, 1 / dr, 1 / dt, 1 / db
ws = wl + wr + wt + wb
# feather: 1 inside, fading to 0 over the outer 5 px
feather = np.clip(np.minimum.reduce([dl, dr, dt, db]) / 5.0, 0, 1)[..., None]
def smooth(v, k=7):
    pad = np.pad(v, ((k // 2, k // 2), (0, 0)), mode="edge")
    return np.stack([np.convolve(pad[:, c], np.ones(k) / k, mode="valid") for c in range(3)], 1)
for i in range(f0, f1 + 1):
    a = (i - f0) / max(1, f1 - f0)
    plate = A * (1 - a) + B * a
    cur = fr[i].astype(float)
    P = plate[Y0:Y1, X0:X1]
    # edge differences, taken from a ring just outside the box (no badge there)
    L = smooth(cur[Y0:Y1, X0 - 3] - plate[Y0:Y1, X0 - 3]); R = smooth(cur[Y0:Y1, X1 + 2] - plate[Y0:Y1, X1 + 2])
    T = smooth(cur[Y0 - 3, X0:X1] - plate[Y0 - 3, X0:X1]); Bt = smooth(cur[Y1 + 2, X0:X1] - plate[Y1 + 2, X0:X1])
    D = (wl[..., None] * L[:, None, :] + wr[..., None] * R[:, None, :] + wt[..., None] * T[None, :, :] + wb[..., None] * Bt[None, :, :]) / ws[..., None]
    patch = P + D
    region = cur[Y0:Y1, X0:X1]
    fr[i, Y0:Y1, X0:X1] = np.clip(region * (1 - feather) + patch * feather, 0, 255).astype(np.uint8)
enc = subprocess.Popen([FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "25", "-i", "-",
                        "-i", src, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-maxrate", "5M",
                        "-bufsize", "10M", "-g", "50", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", dst], stdin=subprocess.PIPE)
enc.stdin.write(fr.tobytes()); enc.stdin.close(); enc.wait()
print("done", dst, f0 / FPS, f1 / FPS)
