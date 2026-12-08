// Command line front end for the besm6 library.
//
//   besm6_synth out.wav [seconds]          the recorded test program (default: two passes)
//   besm6_synth out.wav --notes song.txt   a note list (format: besm6::readNotes)
//   --room-noise                           add the machine-hall noise

#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "besm6/besm6.h"

int main(int argc, char** argv) {
    const char* path = nullptr;
    const char* notesPath = nullptr;
    double seconds = 2 * besm6::testProgramPeriod();
    besm6::Options options;
    int positional = 0;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--room-noise")) options.roomNoise = true;
        else if (!std::strcmp(argv[i], "--notes") && i + 1 < argc) notesPath = argv[++i];
        else if (positional++ == 0) path = argv[i];
        else seconds = std::atof(argv[i]);
    }
    if (!path || !(seconds > 0)) {
        std::fprintf(stderr, "usage: %s out.wav [seconds] [--notes file] [--room-noise]\n", argv[0]);
        return 2;
    }
    besm6::Audio audio;
    if (notesPath) {
        audio = besm6::renderNotes(besm6::readNotes(notesPath), options);
        if (audio.left.empty()) {
            std::fprintf(stderr, "%s: no notes\n", notesPath);
            return 1;
        }
    } else {
        audio = besm6::renderTestProgram(seconds, options);
    }
    if (!besm6::writeWav(path, audio)) {
        std::perror(path);
        return 1;
    }
    return 0;
}
