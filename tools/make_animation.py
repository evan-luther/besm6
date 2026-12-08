#!/usr/bin/env python3
"""Write a self-contained HTML animation for a multi-machine note list.

  python3 tools/make_animation.py notes.txt audio.wav "Title" [seconds_per_lamp] > animation.html

One row of 48 lamps per computer, as on the BESM-6 console, used as a tape of
the last few seconds: the rightmost lamp is now, and it is lit while that
machine is sounding.  A note's first lamp is bright and the rest of it dim, so
the rhythm shows as it goes by.  Every `seconds_per_lamp` (default 0.125; use a sixteenth
note) the row shifts one lamp to the left, so what was played scrolls away.
The pitch a machine is playing is written at the end of its row.
"""
import json
import sys

notes = []
for line in open(sys.argv[1]):
    f = line.split()
    if len(f) >= 5 and not line.startswith("#"):
        t0, dur, key, machine = float(f[0]), float(f[1]), int(f[2]), int(f[4])
        notes.append([round(t0, 3), round(t0 + dur, 3), machine, round(440 * 2 ** ((key - 69) / 12))])
notes.sort()
step = float(sys.argv[4]) if len(sys.argv) > 4 else 0.125

print("""<!doctype html>
<meta charset="utf-8">
<title>%(title)s</title>
<style>
  html, body { margin: 0; height: 100%%; background: #0b0a09; overflow: hidden; }
  canvas { display: block; width: 100vw; height: 100vh; cursor: pointer; }
</style>
<canvas></canvas>
<audio src="%(audio)s" preload="auto"></audio>
<script>
const TITLE = %(title_json)s, STEP = %(step)s, NOTES = %(notes)s;   // [start, end, machine, Hz]
const MACHINES = 1 + Math.max(...NOTES.map(n => n[2])), LAMPS = 48;
const SLOTS = Math.ceil(Math.max(...NOTES.map(n => n[1])) / STEP) + LAMPS;
const tape = Array.from({ length: MACHINES }, () => new Uint8Array(SLOTS));   // what the machine did in each slot
for (const [a, b, m] of NOTES)
  for (let s = Math.floor(a / STEP), first = s; s * STEP < b; s++) tape[m][s] = s === first ? 2 : tape[m][s] || 1;   // 2: a note starts

const canvas = document.querySelector("canvas"), g = canvas.getContext("2d"), audio = document.querySelector("audio");
canvas.onclick = () => audio.paused ? audio.play() : audio.pause();

function frame() {
  const dpr = devicePixelRatio || 1, W = canvas.width = innerWidth * dpr, H = canvas.height = innerHeight * dpr;
  const t = audio.currentTime, now = Math.floor(t / STEP);
  const sounding = Array(MACHINES).fill(0);
  for (const n of NOTES) { if (n[0] > t) break; if (n[1] > t) sounding[n[2]] = n[3]; }

  const unit = Math.min(W / (LAMPS + 16), H / (MACHINES * 2.2 + 8));
  const x0 = (W - LAMPS * unit) / 2 + unit / 2, y0 = (H - MACHINES * 2.2 * unit) / 2;
  g.fillStyle = "#0b0a09";
  g.fillRect(0, 0, W, H);
  g.font = `500 ${unit * 0.62}px "HelveticaNeue-Medium", "Helvetica Neue", Helvetica, Arial, sans-serif`;   // Helvetica Neue 65 Medium
  g.textBaseline = "middle";
  for (let m = 0; m < MACHINES; m++) {
    const y = y0 + m * 2.2 * unit;
    g.fillStyle = sounding[m] ? "#8a7d70" : "#3a342f";
    g.textAlign = "right";
    g.fillText(String(m + 1).padStart(2, "0"), x0 - unit * 1.4, y);
    g.textAlign = "left";
    if (sounding[m]) g.fillText(sounding[m] + " Hz", x0 + (LAMPS + 0.4) * unit, y);
    for (let c = 0; c < LAMPS; c++) {
      const slot = now - (LAMPS - 1 - c);
      const held = slot >= 0 ? tape[m][slot] : 0, age = 0.35 + 0.65 * c / LAMPS;   // older is dimmer
      const v = c === LAMPS - 1 ? (sounding[m] ? 1 : 0) : held === 2 ? 0.95 * age : held ? 0.28 * age : 0;
      g.beginPath();
      g.arc(x0 + c * unit, y, unit * 0.26, 0, 7);
      g.fillStyle = `rgb(${38 + 217 * v}, ${30 + 92 * v}, ${26 + 20 * v})`;
      if (v > 0.9) { g.shadowColor = "rgba(255, 110, 40, 0.9)"; g.shadowBlur = unit * 0.9; }
      g.fill();
      g.shadowBlur = 0;
    }
  }
  g.fillStyle = "#8a7d70";
  g.textAlign = "left";
  g.fillText(TITLE, x0 - unit / 2, y0 + MACHINES * 2.2 * unit + unit * 1.2);
  g.textAlign = "right";
  const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s %% 60)).padStart(2, "0")}`;
  g.fillText(audio.paused && t === 0 ? "click to play" : clock(t), x0 + (LAMPS - 0.5) * unit, y0 + MACHINES * 2.2 * unit + unit * 1.2);
  requestAnimationFrame(frame);
}
frame();
</script>""" % {"title": sys.argv[3], "title_json": json.dumps(sys.argv[3]), "audio": sys.argv[2], "step": step,
               "notes": json.dumps(notes, separators=(",", ":"))})
