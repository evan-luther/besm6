// Pieces of the engine exposed to the tests only.  Not part of the API.
#pragma once

#include <vector>

#include "besm6/besm6.h"

namespace besm6::detail {

inline constexpr int kBitRate = 4 * kSampleRate;   // the two-level signal is rendered at 192 kHz

// Toggle instants (seconds, ascending) of the tapped bit: the recorded test program...
std::vector<double> testProgramToggles(double seconds);
// ...and one machine playing its notes (sorted by start).
std::vector<double> noteToggles(const std::vector<Note>& notes, int machine);

// The bit sampled at `rate`: each sample is the fraction of its interval spent high.
std::vector<float> renderBit(const std::vector<double>& toggles, double seconds, int rate);

// out[n] = sum_m h[m] * in[n*step - m]
std::vector<float> convolve(const std::vector<float>& in, const std::vector<float>& h, int step);

// Impulse response of amplifier, cone and room at kBitRate.
std::vector<float> channelResponse();

}  // namespace besm6::detail
