#!/usr/bin/env python3
"""Render the lamp-tape animation of a multi-machine note list to an MP4.

  python3 tools/render_video.py notes.txt audio.wav "Title" out.mp4 [seconds_per_lamp]

The picture is the one tools/make_animation.py draws in the browser: one row of
48 lamps per computer, the rightmost lamp being now, shifting left every
`seconds_per_lamp` (default 0.125; use a thirty-second or sixteenth note).

Needs Pillow, ffmpeg on the PATH, and Helvetica Neue (macOS); set FONT below
for another typeface.
"""
import subprocess
import sys
import wave

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, LAMPS = 1920, 1080, 30, 48
FONT = ("/System/Library/Fonts/HelveticaNeue.ttc", 10)   # face 10 of the collection is Medium (65)
BACKGROUND, TEXT, TEXT_DIM = (11, 10, 9), (138, 125, 112), (58, 52, 47)


def dot(radius, colour):
    """Anti-aliased disc as an RGBA sprite."""
    size = int(2 * radius) + 5
    big = Image.new("L", (size * 8, size * 8), 0)
    c = size * 4
    ImageDraw.Draw(big).ellipse([c - radius * 8, c - radius * 8, c + radius * 8, c + radius * 8], fill=255)
    sprite = Image.new("RGBA", (size, size), colour + (0,))
    sprite.putalpha(big.resize((size, size), Image.LANCZOS))
    return sprite


def halo(radius, blur):
    """What a canvas shadow of blur `blur` leaves around the disc."""
    size = int(2 * radius + 6 * blur) + 5
    mask = Image.new("L", (size, size), 0)
    c = size / 2
    ImageDraw.Draw(mask).ellipse([c - radius, c - radius, c + radius, c + radius], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(blur / 2)).point(lambda a: int(a * 0.9))
    sprite = Image.new("RGBA", (size, size), (255, 110, 40, 0))
    sprite.putalpha(mask)
    return sprite


def main(notes_path, audio_path, title, out_path, step=0.125):
    notes = []
    for line in open(notes_path):
        f = line.split()
        if len(f) >= 5 and not line.startswith("#"):
            t0, dur, key, machine = float(f[0]), float(f[1]), int(f[2]), int(f[4])
            notes.append((t0, t0 + dur, machine, round(440 * 2 ** ((key - 69) / 12))))
    notes.sort()
    machines = 1 + max(n[2] for n in notes)
    with wave.open(audio_path) as w:
        seconds = w.getnframes() / w.getframerate()

    # 0: silent, 1: holding a note, 2: a note starts in this slot
    tape = [[0] * (int(seconds / step) + LAMPS + 2) for _ in range(machines)]
    for a, b, m, _ in notes:
        first = s = int(a / step)
        while s * step < b:
            tape[m][s] = 2 if s == first else tape[m][s] or 1
            s += 1

    unit = int(min(W / (LAMPS + 16), H / (machines * 2.2 + 8)))
    radius = unit * 0.26
    x0 = round((W - LAMPS * unit) / 2 + unit / 2)
    y0 = round((H - machines * 2.2 * unit) / 2)
    rows = [round(y0 + m * 2.2 * unit) for m in range(machines)]
    font = ImageFont.truetype(FONT[0], round(unit * 0.62), index=FONT[1])
    footer = round(y0 + machines * 2.2 * unit + unit * 1.2)

    def lit(v):
        return dot(radius, (round(38 + 217 * v), round(30 + 92 * v), round(26 + 20 * v)))

    sprites = {}
    glow = halo(radius, unit * 0.9)
    off = lit(0)

    def stamp(image, sprite, x, y):
        image.alpha_composite(sprite, (x - sprite.width // 2, y - sprite.height // 2))

    base = Image.new("RGBA", (W, H), BACKGROUND + (255,))
    pen = ImageDraw.Draw(base)
    for m, y in enumerate(rows):
        pen.text((x0 - unit * 1.4, y), f"{m + 1:02d}", font=font, fill=TEXT_DIM, anchor="rm")
        for c in range(LAMPS):
            stamp(base, off, x0 + c * unit, y)
    pen.text((x0 - unit / 2, footer), title, font=font, fill=TEXT, anchor="lm")

    encoder = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", audio_path, "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", out_path],
        stdin=subprocess.PIPE)

    first_note, last_key, last_bytes = 0, None, None
    for frame in range(int(seconds * FPS) + 1):
        t = frame / FPS
        now = int(t / step)
        while first_note < len(notes) and notes[first_note][1] <= t - 30:   # notes are far shorter than this
            first_note += 1
        sounding = [0] * machines
        for a, b, m, hz in notes[first_note:]:
            if a > t:
                break
            if b > t:
                sounding[m] = hz
        key = (now, tuple(sounding), int(t))
        if key != last_key:
            image = base.copy()
            pen = ImageDraw.Draw(image)
            for m, y in enumerate(rows):
                if sounding[m]:
                    pen.text((x0 - unit * 1.4, y), f"{m + 1:02d}", font=font, fill=TEXT, anchor="rm")
                    pen.text((x0 + (LAMPS + 0.4) * unit, y), f"{sounding[m]} Hz", font=font, fill=TEXT, anchor="lm")
                for c in range(LAMPS):
                    slot = now - (LAMPS - 1 - c)
                    held = tape[m][slot] if slot >= 0 else 0
                    age = 0.35 + 0.65 * c / LAMPS                         # older is dimmer
                    v = (1.0 if sounding[m] else 0.0) if c == LAMPS - 1 else 0.95 * age if held == 2 else 0.28 * age if held else 0.0
                    if v:
                        if v > 0.9:
                            stamp(image, glow, x0 + c * unit, y)
                        stamp(image, sprites.setdefault(round(v, 4), lit(v)), x0 + c * unit, y)
            pen.text((x0 + (LAMPS - 0.5) * unit, footer), f"{int(t) // 60}:{int(t) % 60:02d}", font=font, fill=TEXT, anchor="rm")
            last_key, last_bytes = key, image.convert("RGB").tobytes()
        encoder.stdin.write(last_bytes)
    encoder.stdin.close()
    if encoder.wait() != 0:
        sys.exit("ffmpeg failed")


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], *(float(a) for a in sys.argv[5:]))
