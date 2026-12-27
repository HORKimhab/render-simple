#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

for tool in ffmpeg ffprobe node npm uv curl; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool"; exit 1; }
done
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "setup.sh supports Apple Silicon Macs only"; exit 1; }

[ -d node_modules ] || npm ci
[ -x .venv/bin/python ] || uv venv -q -p 3.11 .venv
uv pip install -q -p .venv/bin/python -r requirements.txt
uv pip uninstall -q -p .venv/bin/python opencv-python 2>/dev/null || true
uv pip install -q -p .venv/bin/python --reinstall-package opencv-python-headless opencv-python-headless==5.1.0.95

mkdir -p vendor/deep-filter vendor/speech
DF=vendor/deep-filter/deep-filter
DF_SHA=4601e7f4e4c03e59a4c5b5000216ef3add3e808799cfccd95e14e83ea4611081
if [ ! -f "$DF" ]; then
  curl -fL -o "$DF.part" https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-aarch64-apple-darwin
  echo "$DF_SHA  $DF.part" | shasum -a 256 -c -
  mv "$DF.part" "$DF"
fi
echo "$DF_SHA  $DF" | shasum -a 256 -c -
chmod +x "$DF"

MODEL=sherpa-onnx-omnilingual-asr-1600-languages-300M-ctc-int8-2025-11-12
if [ ! -f "vendor/speech/$MODEL/model.int8.onnx" ]; then
  curl -fL -o vendor/speech/model.tar.bz2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$MODEL.tar.bz2"
  tar xjf vendor/speech/model.tar.bz2 -C vendor/speech
  rm vendor/speech/model.tar.bz2
fi
echo "Setup complete. Next: ./render init <video>"
