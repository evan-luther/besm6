#!/usr/bin/env python3
"""Turn tracks of a MIDI file into a note list for `besm6_synth --notes`.

  python3 tools/mid2notes.py song.mid FIRST_BEAT LAST_BEAT TRACK:LEVEL [TRACK:LEVEL ...] > song.txt
  python3 tools/mid2notes.py song.mid          # list the tracks

LEVEL sets how loud a track is on the shared bit.  "1.5%" asks for equal loudness
across the track's range: the pulse is that duty cycle at A4 (440 Hz) and widens
with the square root of the period below it, which keeps a note's power inside
the speaker's band constant.  (A narrow pulse has a flat spectrum, so a fixed
width makes low notes weak and a fixed duty makes them a loud buzz.)  A bare
number is a fixed pulse width in microseconds.

With --machines N every note gets a computer to itself (N is how many there are;
a track keeps to the same ones where it can), and "25%" is then a plain duty
cycle: 50% is a square wave, the loudest a bit can be; narrower is quieter and
brighter.

LEVEL "loop" gives the note to the machine's own program loop instead of a plain
pulse: the buzzing voice of the recording.

TRACK:LEVEL:glide makes each note of the track start off pitch and walk home in
the machine's loop-length steps.  The starting offsets (semitones) are the pitch
movements of the short 250-540 Hz tones heard over the loops in the reference
recording, taken in order.

--tempo 0.92 plays at 92 % of the file's tempo.

Assumes one tempo for the whole file (the first one found).
"""
import struct
import sys

# start-to-end movement of ten of the recording's gliding tones, as the offset a note starts from
GLIDES = [1.35, 2.0, 2.8, -1.7, -3.5, 1.5, 1.6, 1.0, 3.3, -0.9]


def parse(path):
    d = open(path, "rb").read()
    assert d[:4] == b"MThd", "not a MIDI file"
    ntracks, div = struct.unpack(">HH", d[10:14])
    p, tempo, tracks = 14, 500000, []
    for _ in range(ntracks):
        assert d[p:p + 4] == b"MTrk"
        q, end = p + 8, p + 8 + struct.unpack(">I", d[p + 4:p + 8])[0]
        p = end
        t, status, name, on, notes = 0, 0, "", {}, []

        def vlq():
            nonlocal q
            v = 0
            while True:
                b = d[q]
                q += 1
                v = (v << 7) | (b & 127)
                if b < 128:
                    return v

        while q < end:
            t += vlq()
            b = d[q]
            if b == 0xFF:
                kind = d[q + 1]
                q += 2
                n = vlq()
                if kind == 3:
                    name = d[q:q + n].decode("latin1")
                if kind == 0x51 and not tracks and tempo == 500000:
                    tempo = int.from_bytes(d[q:q + n], "big")
                q += n
            elif b in (0xF0, 0xF7):
                q += 1
                q += vlq()
            else:
                if b & 0x80:
                    status = b
                    q += 1
                kind, ch = status & 0xF0, status & 15
                if kind in (0xC0, 0xD0):
                    q += 1
                    continue
                key, vel = d[q], d[q + 1]
                q += 2
                if kind == 0x90 and vel:
                    on[ch, key] = t
                elif kind in (0x80, 0x90) and (ch, key) in on:
                    start = on.pop((ch, key))
                    notes.append((start / div, (t - start) / div, key))
        tracks.append((name, sorted(notes)))
    return tempo * 1e-6, tracks


if __name__ == "__main__":
    args = sys.argv[1:]
    machines = 0
    if "--machines" in args:
        at = args.index("--machines")
        machines = int(args[at + 1])
        del args[at:at + 2]
    tempo = 1.0
    if "--tempo" in args:
        at = args.index("--tempo")
        tempo = float(args[at + 1])
        del args[at:at + 2]
    beat, tracks = parse(args[0])
    beat /= tempo
    if len(args) < 4:
        for i, (name, notes) in enumerate(tracks):
            if notes:
                print(f"{i}: {name!r}, {len(notes)} notes, beats {notes[0][0]:.1f}-{notes[-1][0]:.1f}, keys {min(n[2] for n in notes)}-{max(n[2] for n in notes)}")
        sys.exit(0)
    first, last = float(args[1]), float(args[2])
    rows, home = [], 0
    for spec in args[3:]:
        i, level, *glide = spec.split(":")
        part = [n for n in tracks[int(i)][1] if first <= n[0] < last]
        for start, dur, key in part:
            period_us = 1e6 / (440.0 * 2 ** ((key - 69) / 12))
            pct = float(level[:-1]) / 100 if level.endswith("%") else None
            width = 0.0 if level == "loop" else float(level) if pct is None else pct * period_us if machines else pct * (period_us * 1e6 / 440.0) ** 0.5
            rows.append([(start - first) * beat, min(dur, last - start) * beat, key, width, home,
                         GLIDES[len(rows) % len(GLIDES)] if glide else 0.0])
        if part:   # the next track's first choice of machine starts after this track's busiest moment
            home += max(sum(1 for a, d, _ in part if a <= s < a + d) for s, _, _ in part)
    print("# start_s duration_s midi_note pulse_width_us machine glide_semitones")
    busy = [0.0] * machines
    for t0, dur, key, width, home, glide in sorted(rows):
        line = f"{t0:.4f} {dur:.4f} {key} {width:.1f}"
        machine = 0
        if machines:
            free = [m % machines for m in range(home, home + machines) if busy[m % machines] <= t0 + 1e-6]
            if not free:
                sys.exit(f"more than {machines} notes at {t0:.2f} s")
            busy[free[0]] = t0 + dur
            machine = free[0]
        line += f" {machine} {glide:g}"
        print(line)
