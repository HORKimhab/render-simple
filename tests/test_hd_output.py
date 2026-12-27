import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))

from common import Job, output_size
from plan import rendered_leaks

BOX_BGR = (64, 48, 43)
EMAIL = {"x": 180, "y": 360, "w": 560, "h": 80}


class Recording:
    def __init__(self, test, width, height, edit):
        self.name = f"test-{uuid.uuid4().hex[:8]}"
        self.dir = ROOT / "jobs" / self.name
        folder = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, folder)
        test.addCleanup(shutil.rmtree, self.dir, True)
        image = np.full((height, width, 3), 255, "uint8")
        cv2.putText(image, "someone@example.com", (200, 410), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.imwrite(str(folder / "frame.png"), image)
        self.source = folder / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-loop", "1", "-framerate", "30", "-i", folder / "frame.png",
             "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", self.source], check=True)
        self.command("init", self.source, "--job", self.name)
        self.write_edit(edit)
        self.command("analyze", self.name)

    def command(self, *args):
        result = subprocess.run([ROOT / "render", *args], capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)
        return result.stdout

    def write_edit(self, edit):
        empty = {"zooms": [], "boxes": [], "allow": [], "keepSpeech": [], "muteSpeech": []}
        (self.dir / "edit.json").write_text(json.dumps(empty | edit))

    def render(self):
        self.command("full", self.name, "--skip-preview")

    def check(self):
        return self.command("check", self.name, "--target", "full")

    def frame(self, seconds):
        capture = cv2.VideoCapture(str(self.dir / "out" / "full.mp4"))
        capture.set(cv2.CAP_PROP_POS_FRAMES, round(seconds * 30))
        ok, image = capture.read()
        capture.release()
        assert ok
        return image


class HdOutput(unittest.TestCase):
    def assert_box_edges(self, image, x0, y0, x1, y1):
        boxed = np.abs(image.astype(int) - BOX_BGR).max(axis=2) < 25
        ys, xs = np.nonzero(boxed)
        found = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        np.testing.assert_allclose(found, (x0, y0, x1, y1), atol=3)

    def test_720p_is_delivered_at_1080p_with_boxes_and_zooms_in_place(self):
        recording = Recording(self, 1280, 720, {
            "zooms": [{"start": 1, "end": 3, "zoom": 1.25, "center": [512, 360]}],
            "boxes": [{"id": "email", "start": 0, "end": 3, **EMAIL}],
        })
        recording.render()
        self.assertEqual(recording.frame(0.5).shape[:2], (1080, 1920))
        self.assert_box_edges(recording.frame(0.5), 264, 534, 1116, 666)
        self.assert_box_edges(recording.frame(2), 330, 532.5, 1395, 697.5)
        self.assertIn("PASSED", recording.check())


class OutputSize(unittest.TestCase):
    def test_smaller_sources_scale_up_and_hd_sources_keep_their_size(self):
        for source, expected in {
            (1280, 720): (1920, 1080),
            (1440, 900): (1728, 1080),
            (1366, 768): (1920, 1080),
            (720, 1280): (1080, 1920),
            (1920, 1080): (1920, 1080),
            (2560, 1440): (2560, 1440),
            (3024, 1964): (3024, 1964),
            (2561, 1441): (2560, 1440),
        }.items():
            with self.subTest(source=source):
                self.assertEqual(output_size(*source), expected)


class LeakCheck(unittest.TestCase):
    def test_visible_text_in_a_scaled_video_is_a_leak_unless_allowed_there(self):
        allow = {"kind": "email", "start": 0, "end": 3, **EMAIL}
        recording = Recording(self, 1280, 720, {"allow": [allow]})
        recording.render()
        self.assertIn("PASSED", recording.check())
        recording.write_edit({"allow": [allow | {"y": 100}]})
        self.assertIn("possible leaks", recording.check())


class LeakPositions(unittest.TestCase):
    def leaks(self, width, height, hit):
        folder = ROOT / "jobs" / f"test-{uuid.uuid4().hex[:8]}"
        self.addCleanup(shutil.rmtree, folder)
        (folder / "work").mkdir(parents=True)
        allow = {"kind": "email", "start": 0, "end": 1, "x": 300, "y": 200, "w": 100, "h": 40}
        (folder / "job.json").write_text(json.dumps({"fps": "30", "frames": 30, "width": width, "height": height}))
        (folder / "edit.json").write_text(json.dumps({"allow": [allow]}))
        (folder / "work" / "plan.json").write_text(json.dumps({"cam": [[2, 100, 50]] * 30}))
        return rendered_leaks(Job(folder.name), 0, [[5, "email", *hit]])

    def test_zoomed_text_in_a_scaled_video_maps_to_source_pixels(self):
        self.assertEqual(self.leaks(1280, 720, (615, 465, 885, 555)), [])
        self.assertEqual(self.leaks(1280, 720, (410, 310, 590, 370)), [(5, "email")])

    def test_zoomed_text_in_an_unscaled_video_maps_to_source_pixels(self):
        self.assertEqual(self.leaks(1920, 1080, (410, 310, 590, 370)), [])
        self.assertEqual(self.leaks(1920, 1080, (615, 465, 885, 555)), [(5, "email")])


if __name__ == "__main__":
    unittest.main()
