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

from common import Job, output_size, sharp_zoom
from plan import rendered_leaks
from track import suggest_zooms
from upscale import make_zoom_source

BOX_BGR = (64, 48, 43)
EMAIL = {"x": 180, "y": 360, "w": 560, "h": 80}


class Recording:
    def __init__(self, test, width, height, edit, *options, image=None):
        self.name = f"test-{uuid.uuid4().hex[:8]}"
        self.dir = ROOT / "jobs" / self.name
        folder = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, folder)
        test.addCleanup(shutil.rmtree, self.dir, True)
        if image is None:
            image = np.full((height, width, 3), 255, "uint8")
            cv2.putText(image, "someone@example.com", (200, 410), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.imwrite(str(folder / "frame.png"), image)
        self.source = folder / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-loop", "1", "-framerate", "30", "-i", folder / "frame.png",
             "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", self.source], check=True)
        self.init_report = self.command("init", self.source, "--job", self.name, *options)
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


class RenderTest(unittest.TestCase):
    def assert_box_edges(self, image, x0, y0, x1, y1):
        boxed = np.abs(image.astype(int) - BOX_BGR).max(axis=2) < 25
        xs, ys = np.flatnonzero(boxed.sum(axis=0) > 40), np.flatnonzero(boxed.sum(axis=1) > 40)
        found = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        np.testing.assert_allclose(found, (x0, y0, x1, y1), atol=3)


class HdOutput(RenderTest):
    def test_720p_is_delivered_at_1080p_with_boxes_and_zooms_in_place(self):
        recording = Recording(self, 1280, 720, {
            "zooms": [{"start": 1, "end": 3, "zoom": 1.25, "center": [512, 360]}],
            "boxes": [{"id": "email", "start": 0, "end": 3, **EMAIL}],
        })
        recording.render()
        self.assertTrue((recording.dir / "public" / "upscaled.mp4").exists())
        self.assertEqual(recording.frame(0.5).shape[:2], (1080, 1920))
        self.assert_box_edges(recording.frame(0.5), 264, 534, 1116, 666)
        self.assert_box_edges(recording.frame(2), 330, 532.5, 1395, 697.5)
        self.assertIn("PASSED", recording.check())


class OutputSize(unittest.TestCase):
    def test_every_source_is_delivered_at_1080p_by_default(self):
        for source, expected in {
            (1280, 720): (1920, 1080),
            (1440, 900): (1728, 1080),
            (1366, 768): (1920, 1080),
            (720, 1280): (1080, 1920),
            (1920, 1080): (1920, 1080),
            (2560, 1440): (1920, 1080),
            (3024, 1964): (1662, 1080),
            (3840, 2160): (1920, 1080),
            (2160, 3840): (1080, 1920),
        }.items():
            with self.subTest(source=source):
                self.assertEqual(output_size(*source, "1080p"), expected)

    def test_source_output_keeps_the_size_of_hd_sources(self):
        for source, expected in {
            (1280, 720): (1920, 1080),
            (1920, 1080): (1920, 1080),
            (3024, 1964): (3024, 1964),
            (2561, 1441): (2560, 1440),
            (3840, 2160): (3840, 2160),
        }.items():
            with self.subTest(source=source):
                self.assertEqual(output_size(*source, "source"), expected)


class SharpZoom(unittest.TestCase):
    def test_limit_is_the_source_size_over_the_output_size(self):
        for source, output, expected in [
            ((1280, 720), "1080p", 0.667),
            ((1920, 1080), "1080p", 1),
            ((2560, 1440), "1080p", 1.333),
            ((2880, 1620), "1080p", 1.5),
            ((3840, 2160), "1080p", 2),
            ((2160, 3840), "1080p", 2),
            ((3840, 2160), "source", 1),
        ]:
            with self.subTest(source=source, output=output):
                self.assertAlmostEqual(sharp_zoom(*source, output), expected, places=3)


