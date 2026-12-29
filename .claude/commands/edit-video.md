---
description: Edit a screen recording (auto-zoom, hide private info, clean voice) and deliver the full video
argument-hint: <path to video>
---

Edit this screen recording: $ARGUMENTS

Follow the workflow in CLAUDE.md. Run `./setup.sh` first if `.venv`, `node_modules`, or `vendor` is missing.

Make and deliver the full video without stopping for a preview ("Full video directly" in CLAUDE.md). If I ask for a preview first, deliver the 1-minute preview and wait for my approval instead. The video is delivered at 1080p, and the extra pixels of a larger source keep zooms sharp.

The best input is a recording made and exported at the screen's full resolution, 4K if possible, not a 1080p export. If `init` warns that every zoom will look soft, keep zooms low (see "Editing choices"), finish the video anyway, and tell me the largest sharp zoom and how to get a sharper result next time. Report:

- source and output resolution and the largest sharp zoom (printed by `init`), fps, duration, and what each audio track contains
- zooms and hidden items by timestamp, with any zoom that `plan` lists as soft, without repeating private values
- anything you were unsure about
- timestamps to listen to
