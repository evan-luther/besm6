// BESM-6 console loudspeaker: the engine.  See include/besm6/besm6.h for the API
// and README.md for where every number comes from.
//
//   score (loops of bit flips)  ->  two-level signal  ->  amplifier/cone/room  ->  + machine-hall noise
//
// score.h holds the loops of the test program heard in the reference recording
// and the measured channel; tools/analyze.py regenerates it.

#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <random>
#include <string>
#include <vector>

#include "besm6/besm6.h"
#include "internal.h"
#include "score.h"

namespace besm6 {
namespace detail {

constexpr double kPi = 3.14159265358979323846;
constexpr int kRate = kSampleRate;
constexpr int kOversample = kBitRate / kRate;  // the bit is rendered at 192 kHz
constexpr int kChanTaps = 16384;               // channel impulse response at the bit rate (85 ms)
constexpr int kNoiseTaps = 2048;
// The reference recording carries nothing above its last channel point (7.4 kHz), so
// whatever the bit does up there is unknown; it is cut rather than invented.
constexpr double kChanTopSlope = 60.0;         // dB per octave

using cd = std::complex<double>;

void fft(std::vector<cd>& a, bool inverse) {
    const size_t n = a.size();
    for (size_t i = 1, j = 0; i < n; ++i) {
        size_t bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) std::swap(a[i], a[j]);
    }
    for (size_t len = 2; len <= n; len <<= 1) {
        const cd w = std::polar(1.0, (inverse ? 2 : -2) * kPi / double(len));
        for (size_t i = 0; i < n; i += len) {
            cd u = 1;
            for (size_t k = 0; k < len / 2; ++k, u *= w) {
                const cd x = a[i + k], y = a[i + k + len / 2] * u;
                a[i + k] = x + y;
                a[i + k + len / 2] = x - y;
            }
        }
    }
    if (inverse)
        for (cd& v : a) v /= double(n);
}

// Toggle instants of the tapped bit over [0, seconds), in seconds, ascending.
// Inside an event the loop pattern repeats; between events the flip-flop holds.
std::vector<double> testProgramToggles(double seconds) {
    std::vector<double> out;
    bool high = false;
    for (double base = 0; base < seconds; base += kCycle) {
        for (const Ev& ev : kEvents) {
            const Pat& p = kPats[ev.pat];
            const double t0 = base + ev.t0, t1 = std::min(base + double(ev.t1), seconds);
            if (high && t0 < t1) {             // every pattern starts from the low state
                out.push_back(t0);
                high = false;
            }
            for (double start = t0; start < t1; start += p.period)
                for (int i = 0; i < p.count; ++i) {
                    const double t = start + kEdges[p.first + i] * p.period;
                    if (t >= t1) break;
                    out.push_back(t);
                    high = !high;
                }
        }
    }
    return out;
}

// The two-level signal sampled at `rate`: each sample is the exact fraction of
// its interval the bit spent high, so edges keep sub-sample timing.
std::vector<float> renderBit(const std::vector<double>& tg, double seconds, int rate) {
    const size_t n = size_t(seconds * rate);
    std::vector<float> b(n + 1, 0.0f);
    for (size_t i = 0; i < tg.size(); i += 2) {
        if (tg[i] >= seconds) break;
        const double a = tg[i] * rate, e = std::min(i + 1 < tg.size() ? tg[i + 1] : seconds, seconds) * rate;
        const size_t ia = size_t(a), ie = std::min(size_t(e), n);
        if (ia == ie) {
            b[ia] += float(e - a);
            continue;
        }
        b[ia] += float(double(ia + 1) - a);
        std::fill(b.begin() + ia + 1, b.begin() + ie, 1.0f);
        b[ie] += float(e - double(ie));
    }
    b.resize(n);
    return b;
}

// Minimum-phase impulse response, `taps` long (a power of two), with the
// magnitude given by a {Hz, dB} table.  Outside the table the response falls at
// lowSlope / highSlope dB per octave, and it is forced to zero between 0.75 and
// 0.9 of `nyquistOut` so the result can be decimated.
template <size_t N>
std::vector<float> designFir(const float (&table)[N][2], int rate, int taps, double lowSlope, double highSlope, double nyquistOut) {
    const int n = 4 * taps;                    // design grid finer than the kept response
    std::vector<cd> spec(n);
    for (int i = 0; i <= n / 2; ++i) {
        const double f = std::max(double(i) * rate / n, 1.0);
        double db;
        if (f <= table[0][0]) {
            db = table[0][1] + lowSlope * std::log2(f / table[0][0]);
        } else if (f >= table[N - 1][0]) {
            db = table[N - 1][1] - highSlope * std::log2(f / table[N - 1][0]);
        } else {
            size_t j = 1;
            while (table[j][0] < f) ++j;
            const double u = std::log(f / table[j - 1][0]) / std::log(table[j][0] / table[j - 1][0]);
            db = table[j - 1][1] + u * (table[j][1] - table[j - 1][1]);
        }
        const double u = std::clamp((f - 0.75 * nyquistOut) / (0.15 * nyquistOut), 0.0, 1.0);
        const double mag = std::pow(10.0, db / 20.0) * 0.5 * (1.0 + std::cos(kPi * u));
        spec[i] = std::log(std::max(mag, 1e-6));
        if (i && i < n / 2) spec[n - i] = spec[i];
    }
    fft(spec, true);                           // real cepstrum
    for (int i = 1; i < n / 2; ++i) spec[i] *= 2.0;
    for (int i = n / 2 + 1; i < n; ++i) spec[i] = 0.0;
    fft(spec, false);
    for (cd& v : spec) v = std::exp(v);
    fft(spec, true);
    std::vector<float> h(taps);
    for (int i = 0; i < taps; ++i) {           // fade the tail so truncation does not ring
        const double u = double(i) / taps;
        h[i] = float(spec[i].real() * (u < 0.75 ? 1.0 : 0.5 * (1.0 + std::cos(kPi * (u - 0.75) * 4.0))));
    }
    return h;
}

// out[n] = sum_m h[m] * in[n*step - m], block by block in the frequency domain.
std::vector<float> convolve(const std::vector<float>& in, const std::vector<float>& h, int step) {
    size_t n = 1;
    while (n < 4 * h.size()) n <<= 1;
    const size_t hop = n - h.size() + 1;       // fresh input samples per block
    std::vector<cd> H(n), X(n);
    for (size_t i = 0; i < h.size(); ++i) H[i] = h[i];
    fft(H, false);
    std::vector<double> carry(n, 0.0);
    std::vector<float> out(in.size() / step);
    for (size_t pos = 0; pos < in.size(); pos += hop) {
        const size_t len = std::min(hop, in.size() - pos);
        for (size_t i = 0; i < n; ++i) X[i] = i < len ? in[pos + i] : 0.0f;
        fft(X, false);
        for (size_t i = 0; i < n; ++i) X[i] *= H[i];
        fft(X, true);
        for (size_t i = 0; i < n; ++i) carry[i] += X[i].real();
        for (size_t i = (step - pos % step) % step; i < len; i += step)
            if ((pos + i) / step < out.size()) out[(pos + i) / step] = float(carry[i]);
        std::move(carry.begin() + hop, carry.end(), carry.begin());
        std::fill(carry.end() - hop, carry.end(), 0.0);
    }
    return out;
}

// ---------------------------------------------------------------------------
// Music.  A note is what it would be on the real machine: a loop whose pass time
// is the note's period.  Everything that colours it is taken from the recording:
//
//  * what the bit does inside a pass is the start of one of the test program's
//    own loops (kPats), kept at its real speed, so the buzz and its resonances
//    stay put while the pitch moves; machines take turns at the four busiest;
//  * the bit works for the first half of each pass and holds for the rest, as
//    the test's loops do between bursts;
//  * a note opens with a few milliseconds of the test's between-loop code, the
//    scrabble heard wherever the recording changes loop;
//  * pitch cannot slide.  A loop gets longer or shorter by whole trips round its
//    inner code, so pitch moves in steps of kQuantum of pass time with the bit
//    held for a moment at each change.  The recording's beep does exactly this:
//    6.374 ms passes for 75 ms, a 10 ms hold, then 6.542 ms passes.  Every held
//    note starts one such step sharp; a note asked to glide walks home in steps;
//  * machines are not in step: each has its own clock error, its own habitual
//    lag, and starts and stops every note a few milliseconds off the beat.
// ---------------------------------------------------------------------------

constexpr double kQuantum = 6.542e-3 - 6.374e-3;  // beep: pass-time difference between its two stretches
constexpr double kAttack = 0.075;                // beep: length of the sharp stretch
constexpr double kDip = 0.010;                   // beep: hold between the two stretches
constexpr double kSetup = 0.012;                 // between-loop code run before a note
constexpr double kWork = 0.5;                    // share of each pass the bit is busy
constexpr double kMachineLag = 0.006;            // how far a machine habitually runs early or late
constexpr double kNoteLag = 0.008;               // further spread on each note's start and on its end
constexpr double kClockError = 5e-4;             // spread of machine clock rates

using Spans = std::vector<std::pair<double, double>>;   // stretches with the bit high

std::vector<int> patsWithPeriod(double lo, double hi) {
    std::vector<int> out;
    for (int i = 0; i < int(std::size(kPats)); ++i)
        if (kPats[i].period >= lo && kPats[i].period < hi) out.push_back(i);
    return out;
}

// The `keep` patterns that flip the bit most often: the brightest, buzziest loops.
std::vector<int> busiest(std::vector<int> pats, size_t keep) {
    std::sort(pats.begin(), pats.end(), [](int x, int y) { return kPats[x].count / kPats[x].period > kPats[y].count / kPats[y].period; });
    pats.resize(std::min(keep, pats.size()));
    return pats;
}

// The high stretches of pattern `p`, repeated end to end, that fall in
// [from, from + len), moved so that `from` lands on `at`.
void excerpt(Spans& out, const Pat& p, double from, double len, double at) {
    for (double base = std::floor(from / p.period) * p.period; base < from + len; base += p.period)
        for (int i = 0; i + 1 < p.count; i += 2) {
            const double a = std::max(base + kEdges[p.first + i] * p.period, from);
            const double b = std::min(base + kEdges[p.first + i + 1] * p.period, from + len);
            if (a < b) out.emplace_back(at + a - from, at + b - from);
        }
}

// Toggle instants of one machine's bit while it plays `notes`.
std::vector<double> noteToggles(const std::vector<Note>& notes, int machine) {
    static const std::vector<int> loops = busiest(patsWithPeriod(0.012, 0.04), 4), setups = patsWithPeriod(0.05, 1.0);
    const Pat& loop = kPats[loops[size_t(machine) % loops.size()]];
    std::mt19937 rng(6000 + machine);
    std::uniform_real_distribution<double> unit(0.0, 1.0);
    const double clock = 1.0 + kClockError * (2.0 * unit(rng) - 1.0);
    const double lag = kMachineLag * (2.0 * unit(rng) - 1.0);

    Spans high;
    double busyUntil = 0;                      // a machine finishes one note before it starts the next
    for (const Note& n : notes) {
        const double end = std::max(n.start + 0.5 * n.duration, n.start + n.duration + lag + kNoteLag * (2.0 * unit(rng) - 1.0));
        double t = std::max({0.0, busyUntil, n.start + lag + kNoteLag * (2.0 * unit(rng) - 1.0)});
        busyUntil = end;
        const Pat& setup = kPats[setups[size_t(rng()) % setups.size()]];
        const double setupLen = std::min(kSetup, 0.25 * n.duration);
        excerpt(high, setup, unit(rng) * (setup.period - kSetup), setupLen, t);
        t += setupLen;

        // Pass time now is home + sign * left * kQuantum; `left` counts down as the note walks home.
        const double home = 1.0 / (n.hz * clock);
        const double sign = n.glide < 0 ? 1.0 : -1.0;
        int left = n.glide != 0 ? std::max(1, int(std::lround(std::fabs(home * (1.0 - std::pow(2.0, -n.glide / 12.0))) / kQuantum)))
                                : n.duration > 2 * (kAttack + kDip) ? 1 : 0;
        if (sign < 0) left = std::min(left, int(0.5 * home / kQuantum));
        const double stretch = left ? std::min(std::max(0.03, kAttack / left), 0.5 * n.duration / left) : 0.0;
        double since = t;
        while (t < end - 1e-9) {
            if (left && t - since >= stretch) {
                --left;
                t += kDip;
                since = t;
                continue;
            }
            const double pass = home + sign * left * kQuantum;
            if (n.pulseWidth > 0) high.emplace_back(t, t + std::min(n.pulseWidth * n.hz * pass, 0.5 * pass));
            else excerpt(high, loop, 0.0, kWork * pass, t);
            t += pass;
        }
    }
    std::sort(high.begin(), high.end());
    std::vector<double> out;
    for (const auto& [a, b] : high) {
        if (!out.empty() && a <= out.back()) out.back() = std::max(out.back(), b);   // overlapping notes share the bit
        else out.insert(out.end(), {a, b});
    }
    return out;
}

// The room.  Machine 0 (the lead) stands in front of the listener; the others are
// further back and fan out left and right in turn.  A machine off to one side is
// quieter and up to kEarDelay later in the far ear.
constexpr double kLead = 0.85, kBackRow = 0.36;  // a square wave against twelve loops: seated so the lead matches the back row
constexpr double kEarDelay = 0.0004;

struct Seat { float left, right; size_t delayLeft, delayRight; };

Seat seat(int machine, int machines) {
    if (machine == 0) return {float(kLead * 0.7071), float(kLead * 0.7071), 0, 0};
    const double side = (machine % 2 ? 1.0 : -1.0) * double((machine + 1) / 2) / double(std::max(1, machines / 2));
    const double angle = (side + 1.0) * kPi / 4.0;
    const size_t delay = size_t(std::fabs(side) * kEarDelay * kBitRate);
    return {float(kBackRow * std::cos(angle)), float(kBackRow * std::sin(angle)), side > 0 ? delay : 0, side > 0 ? 0 : delay};
}

std::vector<float> channelResponse() {
    return designFir(kChan, kBitRate, kChanTaps, 12.0, kChanTopSlope, kRate / 2.0);
}

std::vector<float> throughSpeaker(const std::vector<float>& bit) {
    static const std::vector<float> chan = channelResponse();
    return convolve(bit, chan, kOversample);
}

void addRoomNoise(std::vector<float>& out, unsigned seed) {
    // kNoise is a power spectral density; white noise of variance 1 has PSD 2/rate.
    static const std::vector<float> hn = designFir(kNoise, kRate, kNoiseTaps, 0.0, 0.0, kRate / 2.0);
    const float g = float(std::sqrt(kRate / 2.0));
    std::mt19937 rng(seed);
    std::normal_distribution<float> gauss;
    std::vector<float> white(out.size());
    for (float& v : white) v = gauss(rng) * g;
    const std::vector<float> bed = convolve(white, hn, 1);
    for (size_t i = 0; i < out.size(); ++i) out[i] += bed[i];
}

}  // namespace detail

