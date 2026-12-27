import getpass
import re
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from common import ROOT, clock, read_json, write_json

PATTERNS = {
    "email": r"[\w.+-]{2,}@[\w-]{2,}",
    "phone": r"(?<![\w.])\+?\d{1,3}[ -]\(?\d{2,4}\)?[ -]\d{3}[ -]?\d{3,4}(?!\w)",
    "ip-address": r"(?<![\d.])(?!127\.0\.0\.1)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])",
    "api-key": r"\b(?:sk|pk|rk)[-_][\w-]{16,}|\bAKIA[A-Z0-9]{12,}|\bgh[pousr]_\w{20,}|\bAIza[\w-]{20,}|\bxox[abprs]-[\w-]{10,}|\beyJ[\w-]{10,}",
    "secret": r"(?i)(?:password|passwd|secret|token|api[_ -]?key)\s*[=:]\s*\S+",
    "env-value": r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|URL)\s*=\s*\S+",
    "private-url": r"(?i)/(?:chat|share|c|d)/[0-9a-f-]{8,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}|localhost:\d+",
    "home-path": r"/(?:Users|home)/\w+",
    "card-number": r"(?<!\d)(?:\d{4}[ -]){3}\d{4}(?!\d)",
    "mail-tab": r"(?i)\binbox\s*\(\d+",
}

READER = None
RULES = None
CACHE = None


def private_terms():
    terms = {getpass.getuser()}
    path = ROOT / "private-terms.txt"
    if path.exists():
        terms |= {line.strip() for line in path.read_text().splitlines()}
    return sorted(t for t in terms if len(t) >= 3)


def build_rules():
    rules = {name: re.compile(p) for name, p in PATTERNS.items()}
    terms = "|".join(re.escape(t) for t in private_terms())
    if terms:
        rules["private-term"] = re.compile(terms, re.I)
    return rules


def classify(text, rules):
    return next((name for name, rule in rules.items() if rule.search(text)), None)


def start_worker():
    global READER, RULES, CACHE
    from rapidocr_onnxruntime import RapidOCR

    cv2.setNumThreads(1)
    READER = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
    RULES = build_rules()
    CACHE = LineCache()


class LineCache:
    def __init__(self, limit=4000):
        self.vectors = np.zeros((limit, 160 * 16), "float32")
        self.kinds = [None] * limit
        self.widths = np.zeros(limit)
        self.count = 0
        self.limit = limit

    def fingerprint(self, crop):
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, 16), interpolation=cv2.INTER_AREA).astype("float32").ravel()
        small -= small.mean()
        return small / (np.linalg.norm(small) + 1e-6)

    def find(self, vector, width):
        used = min(self.count, self.limit)
        if not used:
            return None
        scores = self.vectors[:used] @ vector
        scores[np.abs(self.widths[:used] - width) > 4] = 0
        best = int(scores.argmax())
        return best if scores[best] > 0.97 else None

    def add(self, vector, width, kind):
        slot = self.count % self.limit
        self.vectors[slot], self.widths[slot], self.kinds[slot] = vector, width, kind
        self.count += 1


def read_lines(image):
    height, width = image.shape[:2]
    found, unknown = [], []
    for corners in READER(image, use_cls=False, use_rec=False)[0] or []:
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        x0, y0 = max(0, int(min(xs))), max(0, int(min(ys)))
        x1, y1 = min(width, int(max(xs)) + 1), min(height, int(max(ys)) + 1)
        if x1 - x0 < 8 or y1 - y0 < 6:
            continue
        crop = image[y0:y1, x0:x1]
        vector = CACHE.fingerprint(crop)
        slot = CACHE.find(vector, x1 - x0)
        if slot is None:
            unknown.append((crop, vector, [x0, y0, x1, y1]))
        elif CACHE.kinds[slot]:
            found.append([CACHE.kinds[slot], x0, y0, x1, y1])
    if unknown:
        texts, _ = READER.text_rec([u[0] for u in unknown])
        for (_, vector, box), (text, _) in zip(unknown, texts):
            kind = classify(text, RULES)
            CACHE.add(vector, box[2] - box[0], kind)
            if kind:
                found.append([kind, *box])
    return found


def scan_chunk(args):
    path, frames = args
    capture = cv2.VideoCapture(path)
    hits, position = [], -1
    for frame in frames:
        if position < 0 or not 0 <= frame - position <= 90:
            capture.set(cv2.CAP_PROP_POS_FRAMES, frame)
        else:
            for _ in range(frame - position):
                capture.grab()
        ok, image = capture.read()
        position = frame + 1
        if ok:
            hits += [[frame, *h] for h in read_lines(image)]
    return len(frames), hits


def scan(path, frames, label):
    frames = sorted(set(frames))
    parts = [(str(path), frames[i:i + 30]) for i in range(0, len(frames), 30)]
    done, hits = 0, []
    with ProcessPoolExecutor(4, initializer=start_worker) as pool:
        for count, found in pool.map(scan_chunk, parts):
            done += count
            hits += found
            print(f"{label}: {done}/{len(frames)} frames read", flush=True)
    return hits


def scan_source(job):
    keys = read_json(job.need("work/track.json", "analyze"))["keyFrames"]
    regular = range(0, job.frames, max(1, round(2 * job.fps)))
    frames = sorted({*keys, *regular})
    hits = scan(job.video, frames, "text scan")
    write_json(job.work / "sensitive.json", {"frames": frames, "hits": hits}, indent=None)
    return suggest_boxes(job, hits)


def suggest_boxes(job, hits):
    near = 0.012 * job.width
    groups = []
    for frame, kind, x0, y0, x1, y1 in sorted(hits):
        for g in groups:
            close = abs(g["x0"] - x0) < near and abs(g["y0"] - y0) < near
            if g["kind"] == kind and close and frame - g["last"] <= 2.5 * job.fps:
                g.update(
                    last=frame, x0=min(g["x0"], x0), y0=min(g["y0"], y0),
                    x1=max(g["x1"], x1), y1=max(g["y1"], y1),
                )
                break
        else:
            groups.append(
                {"kind": kind, "first": frame, "last": frame, "x0": x0, "y0": y0, "x1": x1, "y1": y1}
            )
    boxes = [
        {
            "id": g["kind"],
            "start": round(max(0, g["first"] / job.fps - 1), 2),
            "end": round(min(job.duration, g["last"] / job.fps + 1), 2),
            "x": g["x0"], "y": g["y0"], "w": g["x1"] - g["x0"], "h": g["y1"] - g["y0"],
        }
        for g in groups
    ]
    for b in boxes:
        print(f"  {b['id']} {clock(b['start'])}-{clock(b['end'])} at {b['x']},{b['y']} {b['w']}x{b['h']}")
    return boxes
