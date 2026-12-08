#!/usr/bin/env python3
"""Render a multi-machine note list as an MP4 of scrolling spectrograms, one per computer.

  python3 tools/render_spectra.py notes.txt audio.wav "Title" out.mp4 [path/to/besm6_synth]

Each machine's notes are rendered on their own (default synth: build/besm6_synth)
so that every strip shows only what its machine is playing.  A strip is the last
six seconds of that machine: time runs left to right with now at the right edge,
frequency runs up from 60 Hz to 7.4 kHz on a logarithmic scale, and brightness is
level over a 54 dB range.  `audio.wav` is the full mix heard in the video.

Needs numpy, scipy, Pillow, ffmpeg on the PATH, and Helvetica Neue (macOS); set
FONT below for another typeface.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np
import scipy.io.wavfile as wf
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 30
FONT = ("/System/Library/Fonts/HelveticaNeue.ttc", 10)   # face 10 of the collection is Medium (65)
BACKGROUND, TEXT, TEXT_DIM = (11, 10, 9), (138, 125, 112), (58, 52, 47)
# level 0..1 -> colour: black, ember, neon orange, pale at the very top
RAMP = [(0.0, BACKGROUND), (0.45, (120, 40, 10)), (0.8, (255, 118, 40)), (1.0, (255, 216, 164))]
STRIP_W, STRIP_H, PITCH = 1480, 52, 62                    # pixels: strip size and distance between strips
HOP, COLUMN_PX, WINDOW = 400, 2, 4096                     # samples per column, pixels per column, FFT length
LOW_HZ, HIGH_HZ, RANGE_DB = 60.0, 7400.0, 54.0


def stems(notes_path, synth, machines):
    """Each machine alone, mono, as float arrays."""
    lines = [l for l in open(notes_path) if not l.startswith("#") and len(l.split()) >= 5]
    end = max(float(l.split()[0]) + float(l.split()[1]) for l in lines)
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for m in range(machines):
            mine = [l for l in lines if int(l.split()[4]) == m]
            # a silent marker note on the last machine keeps every stem the same length and seating
            mine.append(f"{end - 0.001:.4f} 0.001 0 0 {machines - 1} 0\n")
            notes, wav = os.path.join(tmp, f"{m}.txt"), os.path.join(tmp, f"{m}.wav")
            open(notes, "w").writelines(mine)
            subprocess.run([synth, wav, "--notes", notes], check=True)
            rate, x = wf.read(wav)
            out.append((rate, x.astype(np.float32).mean(axis=1) / 32768.0))
    return out


def spectrogram(rate, x, columns):
    """Picture of the whole stem: uint8 array (STRIP_H, columns, 3), low frequencies at the bottom.

    Column c covers the WINDOW samples ending at sample c * HOP, so it never shows the future."""
    x = np.concatenate([np.zeros(WINDOW, np.float32), x, np.zeros(HOP, np.float32)])
    window = np.hanning(WINDOW).astype(np.float32)
    f = np.fft.rfftfreq(WINDOW, 1 / rate)
    edges = np.geomspace(LOW_HZ, HIGH_HZ, STRIP_H + 1)
    lo = np.searchsorted(f, edges[:-1], side="right") - 1    # every row covers at least one FFT bin
    hi = np.maximum(np.searchsorted(f, edges[1:], side="left"), lo + 1)
    level = np.zeros((STRIP_H, columns), np.float32)
    for start in range(0, columns, 2000):
        idx = np.arange(start, min(start + 2000, columns))
        idx = idx[idx * HOP + WINDOW <= len(x)]
        if len(idx) == 0:
            break
        frames = x[idx[:, None] * HOP + np.arange(WINDOW)[None, :]] * window
        mag = np.abs(np.fft.rfft(frames, axis=1))
        for r in range(STRIP_H):
            level[r, idx] = mag[:, lo[r]:hi[r]].max(axis=1)
    ref = np.percentile(level, 99.9) + 1e-12
    v = np.clip(1.0 + 20 * np.log10(level / ref + 1e-9) / RANGE_DB, 0.0, 1.0)
    at = np.array([p for p, _ in RAMP])
    rgb = np.stack([np.interp(v, at, [c[k] for _, c in RAMP]) for k in range(3)], axis=-1)
    return rgb[::-1].astype(np.uint8), v.max(axis=0)


def main(notes_path, audio_path, title, out_path, synth="build/besm6_synth"):
    machines = 1 + max(int(l.split()[4]) for l in open(notes_path) if not l.startswith("#") and len(l.split()) >= 5)
    rate, mix = wf.read(audio_path)
    frames = int(len(mix) / rate * FPS) + 1
    columns = len(mix) // HOP + 2
    visible = STRIP_W // COLUMN_PX
    pictures, loud = zip(*(spectrogram(r, x, columns) for r, x in stems(notes_path, synth, machines)))

    left = (W - STRIP_W) // 2 + 14
    top = (H - machines * PITCH - 40) // 2
    footer = top + machines * PITCH + 22
    font = ImageFont.truetype(FONT[0], 19, index=FONT[1])

    def labels(colour, which):
        image = Image.new("RGB", (W, H), BACKGROUND)
        pen = ImageDraw.Draw(image)
        for m in which:
            pen.text((left - 20, top + m * PITCH + STRIP_H // 2), f"{m + 1:02d}", font=font, fill=colour, anchor="rm")
        return image

    base = labels(TEXT_DIM, range(machines))
    ImageDraw.Draw(base).text((left, footer), title, font=font, fill=TEXT, anchor="lm")
    base_px = np.asarray(base).copy()
    lit_px = np.asarray(labels(TEXT, range(machines)))        # the same numbers, lit, to copy from while a machine plays

    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", audio_path, "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", out_path],
        stdin=subprocess.PIPE)

    clock, clock_px = None, None
    for frame in range(frames):
        now = min(int(frame / FPS * rate / HOP), columns - 1)   # newest column on screen
        first = now + 1 - visible
        px = base_px.copy()
        for m in range(machines):
            y = top + m * PITCH
            strip = pictures[m][:, max(first, 0):now + 1]
            px[y:y + STRIP_H, left + STRIP_W - strip.shape[1] * COLUMN_PX:left + STRIP_W] = np.repeat(strip, COLUMN_PX, axis=1)
            if loud[m][now] > 0.35:
                px[y:y + STRIP_H, left - 60:left - 10] = lit_px[y:y + STRIP_H, left - 60:left - 10]
        second = frame // FPS
        if second != clock:
            clock = second
            tag = Image.new("RGB", (90, 28), BACKGROUND)
            ImageDraw.Draw(tag).text((90, 14), f"{second // 60}:{second % 60:02d}", font=font, fill=TEXT, anchor="rm")
            clock_px = np.asarray(tag)
        px[footer - 14:footer + 14, left + STRIP_W - 90:left + STRIP_W] = clock_px
        encoder.stdin.write(px.tobytes())
    encoder.stdin.close()
    if encoder.wait() != 0:
        sys.exit("ffmpeg failed")


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    main(*sys.argv[1:])
