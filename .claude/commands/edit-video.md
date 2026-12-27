---
description: Edit a screen recording (auto-zoom, hide private info, clean voice) and deliver the full video
argument-hint: <path to video>
---

Edit this screen recording: $ARGUMENTS

Follow the workflow in CLAUDE.md. Run `./setup.sh` first if `.venv`, `node_modules`, or `vendor` is missing.

Make and deliver the full video without stopping for a preview ("Full video directly" in CLAUDE.md). If I ask for a preview first, deliver the 1-minute preview and wait for my approval instead. The video is delivered in HD: a source with a short side below 1080 px is scaled up to 1080p, and larger sources keep their size. Report:

- source and output resolution (both printed by `init`), fps, duration, and what each audio track contains
- zooms and hidden items by timestamp, without repeating private values
- anything you were unsure about
- timestamps to listen to
