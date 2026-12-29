# render-simple

Turns a raw screen recording into a clean one: auto-zoom on the cursor, private information hidden, only your voice in the audio.

## Setup (once)

Needs an Apple Silicon Mac with `ffmpeg`, `node`, and `uv`.

```bash
git clone https://github.com/HORKimhab/render-simple.git
cd render-simple
./setup.sh
cp -n private-terms.example.txt private-terms.txt
```

Put your name, company, and private sites in `private-terms.txt`, one per line, so they are always detected. Git ignores this file.

## Use it with Claude Code

```bash
cd render-simple
claude
```

Then type:

```
/edit-video ~/Desktop/my recording.mp4
```

Claude edits the whole video and saves it next to the original. The result is 1080p.

**Record and export at your screen's full resolution, 4K if possible, and pass that file, not a 1080p export.** Zooming in enlarges part of the picture, so it needs the extra pixels: a 4K recording stays sharp up to a 2x zoom, while every zoom on a 1080p recording looks softer. Claude makes those zooms as clear as possible and warns you, but it can't restore detail that was never recorded.

To review a 1-minute preview before the full render, add "preview first" after the path. The files are:

- `<name>-edited.mp4`
- `<name>-preview.mp4` and `<name>-preview-original.wav`, if you asked for a preview

## Use it by hand

```bash
./render init "~/Desktop/my recording.mp4" --job my-video
./render analyze my-video
./render audio my-video
```

`init` prints the largest zoom that stays sharp. Add `--output source` to keep the size of a recording larger than 1080p, which makes zooms softer.

Edit `jobs/my-video/edit.json` (format in `CLAUDE.md`), then:

```bash
./render plan my-video
./render preview my-video
./render check my-video
./render deliver my-video --open
```

When you're happy with the preview:

```bash
./render approve my-video
./render full my-video
./render check my-video --target full
./render deliver my-video --target full --open
```

`./render list` shows all jobs. Each one keeps an uncensored copy of the video in `jobs/<name>`, so don't share that folder, and delete it when you're done.

## License

The code in this repo is under the [MIT License](LICENSE). It does not cover the images in `assets/cursors`, which show macOS cursors and may belong to Apple.

`setup.sh` installs other software that keeps its own license, including:

- [Remotion](https://github.com/remotion-dev/remotion/blob/main/LICENSE.md), which renders the video: free for individuals, non-profits, and companies with up to 3 employees. Larger companies need a paid Remotion license to use this tool.
- [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet/blob/main/LICENSE), which cleans the voice: MIT or Apache 2.0.
- [Omnilingual ASR](https://github.com/facebookresearch/omnilingual-asr/blob/main/LICENSE), the speech model: Apache 2.0. It is downloaded in the [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE) format, also Apache 2.0.
