import shutil

from common import HD_SHORT_SIDE, ffmpeg, probe

MAX_LONG_SIDE = 4096
FILTER = "scale={}:{}:flags=lanczos,unsharp=5:5:0.5:5:5:0"
COPY_SIZE_FACTOR = 4


def frame_count(path):
    return next(int(s["nb_frames"]) for s in probe(path)["streams"] if s["codec_type"] == "video")


def make_zoom_source(job, cam):
    soft = max(row[0] for row in cam) > max(1, job.sharp_zoom)
    if not soft or min(job.width, job.height) > HD_SHORT_SIDE:
        return None
    target = job.public / "upscaled.mp4"
    if target.exists():
        return target.name
    if job.video.stat().st_size * COPY_SIZE_FACTOR > shutil.disk_usage(job.public).free:
        print("not enough free disk space for clearer zooms, using the source as it is")
        return None
    print("making an upscaled copy for clearer zooms", flush=True)
    part = target.with_stem("upscaled-part")
    factor = min(1, MAX_LONG_SIDE / 2 / max(job.output_width, job.output_height))
    width, height = (2 * round(side * factor) for side in (job.output_width, job.output_height))
    ffmpeg("-i", job.video, "-map", "0:v:0", "-an", "-fps_mode", "passthrough",
           "-vf", FILTER.format(width, height), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", part)
    if frame_count(part) != frame_count(job.video):
        part.unlink()
        print("the upscaled copy does not match the source frames, using the source as it is")
        return None
    part.rename(target)
    return target.name
