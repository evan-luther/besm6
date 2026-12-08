#!/usr/bin/env python3
"""Derive src/score.h, the measured data of the besm6 library, from the reference recording.

  yt-dlp -x --audio-format wav -o ref.wav https://www.youtube.com/watch?v=pOdrYOrZTFM
  python3 tools/analyze.py ref.wav > src/score.h          # fit (about two minutes)

  build/besm6_synth out.wav --room-noise                  # then score a render:
  python3 tools/analyze.py ref.wav --compare out.wav      # (needs the room noise; the recording has it)

Needs numpy and scipy.

Model: the console loudspeaker is clipped to one bit of a CPU register, so the
source is a two-level signal.  The test program is a chain of loops, so the bit
is periodic inside each stretch.  We recover, per stretch, the loop period and
a set of edge times whose harmonic magnitudes, through the measured channel,
equal the recorded ones.  Harmonic phases are not used: the channel's phase is
unknown, so the edge pattern is spectrally equivalent to the real one, not
identical to it.
"""
import sys
import numpy as np
import scipy.io.wavfile as wf
import scipy.signal as sg
from scipy.optimize import minimize

FMAX = 7400.0          # the YouTube copy is brick-walled just above this
# Loop periods found by an autocorrelation survey of the recording.  Index 1 is the calibration beep.
PERIODS_MS = [26.794, 6.530, 18.432, 15.021, 34.262, 32.303, 6.375, 15.27]
HOP = 0.005


def load(path):
    sr, x = wf.read(path)
    x = x.astype(float)
    if x.ndim > 1:
        x = x.mean(1)
    return sr, x / 32768.0


def hsum(s, sr, f0, K, half=False, rect=False):
    """Peak amplitudes at k*f0 (or (k+.5)*f0), k=1..K; Hann window unless rect."""
    n = len(s)
    w = np.ones(n) if rect else np.hanning(n)
    k = np.arange(1, K + 1) + (0.5 if half else 0.0)
    out = np.empty(K)
    t = np.arange(n) / sr
    for i in range(0, K, 256):                 # blocked: one-shot stretches have ~1000 harmonics
        E = np.exp(-2j * np.pi * f0 * np.outer(k[i:i + 256], t))
        out[i:i + 256] = np.abs(E @ (s * w))
    return out / w.sum() * 2


def cycle_length(x, sr):
    f, t, S = sg.spectrogram(x, sr, nperseg=2048, noverlap=2048 - 240)
    L = np.log(S[5:330] + 1e-12)
    L -= L.mean(1, keepdims=True)
    lags = np.arange(1400, 1800)
    c = [(L[:, :-l] * L[:, l:]).sum() / np.sqrt((L[:, :-l] ** 2).sum() * (L[:, l:] ** 2).sum()) for l in lags]
    return lags[int(np.argmax(c))] * 240 / sr


