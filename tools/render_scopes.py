#!/usr/bin/env python3
"""Render a multi-machine note list as an MP4 of oscilloscope traces, one per computer.

  python3 tools/render_scopes.py notes.txt audio.wav "Title" out.mp4 [path/to/besm6_synth]

Each machine's notes are rendered on their own (default synth: build/besm6_synth)
and every strip is a scope on that machine's loudspeaker: 31 ms of its waveform,
one sample per pixel.  The sweep is triggered from the note being played, so a
held note stands still and you can read off its loop: the burst of work, then the
hold.  `audio.wav` is the full mix heard in the video.

Needs numpy, scipy, Pillow, ffmpeg on the PATH, and Helvetica Neue (macOS).
"""
import subprocess
import sys

import numpy as np
import scipy.io.wavfile as wf
from PIL import Image, ImageDraw, ImageFont

from render_spectra import BACKGROUND, FONT, FPS, H, TEXT, TEXT_DIM, W, stems

TRACE, TRACE_IDLE = (255, 122, 46), (96, 40, 16)
STRIP_W, STRIP_H, PITCH = 1480, 56, 62                    # pixels; one sample per pixel across
THICKNESS = 1.6                                           # of the trace, in pixels


def trace(samples, colour):
    """Anti-aliased picture (STRIP_H, STRIP_W, 3) of a waveform given as pixel heights about the centre line."""
    y = STRIP_H / 2 - samples
    lo = np.minimum(y[:-1], y[1:]) - THICKNESS / 2          # each column joins this sample to the next
    hi = np.maximum(y[:-1], y[1:]) + THICKNESS / 2
    rows = np.arange(STRIP_H, dtype=np.float32)[:, None]
    cover = np.clip(np.minimum(hi[None, :], rows + 1) - np.maximum(lo[None, :], rows), 0.0, 1.0)
    cover /= np.maximum(1.0, (hi - lo)[None, :] / (3 * THICKNESS)) ** 0.5   # a fast sweep is fainter, as on a tube
    back = np.array(BACKGROUND, np.float32)
    return (back + cover[..., None] * (np.array(colour, np.float32) - back)).astype(np.uint8)


def main(notes_path, audio_path, title, out_path, synth="build/besm6_synth"):
    notes = []
    for line in open(notes_path):
        f = line.split()
        if len(f) >= 5 and not line.startswith("#"):
            notes.append((float(f[0]), float(f[0]) + float(f[1]), int(f[4]), 1.0 / (440 * 2 ** ((int(f[2]) - 69) / 12))))
    notes.sort()
    machines = 1 + max(n[2] for n in notes)
    per_machine = [[n for n in notes if n[2] == m] for m in range(machines)]
    rate, mix = wf.read(audio_path)
    frames = int(len(mix) / rate * FPS) + 1

    waves = []
    for _, x in stems(notes_path, synth, machines):
        # Each scope's gain is set so that all but its rarest peaks fill the strip; those are clipped at the edge.
        limit = STRIP_H / 2 - 3
        x = np.clip(x * limit / (np.percentile(np.abs(x[x != 0]), 99.5) + 1e-9), -limit, limit)
        waves.append(np.concatenate([np.zeros(STRIP_W + 1, np.float32), x, np.zeros(STRIP_W + 1, np.float32)]))

    left = (W - STRIP_W) // 2 + 14
    top = (H - machines * PITCH - 40) // 2
    footer = top + machines * PITCH + 22
    font = ImageFont.truetype(FONT[0], 19, index=FONT[1])

    def labels(colour):
        image = Image.new("RGB", (W, H), BACKGROUND)
        pen = ImageDraw.Draw(image)
        for m in range(machines):
            pen.text((left - 20, top + m * PITCH + STRIP_H // 2), f"{m + 1:02d}", font=font, fill=colour, anchor="rm")
        return image

    base = labels(TEXT_DIM)
    ImageDraw.Draw(base).text((left, footer), title, font=font, fill=TEXT, anchor="lm")
    base_px = np.asarray(base).copy()
    lit_px = np.asarray(labels(TEXT))

    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", audio_path, "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", out_path],
        stdin=subprocess.PIPE)

    cursor = [0] * machines
    clock, clock_px = None, None
    for frame in range(frames):
        t = frame / FPS
        px = base_px.copy()
        for m in range(machines):
            mine = per_machine[m]
            while cursor[m] + 1 < len(mine) and mine[cursor[m] + 1][0] <= t:
                cursor[m] += 1
            note = mine[cursor[m]] if mine and mine[cursor[m]][0] <= t < mine[cursor[m]][1] else None
            end = t
            if note:                                         # trigger: a whole number of loop passes after the note began
                end = note[0] + np.floor((t - note[0]) / note[3]) * note[3]
            first = int(round(end * rate)) + 1               # index into the padded wave of the window's first sample
            window = waves[m][first:first + STRIP_W + 1]
            y = top + m * PITCH
            px[y:y + STRIP_H, left:left + STRIP_W] = trace(window, TRACE if note else TRACE_IDLE)
            if note:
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
