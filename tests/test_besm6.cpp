// Tests for the besm6 library.  No framework: each check aborts with its line on failure.

#include <algorithm>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <vector>

#include "besm6/besm6.h"
#include "internal.h"
#include "score.h"

namespace {

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            std::fprintf(stderr, "%s:%d: CHECK(%s) failed\n", __FILE__, __LINE__, #condition); \
            std::exit(1); \
        } \
    } while (false)

using namespace besm6;
using namespace besm6::detail;

bool validBit(const std::vector<double>& toggles) {
    return toggles.size() % 2 == 0 && std::is_sorted(toggles.begin(), toggles.end()) &&
           std::adjacent_find(toggles.begin(), toggles.end()) == toggles.end();
}

// Level of `x` at `hz`, by projection onto a sine and cosine.
double levelAt(const std::vector<float>& x, size_t from, size_t count, double hz) {
    std::complex<double> sum = 0;
    for (size_t i = 0; i < count; ++i)
        sum += double(x[from + i]) * std::polar(1.0, -2 * 3.14159265358979323846 * hz * double(i) / kSampleRate);
    return std::abs(sum) / double(count);
}

void bitRendering() {
    // A bit high for exactly 1/3 of every 1 ms must integrate to 1/3, edges off the sample grid.
    std::vector<double> tg;
    for (int i = 0; i < 1000; ++i) {
        tg.push_back(i * 1e-3 + 1.234e-4);
        tg.push_back(i * 1e-3 + 1.234e-4 + 1e-3 / 3);
    }
    const std::vector<float> b = renderBit(tg, 1.0, kBitRate);
    double mean = 0;
    for (float v : b) {
        CHECK(v >= 0.0f && v <= 1.0f + 1e-6f);
        mean += v;
    }
    CHECK(std::fabs(mean / double(b.size()) - 1.0 / 3) < 1e-6);
    // Toggles past the end are ignored rather than written out of bounds.
    CHECK(renderBit({0.5, 3.0, 4.0, 5.0}, 1.0, 1000).size() == 1000);
}

void channel() {
    // The speaker filter must reproduce its table: probe the first measured point with a sine.
    const std::vector<float> h = channelResponse();
    std::complex<double> r = 0;
    for (size_t m = 0; m < h.size(); ++m)
        r += double(h[m]) * std::polar(1.0, -2 * 3.14159265358979323846 * kChan[0][0] * double(m) / kBitRate);
    CHECK(std::fabs(20 * std::log10(std::abs(r)) - kChan[0][1]) < 0.5);
}

void convolution() {
    // The fast convolution must agree with the definition.
    std::vector<float> x(50000), k(300);
    std::mt19937 rng(1);
    std::uniform_real_distribution<float> u(-1.0f, 1.0f);
    for (float& v : x) v = u(rng);
    for (float& v : k) v = u(rng);
    const std::vector<float> y = convolve(x, k, 4);
    CHECK(y.size() == x.size() / 4);
    for (size_t n : {size_t(0), size_t(77), size_t(5000), size_t(12499)}) {
        double want = 0;
        for (size_t m = 0; m < k.size() && m <= 4 * n; ++m) want += double(k[m]) * x[4 * n - m];
        CHECK(std::fabs(y[n] - want) < 1e-3);
    }
}

void testProgram() {
    CHECK(validBit(testProgramToggles(2 * kCycle)));
    CHECK(testProgramPeriod() == kCycle);

    const Audio a = renderTestProgram(1.0);
    CHECK(a.right.empty() && a.left.size() == size_t(kSampleRate));
    CHECK(a.left == renderTestProgram(1.0).left);                       // deterministic
    // The first 0.6 s of the recording is a 26.79 ms loop: its 4th harmonic (149 Hz) is one of
    // the two strongest lines there, far above a frequency between harmonics.
    const double f0 = 1.0 / kPats[0].period;
    CHECK(levelAt(a.left, 4800, 24000, 4 * f0) > 8 * levelAt(a.left, 4800, 24000, 4.5 * f0));
    CHECK(renderTestProgram(0).left.empty());
    // Room noise is added, not substituted.
    Options noisy;
    noisy.roomNoise = true;
    CHECK(renderTestProgram(1.0, noisy).left != a.left);
}