double testProgramPeriod() { return kCycle; }

double midiToHz(double note) { return 440.0 * std::pow(2.0, (note - 69.0) / 12.0); }

Audio renderTestProgram(double seconds, const Options& options) {
    Audio audio;
    if (!(seconds > 0)) return audio;
    audio.left = detail::throughSpeaker(detail::renderBit(detail::testProgramToggles(seconds), seconds, detail::kBitRate));
    if (options.roomNoise) detail::addRoomNoise(audio.left, 6);
    return audio;
}

Audio renderNotes(const std::vector<Note>& notes, const Options& options) {
    Audio audio;
    if (notes.empty()) return audio;
    int machines = 0;
    double seconds = 0;
    for (const Note& n : notes) {
        machines = std::max(machines, n.machine + 1);
        seconds = std::max(seconds, n.start + n.duration + 0.3);
    }
    const size_t len = size_t(seconds * detail::kBitRate);
    std::vector<float> left(len, 0.0f), right(len, 0.0f);
    for (int m = 0; m < machines; ++m) {
        std::vector<Note> mine;
        std::copy_if(notes.begin(), notes.end(), std::back_inserter(mine), [m](const Note& n) { return n.machine == m; });
        std::stable_sort(mine.begin(), mine.end(), [](const Note& a, const Note& b) { return a.start < b.start; });
        const std::vector<float> one = detail::renderBit(detail::noteToggles(mine, m), seconds, detail::kBitRate);
        const detail::Seat s = detail::seat(m, machines);
        for (size_t i = s.delayLeft; i < len; ++i) left[i] += s.left * one[i - s.delayLeft];
        for (size_t i = s.delayRight; i < len; ++i) right[i] += s.right * one[i - s.delayRight];
    }
    audio.left = detail::throughSpeaker(left);
    audio.right = detail::throughSpeaker(right);
    float top = 1e-9f;                         // pulse shapes set the balance, not the absolute level
    for (const std::vector<float>* c : {&audio.left, &audio.right})
        for (float v : *c) top = std::max(top, std::fabs(v));
    for (std::vector<float>* c : {&audio.left, &audio.right})
        for (float& v : *c) v *= 0.7f / top;
    if (options.roomNoise) {
        detail::addRoomNoise(audio.left, 6);
        detail::addRoomNoise(audio.right, 7);
    }
    return audio;
}

