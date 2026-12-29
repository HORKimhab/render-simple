import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter

from common import clock, fail, read_json, write_json, zoom_text
from track import confident_points

EASE = 0.5
PAD_PX = 4
PAD_FRAMES = 4


def smooth_step(u):
    v = np.clip(u, 0, 1)
    return v * v * v * (v * (6 * v - 15) + 10)


def check_zooms(job, zooms):
    last = 0
    for z in zooms:
        where = f"zoom {clock(z['start'])}-{clock(z['end'])}"
        if not 1 < z["zoom"] <= 2:
            fail(f"{where}: zoom must be above 1 and at most 2")
        if z["end"] - z["start"] < 2 * EASE:
            fail(f"{where}: must last at least {2 * EASE}s")
        if z["start"] < last:
            fail(f"{where}: overlaps the previous zoom")
        last = z["end"]


def cursor_path(job):
    points = confident_points(job)
    middle = np.full(job.frames, job.width / 2), np.full(job.frames, job.height / 2)
    if len(points) < 5:
        return middle
    frames = [p[0] for p in points]
    path = []
    for axis in (1, 2):
        values = median_filter(np.array([p[axis] for p in points], float), 5)
        path.append(gaussian_filter1d(np.interp(np.arange(job.frames), frames, values), job.fps / 2))
    return path


def camera(job, zooms):
    t = np.arange(job.frames) / job.fps
    cx, cy = cursor_path(job)
    zoom = np.ones(job.frames)
    tx, ty = np.full(job.frames, job.width / 2), np.full(job.frames, job.height / 2)
    for z in zooms:
        inside = (t >= z["start"]) & (t <= z["end"])
        amount = np.minimum(smooth_step((t - z["start"]) / EASE), smooth_step((z["end"] - t) / EASE))
        zoom[inside] = (1 + (z["zoom"] - 1) * amount)[inside]
        center = z.get("center")
        tx[inside] = center[0] if center else cx[inside]
        ty[inside] = center[1] if center else cy[inside]
    half_w, half_h = job.width / 2 / zoom, job.height / 2 / zoom
    x = np.clip(tx, half_w, job.width - half_w) - half_w
    y = np.clip(ty, half_h, job.height - half_h) - half_h
    return [[round(float(v), 4) for v in row] for row in zip(zoom, x, y)]


def expand_box(job, box):
    keys = box.get("keys") or [{"t": box["start"], **{k: box[k] for k in "xywh"}}]
    if box["end"] <= box["start"]:
        fail(f"box {box['id']}: end must be after start")
    if any(b["t"] <= a["t"] for a, b in zip(keys, keys[1:])):
        fail(f"box {box['id']}: keys must be in time order")
    if any(k["w"] <= 0 or k["h"] <= 0 for k in keys):
        fail(f"box {box['id']}: width and height must be positive")
    return {
        "id": box["id"],
        "from": max(0, round(box["start"] * job.fps) - PAD_FRAMES),
        "to": min(job.frames, round(box["end"] * job.fps) + PAD_FRAMES),
        "keys": [
            {
                "f": round(k["t"] * job.fps), "x": k["x"] - PAD_PX, "y": k["y"] - PAD_PX,
                "w": k["w"] + 2 * PAD_PX, "h": k["h"] + 2 * PAD_PX,
            }
            for k in keys
        ],
    }


def rect_at(box, frame):
    frames = [k["f"] for k in box["keys"]]
    x, y, w, h = (np.interp(frame, frames, [k[p] for k in box["keys"]]) for p in "xywh")
    return x, y, x + w, y + h


def covered(boxes, frame, x0, y0, x1, y1):
    mask = np.zeros((max(1, y1 - y0), max(1, x1 - x0)), bool)
    for box in boxes:
        if box["from"] <= frame < box["to"]:
            a, b, c, d = rect_at(box, frame)
            mask[max(0, int(np.ceil(b - y0))):max(0, int(d - y0)),
                 max(0, int(np.ceil(a - x0))):max(0, int(c - x0))] = True
    return mask.mean() >= 0.97


def is_allowed(job, allowed, frame, kind, x0, y0, x1, y1):
    return any(
        a["kind"] == kind and a["start"] <= frame / job.fps <= a["end"]
        and a["x"] <= x0 and a["y"] <= y0
        and x1 <= a["x"] + a["w"] and y1 <= a["y"] + a["h"]
        for a in allowed
    )


def uncovered(job, boxes):
    hits = read_json(job.need("work/sensitive.json", "analyze"))["hits"]
    allowed = job.edit().get("allow", [])
    return [
        h for h in hits
        if not is_allowed(job, allowed, *h) and not covered(boxes, h[0], *h[2:])
    ]


def rendered_leaks(job, start, hits):
    cam = read_json(job.work / "plan.json")["cam"]
    allowed = job.edit().get("allow", [])
    scale_x, scale_y = job.output_width / job.width, job.output_height / job.height
    leaks = []
    for frame, kind, x0, y0, x1, y1 in hits:
        zoom, left, top = cam[frame + start]
        source = [
            x0 / scale_x / zoom + left, y0 / scale_y / zoom + top,
            x1 / scale_x / zoom + left, y1 / scale_y / zoom + top,
        ]
        if not is_allowed(job, allowed, frame + start, kind, *source):
            leaks.append((frame, kind))
    return leaks


def build(job):
    edit = job.edit()
    zooms = sorted(edit["zooms"], key=lambda z: z["start"])
    check_zooms(job, zooms)
    boxes = [expand_box(job, b) for b in edit["boxes"]]
    plan = {
        "source": "source.mp4", "zoomSource": None,
        "audio": "clean.wav" if job.meta["audioTrack"] is not None else None,
        "startFrame": 0, "frames": job.frames, "fps": job.fps,
        "width": job.width, "height": job.height,
        "outputWidth": job.output_width, "outputHeight": job.output_height,
        "boxColor": edit.get("boxColor", "#2b3040"),
        "cam": camera(job, zooms), "boxes": boxes,
    }
    write_json(job.work / "plan.json", plan, indent=None)
    for z in zooms:
        if z["zoom"] > job.sharp_zoom:
            print(f"  SOFT zoom {clock(z['start'])}-{clock(z['end'])}: {z['zoom']}x, largest sharp zoom is {zoom_text(job.sharp_zoom)}")
    leaks = uncovered(job, boxes)
    print(f"plan: {len(zooms)} zooms, {len(boxes)} boxes, {len(leaks)} detected items still visible")
    for frame, kind, x0, y0, x1, y1 in leaks[:20]:
        print(f"  VISIBLE {kind} at {clock(frame / job.fps)} (frame {frame}) {x0},{y0} {x1 - x0}x{y1 - y0}")
    return plan, leaks