void notes() {
    // A valid two-level signal on every machine, whatever the mix of voices and overlaps.
    for (int machine = 0; machine < 13; ++machine)
        CHECK(validBit(noteToggles({{0.0, 1.0, 200.0, 0.0, machine, 0.0}, {0.5, 1.0, 310.0, 1e-3, machine, 2.0}}, machine)));

    // A held 200 Hz loop note makes about 200 passes a second: count the idle halves.
    const std::vector<double> one = noteToggles({{0.0, 2.0, 200.0, 0.0, 3, 0.0}}, 3);
    int passes = 0;
    for (size_t i = 2; i < one.size(); i += 2)
        if (one[i] > 0.5 && one[i] < 1.5 && one[i] - one[i - 1] > 0.4 / 200.0) ++passes;
    CHECK(std::abs(passes - 200) <= 2);

    // The public renderer: stereo, peak 0.7, lasting 0.3 s past the last note, and on pitch.
    const Audio a = renderNotes({{0.0, 1.0, 220.0, 1.0, 0, 0.0}});
    CHECK(a.left.size() == a.right.size() && a.left.size() == size_t(1.3 * kSampleRate));
    float peak = 0;
    for (float v : a.left) peak = std::max(peak, std::fabs(v));
    for (float v : a.right) peak = std::max(peak, std::fabs(v));
    CHECK(std::fabs(peak - 0.7f) < 1e-3f);
    CHECK(levelAt(a.left, 24000, 19200, 220.0) > 10 * levelAt(a.left, 24000, 19200, 233.0));

    // Pitch moves in steps of loop length: a note with a glide starts sharp and ends on pitch.
    const Audio g = renderNotes({{0.0, 1.0, 220.0, 1.0, 0, 3.0}});
    CHECK(levelAt(g.left, 1200, 1440, 220.0 * std::pow(2.0, 3.0 / 12)) > 2 * levelAt(g.left, 1200, 1440, 220.0));
    CHECK(levelAt(g.left, 24000, 19200, 220.0) > 10 * levelAt(g.left, 24000, 19200, 233.0));

    // A machine to one side is louder in the near ear.
    const Audio side = renderNotes({{0.0, 0.5, 220.0, 1.0, 0, 0.0}, {0.0, 0.5, 330.0, 1.0, 1, 0.0}, {0.0, 0.5, 440.0, 1.0, 2, 0.0}});
    CHECK(levelAt(side.right, 12000, 9600, 330.0) > 1.5 * levelAt(side.left, 12000, 9600, 330.0));
    CHECK(levelAt(side.left, 12000, 9600, 440.0) > 1.5 * levelAt(side.right, 12000, 9600, 440.0));

    CHECK(renderNotes({}).left.empty());
}

void files() {
    const std::string dir = std::getenv("TMPDIR") ? std::getenv("TMPDIR") : "/tmp";
    const std::string notesPath = dir + "/besm6_test_notes.txt", wavPath = dir + "/besm6_test.wav";
    FILE* f = std::fopen(notesPath.c_str(), "w");
    CHECK(f);
    std::fputs("# start duration midi width machine glide\n0.5 0.25 69 100\n1 2 57 0 3 -1.5\n", f);
    std::fclose(f);
    const std::vector<Note> read = readNotes(notesPath);
    CHECK(read.size() == 2);
    CHECK(read[0].start == 0.5 && read[0].duration == 0.25 && std::fabs(read[0].hz - 440.0) < 1e-9);
    CHECK(std::fabs(read[0].pulseWidth - 100e-6) < 1e-12 && read[0].machine == 0 && read[0].glide == 0);
    CHECK(std::fabs(read[1].hz - 220.0) < 1e-9 && read[1].pulseWidth == 0 && read[1].machine == 3 && read[1].glide == -1.5);
    CHECK(readNotes(dir + "/besm6_no_such_file.txt").empty());

    Audio audio;
    audio.left = {0.0f, 0.5f, -0.5f};
    audio.right = {1.0f, -1.0f, 2.0f};                                  // 2.0 must clip, not wrap
    CHECK(writeWav(wavPath, audio));
    f = std::fopen(wavPath.c_str(), "rb");
    CHECK(f);
    unsigned char bytes[64];
    CHECK(std::fread(bytes, 1, sizeof bytes, f) == 44 + 12);
    std::fclose(f);
    CHECK(bytes[22] == 2 && bytes[34] == 16);                           // stereo, 16 bit
    const auto sample = [&bytes](int i) { return int(int16_t(bytes[44 + 2 * i] | bytes[45 + 2 * i] << 8)); };
    CHECK(sample(0) == 0 && sample(1) == 32767 && sample(2) == 16384 && sample(3) == -32767 && sample(5) == 32767);
    CHECK(!writeWav(dir + "/no/such/dir/x.wav", audio));
    std::remove(notesPath.c_str());
    std::remove(wavPath.c_str());
}

}  // namespace

int main() {
    bitRendering();
    channel();
    convolution();
    testProgram();
    notes();
    files();
    std::puts("all tests passed");
    return 0;
}
