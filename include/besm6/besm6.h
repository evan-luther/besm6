// besm6: the sound of the BESM-6 console loudspeaker.
//
// The BESM-6 (USSR, 1968-1987) has no sound hardware.  A loudspeaker on the
// engineer's console is fed, through a small amplifier, from a wire clipped onto
// one flip-flop of a CPU register.  What you hear is that single bit while a
// program runs: every loop becomes a pitch (how often it comes round) with a
// timbre (where inside the loop the bit flips).
//
// This library models exactly that chain and nothing else:
//
//   loops of bit flips -> two-level signal -> amplifier, cone and room -> audio
//
// The loops, the speaker response and the room noise were measured from a
// recording of machine no. 345 running a test program; see README.md.
//
// Two things can be rendered:
//
//   renderTestProgram   the test program heard in that recording, on one machine;
//   renderNotes         music, each note being a loop of the right length on one
//                       of any number of machines standing in a room.
//
// Output is 48 kHz floating point in [-1, 1]; writeWav stores it as 16-bit PCM.
#pragma once

#include <string>
#include <vector>

namespace besm6 {

inline constexpr int kSampleRate = 48000;

// One note for one machine.
struct Note {
    double start = 0;        // seconds
    double duration = 0;     // seconds
    double hz = 0;           // pitch; see midiToHz
    // 0: the machine plays the note with one of the test program's own loops (a
    // buzzing voice).  > 0: one plain pulse this many seconds long per period
    // instead; half the period or more gives a square wave, the recording's beep.
    double pulseWidth = 0;
    // Which computer plays it, from 0.  Machine 0 stands in front of the listener;
    // the rest are further back and fan out left and right.  Notes that overlap
    // on one machine share its bit, so give simultaneous notes different machines.
    int machine = 0;
    // Semitones off pitch at the start of the note.  A loop can only change length
    // by whole trips round its inner code, so the note walks home in steps.
    double glide = 0;
};

// Mono if `right` is empty, otherwise stereo with channels of equal length.
struct Audio {
    std::vector<float> left, right;
};

struct Options {
    bool roomNoise = false;  // add the machine-hall noise measured between the tones
};

// Length in seconds of one pass of the recorded test program (it repeats).
double testProgramPeriod();

// The recorded test program, at the level of the recording.  Mono.
Audio renderTestProgram(double seconds, const Options& options = {});

// Music.  Stereo, scaled to a peak of 0.7, ending 0.3 s after the last note.
// Empty input gives empty audio.
Audio renderNotes(const std::vector<Note>& notes, const Options& options = {});

double midiToHz(double note);

// Reads a note list: one note per line as
//   start_seconds duration_seconds midi_note pulse_width_microseconds [machine [glide_semitones]]
// Other lines (such as '#' comments) are skipped.  Empty if the file cannot be read.
std::vector<Note> readNotes(const std::string& path);

// 16-bit PCM WAV.  False if the file cannot be written.
bool writeWav(const std::string& path, const Audio& audio);

}  // namespace besm6
