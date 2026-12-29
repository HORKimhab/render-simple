# render-simple

Edits screen recordings: zooms to follow the cursor, hides private information with solid boxes, and keeps only the speaker's voice. Everything runs locally.

`./render <command> <job>` does the mechanical work. Your job is to make the decisions in `jobs/<job>/edit.json` and to look at the results.

## Rules

- Never modify the original video. `init` works on a copy, and `check` confirms the original is unchanged.
- Never upload the video, its frames, or its audio.
- Never repeat private values in messages, file names, or `edit.json` ids. Describe them ("email in a tab") with timestamps.
- `/edit-video` delivers the full video directly, using `full --skip-preview`. If the user asks for a preview first, stop after the preview, run `approve` only after they say it is good, and don't use `--skip-preview`.
- After any render, run `check`, and fix problems before `deliver`. Use `--accept-problems` only for a confirmed false alarm, and tell the user about it.
- If you can't tell which voice or audio track is the user's, ask before running `audio`.
- `jobs/` and `private-terms.txt` contain private data. Keep them out of git.

## Workflow

1. `./render init "<video>"` prints the job name, source size, output size, largest sharp zoom, fps, duration, and audio tracks. If it warns that every zoom will look soft, tell the user. With several tracks, choose the microphone with `./render track <job> <index>`. Use `none` for a recording without speech.
2. Run `analyze` and `audio` in the background. A 3-minute video takes about 5 minutes to analyze.
3. Read `work/suggestions.json` and every `work/overview-*.jpg` (one frame per second).
4. Fill in `edit.json`: start from the suggestions, then correct them. Merge duplicate boxes that cover the same item.
5. Look for what the text scan can't see (list below), using `sheet <job> <start> <end> --every-frame` around each window, tab, or dropdown change. A sheet holds 32 frames.
6. `./render plan <job>` must report 0 visible items. It also lists each zoom above the largest sharp zoom as `SOFT zoom`: lower it if the action stays readable.
7. `./render stills <job> <seconds...>` for each box and zoom, and look at the images.
8. `./render preview <job>`, with `--start` if the first minute has little cursor activity, speech, or private information.
9. `./render check <job>`, then look at `sheet <job> <start> <end> --of preview` for each zoom change and box edge. Times are relative to the start of the preview.
10. `./render deliver <job> --open`. Report zooms, hidden items, and the "listen" timestamps from `audio`. Stop for approval.
11. After approval: finish `edit.json` for the rest of the video, then `approve`, `full` (in the background), `check --target full`, `deliver --target full --open`.

### Full video directly

Do steps 1-7 for the whole video, then `full <job> --skip-preview` (in the background) and `check --target full`. Look at `sheet <job> <start> <end> --of full` for each zoom change and box edge, fix problems and render again, then `deliver --target full --open`. Nobody reviews a preview here, so check every box edge. `check` ignores items in `allow`, so look at those areas frame by frame.

The output's short side is 1080 px, with the source's aspect ratio. Smaller sources are scaled up, which adds no detail. Larger sources are scaled down, and their extra pixels keep zooms sharp. `init --output source` keeps the size of a larger source, but then every zoom is soft. Use it only if the user asks for the original size.

A zoom is fully sharp up to `source width / output width`: 1x for a 1080p source, 1.33x for 1440p, 1.5x for 1620p, 2x for 4K. The real fix for soft zooms is to record and export at the screen's full resolution, 4K if possible, and pass that file.

For sources up to 1080p with zooms, `preview` and `full` first make an upscaled, lightly sharpened copy of the whole video (`public/upscaled.mp4`, takes about 0.8x the video's length and roughly 1.5x the source's disk space) and use it for the zoomed frames only. Text gets clearer, but no detail is restored. Without enough free disk space, the render says so and uses the source. `stills` skips this, so its zooms look softer than the final video.

`full` takes about 2-3x the video's length, and up to 5x when most of a 1080p source is zoomed. After changing `keepSpeech` or `muteSpeech`, run `audio` again before rendering.

## edit.json

Times are seconds in the original video. Positions are pixels in the source frame, before zoom and before scaling to the output size. See `examples/python-setup.edit.json`, an approved edit made before the sharp zoom limit, so its zooms are high for a 1080p source.

```json
{
  "zooms": [
    { "start": 4.4, "end": 13.5, "zoom": 1.5 },
    { "start": 116.7, "end": 148.3, "zoom": 1.7, "center": [900, 420] }
  ],
  "boxes": [
    { "id": "browser-tabs", "start": 21, "end": 177.6, "x": 80, "y": 8, "w": 985, "h": 36 },
    { "id": "scrolling-email", "start": 30, "end": 32, "keys": [
      { "t": 30, "x": 400, "y": 700, "w": 300, "h": 30 },
      { "t": 32, "x": 400, "y": 200, "w": 300, "h": 30 }
    ] }
  ],
  "allow": [
    { "kind": "mail-tab", "start": 22, "end": 28, "x": 600, "y": 150, "w": 700, "h": 80 }
  ],
  "keepSpeech": [[55.7, 56.4]],
  "muteSpeech": [[90.5, 90.7]]
}
```

- `zooms`: above 1 and at most 2, no overlaps, 0.5s ease included at both ends. The camera follows the cursor unless `center` is set.
- `boxes`: solid, with 4 px and 4 frames of padding added. Use `keys` for content that moves.
- `allow`: scan results that are safe to show, limited to that time and area.
- `keepSpeech`: words the voice detection muted. `muteSpeech`: noises it kept.

## Editing choices

- Zoom on clicks and sustained cursor activity: up to 2x for a 4K source, and 1.25-1.35x for a 1080p source. In between, stay near the largest sharp zoom. Go higher only when the text is too small to read otherwise. Stay at 1x when idle, while scrolling, or when the action fills the screen.
- End a zoom about 0.1s before a hard cut to another window.
- Use a fixed `center` for terminals and typing, where the cursor barely moves.
- If unsure whether something is private, hide it and tell the user.

## What the text scan misses

- Pictures: account photos and avatars, faces, QR codes.
- Names and private sites that aren't in `private-terms.txt`. Ask the user for terms to add, one per line.
- Browser autocomplete and history dropdowns, which can show a private site for only 2-3 frames.
- Terminal title bars, which show the username and get longer while a command runs. Make the box as wide as the window.
- Private information spoken aloud.

## Known limits

- Transcript comparison is a hint, not proof. Khmer recognition is rough, so give the user the timestamps to listen to.
- You can't hear audio. Never claim it sounds good.
- Voice isolation removes noise, not a second person talking at a similar volume.
- Cursor templates in `assets/cursors` match the large macOS cursor. If `analyze` finds the cursor in few samples, add grayscale crops from a 1080p frame and their hotspots to `cursors.json`.
- `setup.sh` supports Apple Silicon Macs only.

## Code

- `pipeline/cli.py` has the commands, `track.py` the cursor and screen changes, `sensitive.py` the text scan, `audio.py` the voice cleanup, `plan.py` the camera path and boxes, `upscale.py` the clearer copy for zooms. `src/Edit.tsx` is the Remotion composition.
- No comments or docstrings in code.
- After changes, run `npm run typecheck` and `.venv/bin/python -m unittest discover tests` (needs `./setup.sh`, renders short generated clips), and test with a short preview: `./render preview <job> --start 20 --length 10`.
- Audio levels and gate settings in `audio.py` come from an approved video. Change them only if the user asks for a different sound.
