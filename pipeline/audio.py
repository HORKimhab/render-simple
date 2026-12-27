import difflib
import shutil

import numpy as np
import soundfile as sf
from scipy.signal import butter, correlate, resample_poly, sosfiltfilt

from common import VENDOR, clock, fail, ffmpeg, loudness, read_json, run, write_json

RATE = 48000
INPUT_LUFS = -28.4
TARGET_LUFS = -16.0
PEAK_LIMIT_DBTP = -1.5


def level(samples):
    return 10 * np.log10(np.mean(np.square(samples)) + 1e-20)


def isolate(job):
    raw = job.work / "raw.wav"
    track = job.meta["audioTrack"]
    ffmpeg("-i", job.video, "-map", f"0:a:{track}", "-af", "aresample=async=1:first_pts=0",
           "-ac", "1", "-ar", RATE, "-c:a", "pcm_f32le", raw)
    measured, _ = loudness(raw)
    if measured < -65:
        fail(f"audio track {track} is silent. Choose another with ./render track {job.name} <index>")
    samples, _ = sf.read(raw)
    samples = np.pad(samples, (0, max(0, round(job.duration * RATE) - len(samples))))
    samples = samples * 10 ** ((INPUT_LUFS - measured) / 20)
    sf.write(raw, samples, RATE, subtype="FLOAT")
    sf.write(job.work / "input.wav", samples, RATE, subtype="PCM_16")
    shutil.rmtree(job.work / "isolated", ignore_errors=True)
    run([VENDOR / "deep-filter" / "deep-filter", "-D", "-o", job.work / "isolated",
         job.work / "input.wav"], capture_output=True)
    voice, _ = sf.read(job.work / "isolated" / "input.wav")
    return samples, np.pad(voice, (0, max(0, len(samples) - len(voice))))[: len(samples)]


def find_speech(voice):
    hop, size = RATE // 100, RATE // 50
    levels = np.array([level(voice[i:i + size]) for i in range(0, len(voice) - size, hop)])
    spans = []
    for i in np.flatnonzero(levels > -50):
        if spans and i - spans[-1][1] <= 35:
            spans[-1][1] = int(i) + 1
        else:
            spans.append([int(i), int(i) + 1])
    speech, noises = [], []
    for a, b in spans:
        entry = [round(a / 100, 2), round(b / 100 + 0.02, 2)]
        (speech if (levels[a:b] > -40).sum() >= 20 else noises).append(entry)
    return speech, noises


def subtract(spans, cuts):
    for c0, c1 in cuts:
        spans = [
            part
            for a, b in spans
            for part in ([a, min(b, c0)], [max(a, c1), b])
            if part[1] - part[0] > 0.02
        ]
    return spans


