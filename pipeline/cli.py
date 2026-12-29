import argparse
import shutil
from fractions import Fraction
from pathlib import Path

import audio
import plan as planner
import sensitive
import track
import upscale
from common import HD_SHORT_SIDE, JOBS, ROOT, Job, clock, fail, ffmpeg, loudness, output_size, probe, read_json, run, sha256, sharp_zoom, slug, write_json, zoom_text

EMPTY_EDIT = {"zooms": [], "boxes": [], "allow": [], "keepSpeech": [], "muteSpeech": []}


def init(a):
    source = Path(a.video).expanduser().resolve()
    if not source.is_file():
        fail(f"video not found: {source}")
    name = slug(a.job or source.stem)
    folder = JOBS / name
    if folder.exists():
        fail(f"job '{name}' already exists. Use --job <other-name>")
    info = probe(source)
    videos = [s for s in info["streams"] if s["codec_type"] == "video"]
    sounds = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if not videos:
        fail("the file has no video track")
    video = videos[0]
    rate, average = Fraction(video["r_frame_rate"]), Fraction(video["avg_frame_rate"])
    constant = abs(float(rate) - float(average)) < 0.01 and rate <= 120
    rotated = any("rotation" in d for d in video.get("side_data_list", []))
    if source.stat().st_size * 1.5 > shutil.disk_usage(JOBS).free:
        fail("not enough free disk space for a working copy")
    for part in ("work", "public", "out"):
        (folder / part).mkdir(parents=True)
    copy = folder / "public" / "source.mp4"
    if constant and not rotated and source.suffix.lower() in {".mp4", ".mov", ".m4v"}:
        run(["cp", "-c", source, copy])
        fps = rate
    else:
        fps = Fraction(60 if float(average) > 45 else 30)
        print(f"converting to constant {fps} fps")
        ffmpeg("-i", source, "-map", "0:v:0", "-map", "0:a?", "-fps_mode", "cfr", "-r", fps,
               "-c:v", "libx264", "-crf", "14", "-preset", "fast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", copy)
    used = next(s for s in probe(copy)["streams"] if s["codec_type"] == "video")
    frames = int(used.get("nb_frames") or float(used["duration"]) * float(fps))
    write_json(folder / "job.json", {
        "original": str(source), "sha256": sha256(source), "fps": str(fps), "frames": frames,
        "width": used["width"], "height": used["height"],
        "output": a.output, "audioTrack": 0 if sounds else None, "audioTracks": len(sounds), "approved": False,
    })
    write_json(folder / "edit.json", EMPTY_EDIT)
    print(f"job: {name}\nvideo: {used['width']}x{used['height']}, {float(fps):g} fps, {clock(frames / float(fps))}")
    print("output: {}x{}".format(*output_size(used["width"], used["height"], a.output)))
    limit = sharp_zoom(used["width"], used["height"], a.output)
    print(f"largest sharp zoom: {zoom_text(limit)}")
    if limit <= 1:
        fix = "use --output 1080p" if min(used["width"], used["height"]) > HD_SHORT_SIDE else "record and export at a higher resolution, 4K if possible"
        print(f"WARNING: every zoom will look soft. For sharp zooms, {fix}")
    for i, s in enumerate(sounds):
        volume, _ = loudness_of_track(source, i)
        title = s.get("tags", {}).get("title") or s.get("tags", {}).get("handler_name", "")
        print(f"audio track {i}: {s['codec_name']}, {s['channels']} ch, {volume:.1f} LUFS {title}")
    if len(sounds) > 1:
        print(f"several audio tracks: pick the microphone with ./render track {name} <index>")


def loudness_of_track(source, index):
    sample = JOBS / f".track-{index}.wav"
    ffmpeg("-i", source, "-map", f"0:a:{index}", "-c:a", "pcm_f32le", sample)
    try:
        return loudness(sample)
    finally:
        sample.unlink()


def choose_track(a):
    job = Job(a.job)
    if a.index != "none" and a.index not in map(str, range(job.meta["audioTracks"])):
        fail(f"track must be none, or a number from 0 to {job.meta['audioTracks'] - 1}")
    job.meta["audioTrack"] = None if a.index == "none" else int(a.index)
    job.save()
    if a.index == "none":
        print("the result will have no audio")
        return
    print(f"using audio track {a.index}. Run ./render audio {job.name} again")