class SharpZoomRender(RenderTest):
    def test_4k_source_at_1080p_keeps_single_pixel_detail_and_aligned_boxes(self):
        image = np.full((2160, 3840, 3), 255, "uint8")
        cv2.putText(image, "someone@example.com", (400, 820), cv2.FONT_HERSHEY_SIMPLEX, 2.8, (0, 0, 0), 6, cv2.LINE_AA)
        image[1000:1200, 1700:2000:2] = 0
        cursors = ROOT / "assets" / "cursors"
        arrow = cv2.resize(cv2.imread(str(cursors / "arrow.png")), None, fx=2, fy=2)
        hot_x, hot_y = json.loads((cursors / "cursors.json").read_text())["arrow"]["hotspot"]
        left, top = 1300 - 2 * hot_x, 1000 - 2 * hot_y
        image[top:top + arrow.shape[0], left:left + arrow.shape[1]] = arrow
        recording = Recording(self, 3840, 2160, {
            "zooms": [{"start": 1, "end": 3, "zoom": 2}],
            "boxes": [{"id": "email", "start": 0, "end": 3, "x": 360, "y": 720, "w": 1120, "h": 160}],
        }, image=image)
        self.assertNotIn("SOFT zoom", recording.command("plan", recording.name))
        recording.render()
        self.assertEqual(recording.frame(0.5).shape[:2], (1080, 1920))
        self.assert_box_edges(recording.frame(0.5), 178, 358, 742, 442)
        zoomed = recording.frame(2)
        self.assert_box_edges(zoomed[:500], 16, 256, 1144, 424)
        self.assertGreater(zoomed[560:720, 1380:1640].std(), 60)
        self.assertIn("PASSED", recording.check())


class SoftZoomRender(RenderTest):
    def test_1080p_source_gets_clearer_zooms_and_untouched_unzoomed_parts(self):
        image = np.full((1080, 1920, 3), 255, "uint8")
        cv2.putText(image, "someone@example.com", (200, 410), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3, cv2.LINE_AA)
        image[500:600, 850:1000:4] = 0
        recording = Recording(self, 1920, 1080, {
            "zooms": [{"start": 1, "end": 3, "zoom": 2, "center": [800, 500]}],
            "boxes": [{"id": "email", "start": 0, "end": 3, **EMAIL}],
        }, image=image)
        recording.render()
        self.assert_box_edges(recording.frame(0.5)[:460], 176, 356, 744, 444)
        difference = np.abs(recording.frame(0.5)[490:610, 840:1010].astype(int) - image[490:610, 840:1010])
        self.assertLess(difference.mean(), 2)
        zoomed = recording.frame(2)
        self.assert_box_edges(zoomed[:460], 0, 252, 848, 428)
        lines = zoomed[560:720, 1080:1340]
        self.assertGreater(lines.std(), 90)
        self.assertIn("PASSED", recording.check())


class SoftZoomWarnings(unittest.TestCase):
    ZOOMS = [{"start": 0, "end": 1.4, "zoom": 1.3}, {"start": 1.5, "end": 3, "zoom": 1.6}]
    BOXES = [{"id": "email", "start": 0, "end": 3, **EMAIL}]

    def reports(self, width, height, *options):
        recording = Recording(self, width, height, {"zooms": self.ZOOMS, "boxes": self.BOXES}, *options)
        return recording.init_report, recording.command("plan", recording.name)

    def test_1080p_source_is_told_that_every_zoom_is_soft(self):
        init, plan = self.reports(1920, 1080)
        self.assertIn("largest sharp zoom: 1x", init)
        self.assertIn("WARNING", init)
        self.assertEqual(plan.count("SOFT zoom"), 2)
        self.assertIn("largest sharp zoom is 1x", plan)

    def test_source_barely_above_1080p_is_warned_too(self):
        init, _ = self.reports(1922, 1082)
        self.assertIn("WARNING", init)

    def test_larger_source_is_warned_only_above_its_limit(self):
        init, plan = self.reports(2560, 1440)
        self.assertIn("output: 1920x1080", init)
        self.assertIn("largest sharp zoom: 1.33x", init)
        self.assertNotIn("WARNING", init)
        self.assertEqual(plan.count("SOFT zoom"), 1)
        self.assertIn("SOFT zoom 0:01.50-0:03.00", plan)

    def test_source_output_leaves_no_pixels_for_zooms(self):
        init, plan = self.reports(2560, 1440, "--output", "source")
        self.assertIn("output: 2560x1440", init)
        self.assertIn("WARNING", init)
        self.assertEqual(plan.count("SOFT zoom"), 2)


