import math
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from common import ROOT, clock, read_json, write_json

MATCH_HEIGHT = 540
BLOCK = 16
CHANGED_BLOCKS = 20
MIN_KEY_GAP = 3
CONFIDENT = 0.74
SOFT_SUGGESTED_ZOOM = 1.35
MAX_SUGGESTED_ZOOM = 1.6


def load_cursors():
    folder = ROOT / "assets" / "cursors"
    cursors = {}
    for name, info in read_json(folder / "cursors.json").items():
        image = cv2.imread(str(folder / f"{name}.png"), cv2.IMREAD_GRAYSCALE)
        half = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        cursors[name] = (half, info["hotspot"])
    return cursors


def changed_blocks(a, b):
    diff = cv2.absdiff(a, b)
    h, w = (diff.shape[0] // BLOCK) * BLOCK, (diff.shape[1] // BLOCK) * BLOCK
    blocks = diff[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).max(axis=(1, 3))
    return int((blocks > 24).sum())


def track_chunk(args):
    path, start, end, step = args
    cv2.setNumThreads(2)
    cursors = load_cursors()
    capture = cv2.VideoCapture(path)
    capture.set(cv2.CAP_PROP_POS_FRAMES, start)
    points, keys, last = [], [], None
    for frame in range(start, end):
        ok, image = capture.read()
        if not ok:
            break
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        scale = MATCH_HEIGHT / gray.shape[0]
        small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if last is None or (
            frame - keys[-1] >= MIN_KEY_GAP and changed_blocks(small, last) >= CHANGED_BLOCKS
        ):
            keys.append(frame)
            last = small
        if frame % step:
            continue
        best = (0.0, "", 0, 0)
        for name, (template, hotspot) in cursors.items():
            _, score, _, at = cv2.minMaxLoc(
                cv2.matchTemplate(small, template, cv2.TM_CCOEFF_NORMED)
            )
            if score > best[0]:
                x = (at[0] + hotspot[0] / 2) / scale
                y = (at[1] + hotspot[1] / 2) / scale
                best = (float(score), name, round(x), round(y))
        points.append([frame, round(best[0], 2), *best[1:]])
    return points, keys


def track(job):
    step = max(1, round(job.fps / 10))
    chunk = -(-job.frames // 3)
    parts = [
        (str(job.video), s, min(job.frames, s + chunk), step)
        for s in range(0, job.frames, chunk)
    ]
    with ProcessPoolExecutor(3) as pool:
        results = list(pool.map(track_chunk, parts))
    points = [p for r in results for p in r[0]]
    keys = sorted({k for r in results for k in r[1]})
    write_json(job.work / "track.json", {"points": points, "keyFrames": keys}, indent=None)
    good = sum(p[1] >= CONFIDENT for p in points)
    print(f"cursor found in {good}/{len(points)} samples, {len(keys)} screen changes")


def confident_points(job):
    data = read_json(job.need("work/track.json", "analyze"))
    return [(p[0], p[3], p[4]) for p in data["points"] if p[1] >= CONFIDENT]


def suggest_zooms(job):
    zoom = math.floor(min(MAX_SUGGESTED_ZOOM, job.sharp_zoom if job.sharp_zoom >= 1.25 else SOFT_SUGGESTED_ZOOM) * 100) / 100
    points = confident_points(job)
    reach = 0.006 * job.width
    active = [
        points[i][0] / job.fps
        for i in range(1, len(points))
        if np.hypot(points[i][1] - points[i - 1][1], points[i][2] - points[i - 1][2]) > reach
    ]
    spans = []
    for t in active:
        if spans and t - spans[-1][1] <= 2.5:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    zooms = []
    for start, end in spans:
        start, end = max(0, start - 0.6), min(job.duration, end + 1.0)
        inside = [p for p in points if start <= p[0] / job.fps <= end]
        if end - start < 2.5 or len(inside) < 5:
            continue
        spread = np.ptp([p[1] for p in inside])
        note = "wide cursor travel, consider splitting" if spread > job.width / zoom else ""
        if zooms and start < zooms[-1]["end"] + 0.5:
            start = zooms[-1]["end"] + 0.5
        zooms.append({"start": round(start, 2), "end": round(end, 2), "zoom": zoom, "note": note})
    for z in zooms:
        print(f"  zoom {clock(z['start'])}-{clock(z['end'])} {z['zoom']}x {z['note']}")
    return zooms