def survey(x, sr, cyc, ncyc):
    """Per 5 ms hop of one cycle: loop-period label (-1 = none) and activity, median over cycles."""
    xb = sg.sosfiltfilt(sg.butter(4, [80, FMAX], "bp", fs=sr, output="sos"), x)
    nh = int(cyc / HOP)
    win = int(0.07 * sr)
    idx = np.arange(len(xb))
    score = np.zeros((ncyc, nh, len(PERIODS_MS)))
    env = np.full((ncyc, nh), -99.0)
    for c in range(ncyc):
        for h in range(nh):
            a = int((c * cyc + h * HOP) * sr) - win // 2
            if a < 0 or a + win + int(0.04 * sr) >= len(xb):
                score[c, h] = np.nan
                env[c, h] = np.nan
                continue
            s = xb[a:a + win]
            env[c, h] = 10 * np.log10((xb[a + win // 2 - 480:a + win // 2 + 480] ** 2).mean() + 1e-12)
            for j, p in enumerate(PERIODS_MS):
                s2 = np.interp(a + p * 1e-3 * sr + np.arange(win), idx, xb)
                score[c, h, j] = (s * s2).sum() / np.sqrt((s * s).sum() * (s2 * s2).sum() + 1e-20)
    sc = np.nanmedian(score, 0)
    ev = np.nanmedian(env, 0)
    label = np.where(sc.max(1) > 0.45, sc.argmax(1), -1)
    label = sg.medfilt(label, 9).astype(int)
    floor = np.percentile(ev, 5)
    return label, ev > floor + 8.5, ev, floor


def rle(v):
    """[(start, end, value)] for runs of equal values."""
    cut = [0] + list(np.flatnonzero(np.diff(v)) + 1) + [len(v)]
    return [(a, b, int(v[a])) for a, b in zip(cut[:-1], cut[1:])]


def runs(label, active):
    """Active stretches as (t0, t1, loop index); -1 = no steady loop (played once as recorded)."""
    act = active.astype(int)
    for a, b, v in rle(act):                   # bridge dropouts up to 25 ms
        if v == 0 and b - a <= 5 and a > 0 and b < len(act):
            act[a:b] = 1
    out = []
    for a, b, v in rle(act):
        if v == 0 or (b - a) * HOP < 0.03:
            continue
        seg = label[a:b].copy()
        loops = set(seg[seg >= 0])
        if len(loops) == 1 and (b - a) * HOP <= 0.3:   # a short burst of one loop is that loop throughout
            seg[:] = loops.pop()
        pieces = rle(seg)
        for i, (pa, pb, pv) in enumerate(pieces):   # slivers, and unlabeled bits under 60 ms, join a neighbour
            if pb - pa < (6 if pv >= 0 else 12) and len(pieces) > 1:
                seg[pa:pb] = seg[pa - 1] if i > 0 else pieces[1][2]
        for pa, pb, pv in rle(seg):
            step = pb - pa if pv >= 0 else int(np.ceil((pb - pa) / np.ceil((pb - pa) * HOP / 0.08)))
            for c in range(pa, pb, step):
                out.append(((a + c) * HOP, (a + min(c + step, pb)) * HOP, pv))
    return out


def refine_f0(segs, sr, f0):
    best = (-1e99, f0)
    span = 4e-3
    for _ in range(3):
        for f in np.linspace(best[1] * (1 - span), best[1] * (1 + span), 41):
            e = sum(np.log(hsum(s, sr, f, int(FMAX / f)) + 1e-6).sum() for s in segs)
            if e > best[0]:
                best = (e, f)
        span /= 10
    return best[1]


def targets(x, sr, cyc, ncyc, t0, t1, f0):
    """Loop frequency and harmonic amplitudes of a stretch, median over cycles.  f0=None: one-shot."""
    segs = [x[int((c * cyc + t0) * sr):int((c * cyc + t1) * sr)] for c in range(ncyc)]
    segs = [s for s in segs if len(s) == len(segs[0]) and len(s) > 0]
    if f0 is None:
        f0 = 1.0 / (t1 - t0)
        return f0, np.median([hsum(s, sr, f0, int(FMAX / f0), rect=True) for s in segs], 0)
    f0 = refine_f0(segs[:2], sr, f0)
    K = int(FMAX / f0)
    T = np.median([hsum(s, sr, f0, K) for s in segs], 0)
    N = np.median([hsum(s, sr, f0, K, half=True) for s in segs], 0)
    return f0, np.sqrt(np.maximum(T ** 2 - N ** 2, (0.25 * N) ** 2))


def chan_db(f, table):
    tf, td = table
    d = np.interp(np.log(np.maximum(f, 1.0)), np.log(tf), td)
    lo = f < tf[0]
    d = np.where(lo, td[0] + 12 * np.log2(np.maximum(f, 5.0) / tf[0]), d)   # cone roll-off below first point
    hi = f > tf[-1]
    return np.where(hi, td[-1] - 60 * np.log2(np.maximum(f, 1.0) / tf[-1]), d)  # the recording stops here


def fit_edges(T, Hk, seed, init=None, restarts=4):
    """Edge times (fractions of a period, alternating rise/fall) whose harmonic amplitudes * Hk match T.

    Returns (edges, rms dB error over the strong harmonics, model amplitudes)."""
    K = len(T)
    k = np.arange(1, K + 1)
    rng = np.random.default_rng(seed)
    w = 1.0 / (np.sqrt(T) + 0.03 * np.sqrt(T.max())) ** 2

    def model(e):
        s = np.where(np.arange(len(e)) % 2 == 0, 1.0, -1.0)
        ph = np.exp(-2j * np.pi * np.outer(k, e))
        S = ph @ s
        return s, ph, S, np.abs(S) / (np.pi * k) * Hk

    def loss(e):
        s, ph, S, M = model(e)
        r = np.sqrt(M + 1e-9) - np.sqrt(T)
        dM = (Hk / (np.pi * k))[:, None] * np.real((np.conj(S) / (np.abs(S) + 1e-12))[:, None] * (-2j * np.pi * k)[:, None] * ph * s[None, :])
        g = (w * r / np.sqrt(M + 1e-9)) @ dM
        return (w * r * r).sum(), g

    best = None
    for _ in range(1 if init is not None else restarts):
        if init is not None:
            e = init
        else:
            n = 16 * K
            tt = np.arange(n) / n
            ph0 = rng.uniform(0, 2 * np.pi, K)
            v = np.zeros(n)
            for i in range(0, K, 256):
                v += (T / Hk)[i:i + 256] @ np.cos(2 * np.pi * np.outer(k[i:i + 256], tt) + ph0[i:i + 256, None])
            e = (np.flatnonzero(np.diff((v > 0).astype(int))) + 1) / n
            if len(e) < 2:
                e = np.array([0.25, 0.75])
            if len(e) % 2:
                e = e[:-1]
        for _pass in range(2):
            r = minimize(loss, e, jac=True, method="L-BFGS-B", options={"maxiter": 400})
            e = np.sort(np.mod(r.x, 1.0))
            keep = np.ones(len(e), bool)       # drop pulses too short to matter (and any crossed pairs)
            i = 0
            while i < len(e) - 1:
                if e[i + 1] - e[i] < 2e-4:
                    keep[i] = keep[i + 1] = False
                    i += 2
                else:
                    i += 1
            e = e[keep]
            if len(e) < 2:
                e = np.array([0.25, 0.75])
        l = loss(e)[0]
        if best is None or l < best[0]:
            best = (l, e)
    M = model(best[1])[3]
    err = 20 * np.log10((M + 1e-6) / (T + 1e-6))
    strong = T > T.max() * 10 ** (-30 / 20)
    return best[1], float(np.sqrt((err[strong] ** 2).mean())), M


def band_table(P, f, lo=100.0, hi=FMAX, n=28):
    edges = np.geomspace(lo, hi, n + 1)
    return [(float(np.sqrt(a * b)), float(10 * np.log10(P[(f >= a) & (f < b)].mean() + 1e-20))) for a, b in zip(edges[:-1], edges[1:])]


def analyze(path):
    sr, x = load(path)
    cyc = cycle_length(x, sr)
    ncyc = int(len(x) / sr / cyc)
    label, active, ev, floor = survey(x, sr, cyc, ncyc)
    rr = runs(label, active)
    log = lambda *a: print(*a, file=sys.stderr)
    log(f"cycle {cyc:.3f} s x{ncyc}, noise floor {floor:.1f} dB, {len(rr)} runs")

    # Channel (amplifier + cone + room + camera) from the beep, taken to be a full-swing 50 % square wave.
    fB0 = 1000 / PERIODS_MS[1]
    beeps = [(a, b) for a, b, l in rr if l == 1 and b - a >= 0.06]
    segs = [x[int((c * cyc + a) * sr):int((c * cyc + b) * sr)] for a, b in beeps for c in range(ncyc)]
    fB = refine_f0(segs[:6], sr, fB0)
    K = int(FMAX / fB)
    mags = []
    for s in segs:
        if len(s) > 0.05 * sr:
            mags.append(hsum(s, sr, fB, K))
    med = np.median(mags, 0)
    kodd = np.arange(1, K + 1, 2)
    chan = (kodd * fB, 20 * np.log10(med[::2] / (2 / (np.pi * kodd))))
    log(f"beep {fB:.2f} Hz, even/odd harmonic level {20*np.log10(np.median(med[1::2][:8])/np.median(med[::2][:8])):.1f} dB")

    # Stretches -> patterns.  A stretch reuses an earlier pattern of the same loop if the spectra agree.
    pats, events = [], []                      # pats: [loop, f0, T, edges]
    for a, b, l in rr:
        f0, T = targets(x, sr, cyc, ncyc, a, b, 1000 / PERIODS_MS[l] if l >= 0 else None)
        hit = None
        for i, (pl, pf0, pT, pe) in enumerate(pats):
            if l >= 0 and pl == l and len(pT) == len(T) and np.corrcoef(np.sqrt(pT), np.sqrt(T))[0, 1] > 0.9:
                hit = i
                break
        if hit is None:
            pats.append([l, f0, T, None])
            hit = len(pats) - 1
        events.append((a, b, hit))
        log(f"{a:6.3f}-{b:6.3f}  {'loop %.2f ms' % PERIODS_MS[l] if l >= 0 else 'one-shot'} -> pattern {hit}")

    # Fit, then let the loops correct the channel between the beep's sparse harmonics, and refit.
    for rnd in range(3):
        res_f, res_d = [], []
        for i, p in enumerate(pats):
            l, f0, T, e = p
            fk = np.arange(1, len(T) + 1) * f0
            Hk = 10 ** (chan_db(fk, chan) / 20)
            p[3], err, M = fit_edges(T, Hk, seed=i, init=e, restarts=4 if l >= 0 else 2)
            log(f"  round {rnd} pattern {i}: {1000/f0:.3f} ms, {len(p[3])} edges, fit rms {err:.1f} dB")
            if l >= 0:
                strong = T > T.max() * 10 ** (-30 / 20)
                res_f += list(fk[strong])
                res_d += list(20 * np.log10(T[strong] / (M[strong] + 1e-9)))
        if rnd == 2:
            break
        res_f, res_d = np.array(res_f), np.array(res_d)
        grid = np.geomspace(100, FMAX, 72)
        corr = np.zeros(len(grid))
        for j, g in enumerate(grid):
            m = np.abs(np.log2(res_f / g)) < 1 / 16
            if m.sum() >= 4:
                corr[j] = np.clip(np.median(res_d[m]), -12, 12)
        chan = (grid, chan_db(grid, chan) + corr)

    # Room/machine noise bed from the quietest hops.
    quiet = np.flatnonzero(ev < floor + 2.0)
    P = 0
    nfft = 1024
    for h in quiet:
        a = int(h * HOP * sr) - nfft // 2
        P = P + np.abs(np.fft.rfft(x[a:a + nfft] * np.hanning(nfft))) ** 2
    P = P / len(quiet) / (np.hanning(nfft) ** 2).sum() / sr * 2   # one-sided PSD
    noise = band_table(P, np.fft.rfftfreq(nfft, 1 / sr), lo=120.0, n=14)

    out = ["// Generated by tools/analyze.py from the reference recording. Do not edit.",
           f"constexpr double kCycle = {cyc:.4f};",
           "struct Pat { double period; int first, count; };",
           "struct Ev { float t0, t1; int pat; };",
           "constexpr float kEdges[] = {"]
    first = 0
    plines = []
    for l, f0, T, e in pats:
        out.append("  " + ", ".join(f"{v:.6f}f" for v in e) + ",")
        plines.append(f"  {{{1/f0:.9f}, {first}, {len(e)}}},")
        first += len(e)
    out += ["};", "constexpr Pat kPats[] = {"] + plines + ["};", "constexpr Ev kEvents[] = {"]
    out += [f"  {{{a:.3f}f, {b:.3f}f, {p}}}," for a, b, p in events]
    out += ["};", "// {Hz, dB}: response to a 0..1 bit (amplifier, cone, room, camera).", "constexpr float kChan[][2] = {"]
    out += ["  " + ", ".join(f"{{{f:.1f}f, {d:.2f}f}}" for f, d in zip(*chan)) + ","]
    out += ["};", "// {Hz, dB re 1/Hz}: noise power spectral density between the tones.", "constexpr float kNoise[][2] = {"]
    out += ["  " + ", ".join(f"{{{f:.1f}f, {d:.2f}f}}" for f, d in noise) + ","]
    out += ["};"]
    print("\n".join(out))


def compare(ref, test):
    sr, x = load(ref)
    sr2, y = load(test)
    assert sr == sr2, "sample rates differ"
    cyc = cycle_length(x, sr)
    n = int(cyc * sr)

    def bands(s):
        f, t, S = sg.spectrogram(s, sr, nperseg=2048, noverlap=1024)
        edges = np.geomspace(100, FMAX, 25)
        B = np.array([S[(f >= a) & (f < b)].mean(0) for a, b in zip(edges[:-1], edges[1:])])
        return 10 * np.log10(B + 1e-14)

    R = [bands(x[c * n:(c + 1) * n]) for c in range(int(len(x) / n))]
    Y = bands(y[:n])
    m = min(Y.shape[1], R[0].shape[1])
    rms = lambda a, b: float(np.sqrt(((a[:, :m] - b[:, :m]) ** 2).mean()))
    own = [rms(R[i], R[j]) for i in range(len(R)) for j in range(i)]
    print(f"band levels (24 bands 100-{FMAX:.0f} Hz, 43 ms frames), RMS difference in dB")
    print("  synth vs each recorded cycle:    " + " ".join(f"{rms(Y, r):.1f}" for r in R))
    print("  recorded cycles vs each other:   " + " ".join(f"{v:.1f}" for v in own))
    print(f"  mean level, synth - recording:   {float(np.mean([(Y[:, :m] - r[:, :m]).mean() for r in R])):+.1f} dB")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[2] == "--compare":
        compare(sys.argv[1], sys.argv[3])
    else:
        analyze(sys.argv[1])
