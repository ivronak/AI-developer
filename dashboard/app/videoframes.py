"""Claude cannot play a video, so a video attached in the chat is also given to Claude as a few still frames (evenly spaced,
start to end). Uses the ffmpeg that comes with the imageio-ffmpeg package; without it the video is still stored and played
in the chat — Claude is then only told it exists."""
import re
import subprocess
from pathlib import Path

FRAMES = 8
WIDTH = 960


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _duration(ff, video):
    r = subprocess.run([ff, "-hide_banner", "-i", str(video)], capture_output=True, text=True, timeout=60)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def extract(video, out_dir, prefix):
    """Paths of up to FRAMES jpg frames of `video` inside out_dir. [] when ffmpeg is missing or the video can't be read."""
    ff = _ffmpeg()
    if ff is None:
        return []
    out_dir = Path(out_dir)
    done = sorted(out_dir.glob(f"{prefix}-f*.jpg"))
    if done:
        return done
    try:
        dur = _duration(ff, video)
        step = max(0.5, dur / (FRAMES + 1)) if dur else 1.0
        n = FRAMES if dur else 3
        for i in range(n):
            t = step * (i + 1) if dur else i
            subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                            "-vf", f"scale='min({WIDTH},iw)':-2", "-q:v", "4", str(out_dir / f"{prefix}-f{i + 1:02d}.jpg")],
                           capture_output=True, timeout=120)
    except (subprocess.SubprocessError, OSError):
        pass
    return sorted(p for p in out_dir.glob(f"{prefix}-f*.jpg") if p.stat().st_size > 0)