class SuggestedZooms(unittest.TestCase):
    def test_suggestions_stay_sharp_or_only_slightly_soft(self):
        for (width, height), expected in {
            (1280, 720): 1.35,
            (1920, 1080): 1.35,
            (2560, 1440): 1.33,
            (2880, 1620): 1.5,
            (3840, 2160): 1.6,
        }.items():
            with self.subTest(source=(width, height)):
                folder = ROOT / "jobs" / f"test-{uuid.uuid4().hex[:8]}"
                self.addCleanup(shutil.rmtree, folder)
                (folder / "work").mkdir(parents=True)
                (folder / "job.json").write_text(json.dumps(
                    {"fps": "30", "frames": 300, "width": width, "height": height, "output": "1080p"}))
                points = [[f, 0.9, "arrow", width * f // 400, height // 2] for f in range(0, 300, 3)]
                (folder / "work" / "track.json").write_text(json.dumps({"points": points, "keyFrames": []}))
                self.assertEqual([z["zoom"] for z in suggest_zooms(Job(folder.name))], [expected])


class UpscaledCopy(unittest.TestCase):
    def job(self, size, *trim):
        folder = ROOT / "jobs" / f"test-{uuid.uuid4().hex[:8]}"
        self.addCleanup(shutil.rmtree, folder)
        (folder / "public").mkdir(parents=True)
        source = folder / "public" / "source.mp4"
        whole = folder / "whole.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size[0]}x{size[1]}:rate=30:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-g", "60", "-pix_fmt", "yuv420p", whole], check=True)
        subprocess.run(["ffmpeg", "-v", "error", *trim, "-i", whole, "-c", "copy", source], check=True)
        (folder / "job.json").write_text(json.dumps(
            {"fps": "30", "frames": 60, "width": size[0], "height": size[1], "output": "1080p"}))
        return Job(folder.name)

    def test_long_shapes_are_upscaled_as_far_as_the_size_limit_allows(self):
        job = self.job((1080, 2340))
        self.assertEqual(make_zoom_source(job, [[1.35, 0, 0]]), "upscaled.mp4")
        copy = cv2.VideoCapture(str(job.public / "upscaled.mp4"))
        size = copy.get(cv2.CAP_PROP_FRAME_WIDTH), copy.get(cv2.CAP_PROP_FRAME_HEIGHT)
        copy.release()
        self.assertEqual(size, (1890, 4096))

    def test_a_copy_with_different_frames_is_dropped_and_the_source_is_used(self):
        job = self.job((1920, 1080), "-ss", "0.5")
        self.assertIsNone(make_zoom_source(job, [[1.35, 0, 0]]))
        self.assertEqual([p.name for p in job.public.iterdir()], ["source.mp4"])


class LeakCheck(unittest.TestCase):
    def test_visible_text_in_a_scaled_video_is_a_leak_unless_allowed_there(self):
        allow = {"kind": "email", "start": 0, "end": 3, **EMAIL}
        recording = Recording(self, 1280, 720, {"allow": [allow]})
        recording.render()
        self.assertFalse((recording.dir / "public" / "upscaled.mp4").exists())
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