def gate(length, spans, cuts):
    gain = np.zeros(length)
    rise, fall = int(0.04 * RATE), int(0.08 * RATE)
    for start, end in spans:
        i, j = max(0, int((start - 0.12) * RATE)), min(length, int((end + 0.18) * RATE))
        window = np.ones(j - i)
        r, f = min(rise, len(window) // 2), min(fall, len(window) // 2)
        window[:r] = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
        if j < length:
            window[-f:] = 0.5 + 0.5 * np.cos(np.pi * np.arange(f) / f)
        gain[i:j] = np.maximum(gain[i:j], window)
    for start, end in cuts:
        i, j = max(0, int(start * RATE)), min(length, int(end * RATE))
        fade = min(int(0.01 * RATE), max(1, (j - i) // 2))
        window = np.zeros(j - i)
        window[:fade] = np.linspace(1, 0, fade)
        window[-fade:] = np.linspace(0, 1, fade)
        gain[i:j] *= window
    return gain


def build(job):
    if job.meta["audioTrack"] is None:
        print("no audio track, skipping audio")
        return
    edit = job.edit()
    raw, voice = isolate(job)
    speech, noises = find_speech(voice)
    cuts = edit.get("muteSpeech", [])
    spans = subtract(speech + edit.get("keepSpeech", []), cuts)
    if not spans:
        fail("no speech found. Add ranges to keepSpeech in edit.json if this is wrong")
    filtered = sosfiltfilt(butter(2, 70, "hp", fs=RATE, output="sos"), voice)
    gated = job.work / "gated.wav"
    sf.write(gated, filtered * gate(len(filtered), spans, cuts), RATE, subtype="FLOAT")
    clean = job.public / "clean.wav"
    gain = TARGET_LUFS - loudness(gated)[0]
    for _ in range(8):
        ffmpeg("-i", gated, "-af",
               f"pan=stereo|c0=c0|c1=c0,volume={gain}dB,"
               "acompressor=threshold=-14dB:ratio=1.8:attack=8:release=120:knee=6:makeup=1,"
               "aresample=192000,alimiter=limit=0.78:attack=3:release=60:level=false:latency=true,"
               "aresample=48000", "-ar", RATE, "-c:a", "pcm_s24le", clean)
        integrated, peak = loudness(clean)
        if abs(integrated - TARGET_LUFS) < 0.1:
            break
        gain += TARGET_LUFS - integrated
    write_json(job.work / "speech.json", {"speech": sorted(spans), "muted": noises}, indent=None)
    print(f"clean audio: {integrated:.1f} LUFS, {peak:.1f} dBTP, {len(spans)} speech ranges")
    report(raw, clean, spans, noises)


def report(raw, clean, spans, noises):
    cleaned = sf.read(clean)[0].mean(axis=1)[: len(raw)]
    raw = raw[: len(cleaned)]
    hop = RATE // 20
    before = np.array([level(raw[i:i + hop]) for i in range(0, len(raw) - hop, hop)])
    after = np.array([level(cleaned[i:i + hop]) for i in range(0, len(raw) - hop, hop)])
    loud = before > -36
    change = after - before
    if loud.any():
        usual = np.median(change[loud])
        reduced = np.flatnonzero(loud & (change < usual - 6)) * 0.05
        moments = []
        for t in reduced:
            if not moments or t - moments[-1] > 0.4:
                moments.append(float(t))
        print("listen (loud sound reduced or muted):", ", ".join(map(clock, moments)) or "none")
    print("muted short sounds:", ", ".join(clock(a) for a, _ in noises) or "none")
    gaps = np.ones(len(raw), bool)
    for a, b in spans:
        gaps[max(0, int((a - 0.13) * RATE)):int((b + 0.19) * RATE)] = False
    if gaps.any():
        print(f"gap noise: {level(raw[gaps]):.0f} dBFS before, {level(cleaned[gaps]):.0f} dBFS after")


def compare_speech(job):
    import sherpa_onnx
    from unidecode import unidecode

    model = next((VENDOR / "speech").glob("sherpa*"))
    recognizer = sherpa_onnx.OfflineRecognizer.from_omnilingual_asr_ctc(
        model=str(model / "model.int8.onnx"), tokens=str(model / "tokens.txt"), num_threads=4
    )

    def transcribe(samples, start, end):
        part = samples[int(max(0, start - 0.2) * 16000):int((end + 0.25) * 16000)]
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, part / max(1e-6, np.abs(part).max()) * 0.7)
        recognizer.decode_stream(stream)
        text = unidecode(stream.result.text).lower()
        return "".join(c for c in text if c.isalpha())

    spans = read_json(job.need("work/speech.json", "audio"))["speech"]
    raw = resample_poly(sf.read(job.work / "raw.wav")[0], 1, 3).astype("float32")
    clean = sf.read(job.public / "clean.wav")[0].mean(axis=1)
    clean = resample_poly(clean, 1, 3).astype("float32")
    doubtful = []
    for a, b in spans:
        x, y = transcribe(raw, a, b), transcribe(clean, a, b)
        score = difflib.SequenceMatcher(None, x, y, autojunk=False).ratio()
        if score < 0.65 or len(y) < 0.75 * len(x):
            doubtful.append(f"{clock(a)}-{clock(b)} ({score:.0%})")
    print(f"transcripts: {len(spans) - len(doubtful)}/{len(spans)} ranges match")
    print("listen (transcripts differ):", ", ".join(doubtful) or "none")


def sync_offsets(job, rendered, start):
    path = job.work / "rendered.wav"
    ffmpeg("-i", rendered, "-vn", "-ac", "1", "-ar", RATE, "-c:a", "pcm_f32le", path)
    raw, out = sf.read(job.work / "raw.wav")[0], sf.read(path)[0]
    offsets = []
    for a, b in read_json(job.work / "speech.json")["speech"]:
        i, j = int((a - start) * RATE), int((min(b, a + 3) - start) * RATE)
        if i < 0 or j > len(out) or b - a < 1.5:
            continue
        x, y = raw[i + int(start * RATE):j + int(start * RATE)], out[i:j]
        n = min(len(x), len(y))
        lag = correlate(y[:n], x[:n], method="fft").argmax() - n + 1
        offsets.append(lag / RATE * 1000)
    return offsets