def make_sheet(job, video, start, end, fps, target):
    count = max(1, round((end - start) * fps))
    columns = min(4, count)
    rows = min(8, -(-count // columns))
    if count > columns * rows:
        print(f"showing the first {columns * rows} of {count} frames")
    ffmpeg("-ss", f"{start:.4f}", "-i", video, "-t", f"{end - start:.4f}", "-vf",
           f"fps={fps},scale=640:-2,tile={columns}x{rows}:padding=4", "-frames:v", "1", target)
    print(target)


def sheet(a):
    job = Job(a.job)
    video = job.video if a.of == "source" else job.need(f"out/{a.of}.mp4", a.of)
    fps = job.fps if a.every_frame else a.fps
    target = job.work / f"sheet-{a.of}-{a.start:g}-{a.end:g}.jpg"
    make_sheet(job, video, a.start, a.end, fps, target)


def analyze(a):
    job = Job(a.job)
    track.track(job)
    print("suggested zooms:")
    zooms = track.suggest_zooms(job)
    print("suggested boxes:")
    boxes = sensitive.scan_source(job)
    write_json(job.work / "suggestions.json", {"zooms": zooms, "boxes": boxes})
    for i, start in enumerate(range(0, int(job.duration) + 1, 32)):
        if job.duration - start > 0.5:
            make_sheet(job, job.video, start, min(job.duration, start + 32), 1, job.work / f"overview-{i:02}.jpg")


def build_audio(a):
    job = Job(a.job)
    audio.build(job)
    if job.meta["audioTrack"] is not None:
        audio.compare_speech(job)


def build_plan(a):
    planner.build(Job(a.job))


def remotion(job, command, target, props, *extra):
    path = job.work / f"props-{Path(target).stem}.json"
    write_json(path, props, indent=None)
    run(["npx", "remotion", command, "src/index.ts", "Edit", target, f"--props={path}",
         f"--public-dir={job.public}", "--log=error", *extra], cwd=ROOT)


def stills(a):
    job = Job(a.job)
    props, _ = planner.build(job)
    folder = job.work / "stills"
    shutil.rmtree(folder, ignore_errors=True)
    frames = sorted({min(job.frames - 1, round(t * job.fps)) for t in a.times})
    remotion(job, "render", folder, props, f"--frames={','.join(map(str, frames))}", "--image-format=jpeg")
    for path in sorted(folder.iterdir()):
        print(path)


def render(job, target, start, frames):
    props, leaks = planner.build(job)
    last = start + frames
    leaks = [h for h in leaks if start <= h[0] < last]
    if leaks:
        fail(f"{len(leaks)} detected items are still visible in this range. Cover them in edit.json, or add them to allow")
    if job.meta["audioTrack"] is not None:
        job.need("public/clean.wav", "audio")
    props |= {"startFrame": start, "frames": frames, "zoomSource": upscale.zoom_source(job, props["cam"][start:last])}
    remotion(job, "render", target, props, "--codec=h264", "--crf=17", "--jpeg-quality=95",
             "--color-space=bt709", "--audio-codec=aac", "--audio-bitrate=320k", "--concurrency=6")
    print(f"rendered {target}")


def preview(a):
    job = Job(a.job)
    start = round(a.start * job.fps)
    if not 0 <= start < job.frames:
        fail("start is outside the video")
    frames = min(job.frames - start, round(a.length * job.fps))
    render(job, job.out / "preview.mp4", start, frames)
    job.meta |= {"previewStart": start, "previewFrames": frames, "approved": False}
    job.save()
    if job.meta["audioTrack"] is not None:
        ffmpeg("-ss", start / job.fps, "-i", job.video, "-t", frames / job.fps, "-map",
               f"0:a:{job.meta['audioTrack']}", "-c:a", "pcm_f32le", job.out / "preview-original.wav")


def approve(a):
    job = Job(a.job)
    job.need("out/preview.mp4", "preview")
    job.meta["approved"] = True
    job.save()
    print("preview approved")


def full(a):
    job = Job(a.job)
    if not job.meta["approved"] and not a.skip_preview:
        fail(f"the preview is not approved. After the user approves it, run ./render approve {job.name}")
    render(job, job.out / "full.mp4", 0, job.frames)


def check(a):
    job = Job(a.job)
    path = job.need(f"out/{a.target}.mp4", a.target)
    start = job.meta["previewStart"] if a.target == "preview" else 0
    frames = job.meta["previewFrames"] if a.target == "preview" else job.frames
    problems = []
    stream = next(s for s in probe(path)["streams"] if s["codec_type"] == "video")
    if int(stream["nb_frames"]) != frames or (stream["width"], stream["height"]) != (job.output_width, job.output_height):
        problems.append("frame count or size is wrong")
    if job.meta["audioTrack"] is not None:
        integrated, peak = loudness(path)
        print(f"loudness: {integrated:.1f} LUFS, {peak:.1f} dBTP")
        if abs(integrated - audio.TARGET_LUFS) > (1.5 if a.target == "preview" else 0.5):
            problems.append("loudness is off target")
        if peak > audio.PEAK_LIMIT_DBTP:
            problems.append("true peak is too high")
        offsets = audio.sync_offsets(job, path, start / job.fps)
        worst = max(offsets, key=abs, default=0)
        print(f"sync: worst offset {worst:.1f} ms over {len(offsets)} speech ranges")
        if abs(worst) > 20:
            problems.append("audio is out of sync")
    hits = read_json(job.need("work/sensitive.json", "analyze"))
    risky = {h[0] for h in hits["hits"]}
    keys = read_json(job.work / "track.json")["keyFrames"]
    edges = [f + d for b in read_json(job.work / "plan.json")["boxes"] for f in (b["from"], b["to"]) for d in (-1, 0, 1)]
    regular = range(start, start + frames, max(1, round(2 * job.fps)))
    chosen = {*sorted(risky)[::4], *keys[::2], *edges, *regular}
    chosen = [f - start for f in chosen if start <= f < start + frames]
    found = planner.rendered_leaks(job, start, sensitive.scan(path, chosen, "leak check"))
    for frame, kind in sorted(found):
        print(f"  LEAK? {kind} at {clock(frame / job.fps)} (frame {frame})")
    if found:
        problems.append(f"{len(found)} possible leaks")
    if not job.original_unchanged():
        problems.append("the original video has changed")
    write_json(job.work / f"check-{a.target}.json", {"sha256": sha256(path), "problems": problems})
    print("PASSED" if not problems else "PROBLEMS: " + "; ".join(problems))


def free_name(path):
    number, result = 2, path
    while result.exists():
        result = path.with_stem(f"{path.stem}-{number}")
        number += 1
    return result


def deliver(a):
    job = Job(a.job)
    path = job.need(f"out/{a.target}.mp4", a.target)
    checked = read_json(job.need(f"work/check-{a.target}.json", f"check --target {a.target}"))
    if checked["sha256"] != sha256(path):
        fail("the video changed after its last check. Run check again")
    if checked["problems"] and not a.accept_problems:
        fail("the last check found problems: " + "; ".join(checked["problems"]))
    original = job.original()
    pairs = [(path, "preview" if a.target == "preview" else "edited")]
    if a.target == "preview" and (job.out / "preview-original.wav").exists():
        pairs.append((job.out / "preview-original.wav", "preview-original"))
    for source, label in pairs:
        target = free_name(original.with_name(f"{original.stem}-{label}{source.suffix}"))
        shutil.copyfile(source, target)
        print(target)
        if a.open and target.suffix == ".mp4":
            run(["open", target])


def list_jobs(_):
    for path in sorted(JOBS.glob("*/job.json")):
        job = Job(path.parent.name)
        state = "full" if (job.out / "full.mp4").exists() else "approved" if job.meta["approved"] else "preview" if (job.out / "preview.mp4").exists() else "new"
        print(f"{job.name}  {clock(job.duration)}  {state}")


def main():
    parser = argparse.ArgumentParser(prog="./render")
    commands = parser.add_subparsers(required=True, metavar="command")

    def add(name, handler, help_text, job=True):
        p = commands.add_parser(name, help=help_text)
        p.set_defaults(handler=handler)
        if job:
            p.add_argument("job")
        return p

    p = add("init", init, "create a job from a video", job=False)
    p.add_argument("video")
    p.add_argument("--job")
    p.add_argument("--output", choices=["1080p", "source"], default="1080p",
                   help="1080p keeps zooms sharp for larger sources, source keeps the size of larger sources")
    add("list", list_jobs, "list jobs", job=False)
    add("track", choose_track, "choose the microphone track, or none").add_argument("index")
    add("analyze", analyze, "track the cursor and find sensitive text")
    add("audio", build_audio, "isolate and normalize the voice")
    p = add("sheet", sheet, "make a contact sheet of a time range")
    p.add_argument("start", type=float)
    p.add_argument("end", type=float)
    p.add_argument("--fps", type=float, default=2)
    p.add_argument("--every-frame", action="store_true")
    p.add_argument("--of", choices=["source", "preview", "full"], default="source")
    add("plan", build_plan, "validate edit.json and list uncovered items")
    add("stills", stills, "render single frames").add_argument("times", type=float, nargs="+")
    p = add("preview", preview, "render a 1-minute preview")
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--length", type=float, default=60)
    add("approve", approve, "record that the user approved the preview")
    p = add("full", full, "render the whole video")
    p.add_argument("--skip-preview", action="store_true")
    p = add("check", check, "check a rendered video")
    p.add_argument("--target", choices=["preview", "full"], default="preview")
    p = add("deliver", deliver, "copy the result next to the original")
    p.add_argument("--target", choices=["preview", "full"], default="preview")
    p.add_argument("--accept-problems", action="store_true")
    p.add_argument("--open", action="store_true")
    a = parser.parse_args()
    a.handler(a)


if __name__ == "__main__":
    main()