std::vector<Note> readNotes(const std::string& path) {
    std::vector<Note> notes;
    FILE* f = std::fopen(path.c_str(), "r");
    if (!f) return notes;
    char line[256];
    while (std::fgets(line, sizeof line, f)) {
        double start, duration, midi, us, glide = 0;
        int machine = 0;
        if (std::sscanf(line, "%lf %lf %lf %lf %d %lf", &start, &duration, &midi, &us, &machine, &glide) >= 4)
            notes.push_back({start, duration, midiToHz(midi), us * 1e-6, machine, glide});
    }
    std::fclose(f);
    return notes;
}

bool writeWav(const std::string& path, const Audio& audio) {
    FILE* f = std::fopen(path.c_str(), "wb");
    if (!f) return false;
    const uint16_t pcm = 1, channels = audio.right.empty() ? 1 : 2, align = uint16_t(2 * channels), bits = 16;
    const uint32_t bytes = uint32_t(audio.left.size() * align), rate = kSampleRate, byteRate = kSampleRate * align, riff = 36 + bytes, fmtLen = 16;
    std::fwrite("RIFF", 1, 4, f); std::fwrite(&riff, 4, 1, f); std::fwrite("WAVEfmt ", 1, 8, f);
    std::fwrite(&fmtLen, 4, 1, f); std::fwrite(&pcm, 2, 1, f); std::fwrite(&channels, 2, 1, f);
    std::fwrite(&rate, 4, 1, f); std::fwrite(&byteRate, 4, 1, f); std::fwrite(&align, 2, 1, f);
    std::fwrite(&bits, 2, 1, f); std::fwrite("data", 1, 4, f); std::fwrite(&bytes, 4, 1, f);
    const auto put = [f](float v) {
        const int16_t s = int16_t(std::lround(std::clamp(v, -1.0f, 1.0f) * 32767.0f));
        std::fwrite(&s, 2, 1, f);
    };
    for (size_t i = 0; i < audio.left.size(); ++i) {
        put(audio.left[i]);
        if (channels == 2) put(audio.right[i]);
    }
    return std::fclose(f) == 0;
}

}  // namespace besm6
