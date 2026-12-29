import shutil

from common import HD_SHORT_SIDE, fail, ffmpeg, probe

MAX_LONG_SIDE = 4096
FILTER = "scale={}:{}:flags=lanczos,unsharp=5:5:0.5:5:5:0"
COPY_SIZE_LIMIT = 4


def frame_count(path):
    return next(int(s["nb_frames"]) for s in probe(path)["streams"] if s["codec_type"] == "video")


def zoom_source(job, cam):
    width, height = 2 * job.output_width, 2 * job.output_height
    soft = max(row[0] for row in cam) > job.sharp_zoom
    if not soft or min(job.width, job.height) > HD_SHORT_SIDE or max(width, height) > MAX_LONG_SIDE:
        return None
    target = job.public / "upscaled.mp4"
    if target.exists():
        return target.name
    if job.video.stat().st_size * COPY_SIZE_LIMIT > shutil.disk_usage(job.public).free:
        print("not enough free disk space for clearer zooms, using the source as it is")
        return None
    print("making an upscaled copy for clearer zooms", flush=True)
    part = target.with_stem("upscaled-part")
    ffmpeg("-i", job.video, "-map", "0:v:0", "-an", "-fps_mode", "passthrough",
           "-vf", FILTER.format(width, height), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", part)
    if frame_count(part) != frame_count(job.video):
        fail("the upscaled copy has a different number of frames than the source")
    part.rename(target)
    return target.name
