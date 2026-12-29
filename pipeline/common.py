import hashlib
import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS = ROOT / "jobs"
VENDOR = ROOT / "vendor"
HD_SHORT_SIDE = 1080


def fail(message):
    sys.exit(f"error: {message}")


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def ffmpeg(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, data, indent=2):
    Path(path).write_text(json.dumps(data, indent=indent, ensure_ascii=False) + "\n")


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-") or "video"


def probe(path):
    out = run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        capture_output=True, text=True,
    ).stdout
    return json.loads(out)


def clock(seconds):
    return f"{int(seconds // 60)}:{seconds % 60:05.2f}"


def output_size(width, height, output):
    short = min(width, height)
    if output == "source" and short >= HD_SHORT_SIDE:
        return width // 2 * 2, height // 2 * 2
    return tuple(2 * round(side * HD_SHORT_SIDE / short / 2) for side in (width, height))


def sharp_zoom(width, height, output):
    output_width, output_height = output_size(width, height, output)
    return min(width / output_width, height / output_height)


def zoom_text(limit):
    return f"{math.floor(limit * 100) / 100:g}x" if limit >= 1 else "none"


def loudness(path):
    text = run(
        ["ffmpeg", "-hide_banner", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True,
    ).stderr.rsplit("Summary", 1)[-1]
    integrated = float(re.search(r"I:\s+(-?[\d.]+)", text)[1])
    peak = float(re.search(r"Peak:\s+(-?[\d.]+|-inf)", text)[1])
    return integrated, peak


class Job:
    def __init__(self, name):
        self.dir = JOBS / name
        if not (self.dir / "job.json").exists():
            known = sorted(p.parent.name for p in JOBS.glob("*/job.json"))
            fail(f"unknown job '{name}'. Known jobs: {', '.join(known) or 'none'}")
        self.name = name
        self.meta = read_json(self.dir / "job.json")
        self.work = self.dir / "work"
        self.public = self.dir / "public"
        self.out = self.dir / "out"
        self.video = self.public / "source.mp4"
        self.fps = float(Fraction(self.meta["fps"]))
        self.frames = self.meta["frames"]
        self.width = self.meta["width"]
        self.height = self.meta["height"]
        output = self.meta.get("output", "source")
        self.output_width, self.output_height = output_size(self.width, self.height, output)
        self.sharp_zoom = sharp_zoom(self.width, self.height, output)
        self.duration = self.frames / self.fps

    def save(self):
        write_json(self.dir / "job.json", self.meta)

    def edit(self):
        return read_json(self.dir / "edit.json")

    def need(self, relative, command):
        path = self.dir / relative
        if not path.exists():
            fail(f"{relative} is missing. Run: ./render {command} {self.name}")
        return path

    def original(self):
        path = Path(self.meta["original"])
        if not path.exists():
            fail(f"original video not found: {path}")
        return path

    def original_unchanged(self):
        return sha256(self.original()) == self.meta["sha256"]
