# besm6

The sound of the BESM-6 console loudspeaker, as a small C++17 library with no dependencies.

The [BESM-6](https://en.wikipedia.org/wiki/BESM-6) was a Soviet transistor mainframe built from 1968 to 1987. It has no sound hardware. A loudspeaker on the engineer's console was fed, through a small amplifier, from a wire clipped onto one bit of a CPU register, moved by hand to whichever bit the programmer wanted to listen to. Serge Vakulenko, co-author of the SIMH BESM-6 simulator, [describes it](https://vak.dreamwidth.org/1005226.html): it let you tell by ear what a program or the operating system was doing.

So the sound is one bit. Every loop a program runs becomes a pitch (how often the loop comes round) with a timbre (where inside the loop the bit flips). This library models that chain and nothing else:

```
loops of bit flips  ->  two-level signal  ->  amplifier, cone and room  ->  audio
```

It renders two things:

- **The test program** heard in a [26-second recording](https://www.youtube.com/watch?v=pOdrYOrZTFM) of machine no. 345, the last working BESM-6, running a test with no operating system.
- **Music**, where each note is a loop of the right length on one of any number of machines standing in a room.

## Build

```
cmake -S . -B build
cmake --build build
ctest --test-dir build
```

This builds the static library `besm6`, the command line tool `build/besm6_synth` and the tests. Tested on macOS with Apple Clang; nothing in it is platform-specific, but it has not been built elsewhere.

## Command line

```
build/besm6_synth out.wav                 # two passes (16 s) of the recorded test program
build/besm6_synth out.wav 60              # a minute of it
build/besm6_synth bach.wav --notes examples/bach_prelude.txt
```

`--room-noise` adds the machine-hall noise measured between the tones of the recording. Output is a 48 kHz, 16-bit WAV: mono for the test program, stereo for music.

## Library

```cpp
#include "besm6/besm6.h"

int main() {
    std::vector<besm6::Note> notes;
    // start, duration, pitch, pulse width, machine, glide
    notes.push_back({0.0, 1.0, besm6::midiToHz(57), 0.0, 1, 0.0});   // machine 1 holds an A with its program loop
    notes.push_back({0.0, 0.5, besm6::midiToHz(69), 1.0, 0, 0.0});   // machine 0 plays a square wave above it,
    notes.push_back({0.5, 0.5, besm6::midiToHz(72), 1.0, 0, 3.0});   // then walks down into the next note
    besm6::writeWav("out.wav", besm6::renderNotes(notes));
}
```

With CMake, `add_subdirectory(besm6)` and link `besm6::besm6`. The whole API is in [`include/besm6/besm6.h`](include/besm6/besm6.h).

### Note lists

`besm6::readNotes` and `--notes` take a text file with one note per line:

```
start_seconds duration_seconds midi_note pulse_width_microseconds [machine [glide_semitones]]
```

Lines that do not parse, such as `#` comments, are skipped. [`examples/bach_prelude.txt`](examples/bach_prelude.txt) is a short example for three machines. `tools/mid2notes.py` makes a note list from a MIDI file and gives every note a machine to itself.

## Where the sound comes from

Everything is measured from the recording by `tools/analyze.py` and stored in [`src/score.h`](src/score.h).

**The test program.** It repeats every 8.035 s and is a chain of loops, each with a fixed period:

| Stretch (s into a pass) | Loop period | Pitch |
|---|---|---|
| 0.00–0.67 | 26.79 ms | 37.3 Hz buzz |
| beep, first 75 ms | 6.37 ms | 157 Hz |
| beep, remaining 180 ms | 6.54 ms | 153 Hz |
| bursts between beeps | 18.43 ms | 54.3 Hz |
| 6.10–6.47 | 15.02 → 15.27 → 15.02 ms | 66.6 → 65.5 → 66.6 Hz |
| 6.67–7.70 | 34.26 ms | 29.2 Hz |
| 7.89–8.03 | 32.30 ms | 31.0 Hz |

The beep is a near-square wave (even harmonics about 17 dB below odd), which is what a single flip-flop gives. Taking it as a full-swing square wave calibrates the response of amplifier, cone, room and camera; the loops then refine that response between the beep's harmonics.

**Music.** A note is a loop whose pass time is the note's period, coloured only by things the recording does:

- Inside each pass the bit does what one of the test program's own loops does, at its real speed, so the buzz and its resonances stay put while the pitch moves. `pulseWidth > 0` plays a plain pulse instead; at half the period that is the recording's beep.
- The bit works for the first half of each pass and holds for the rest.
- A note opens with 12 ms of the code the test runs between loops.
- Pitch cannot slide. A loop changes length by whole trips round its inner code, so pitch moves in steps of 0.168 ms of pass time, with a 10 ms hold at each change. That is the beep's own step from 157 to 153 Hz. Every held note starts one step sharp; a note with a `glide` walks home in steps.
- Machines are not in step: each has its own clock error (up to 0.05 %), habitual lag (up to 6 ms) and a further 8 ms of spread on every note's start and end. These three amounts are choices, not measurements.
- Machine 0 stands in front of the listener; the others fan out left and right behind it.

## What it is not

- **Not the real bit pattern.** The test program and the bit that was tapped are unknown. Each loop's period is measured, but the flips inside it are fitted to the recorded harmonic levels only, so they are spectrally equivalent to the real ones, not identical. Individual loops fit to within 3–7 dB.
- **Not an emulator.** No BESM-6 code runs here.
- **Silent above 7.4 kHz.** The recording carries nothing above that, so whatever the bit does up there is cut rather than invented.
- **About 0.5 s of each pass has no steady loop** and is played back as one-shot fitted patterns.

With room noise on, the rendered test program is 5.2 dB RMS from the recording in band levels over time; the recording's own three passes differ from each other by 4–5 dB.

The recording also contains short gliding tones around 250–540 Hz. They fall at different points in each pass and the loop underneath carries on at full level while they sound, so they are a separate source in the room, not the loudspeaker bit, and are left out.

## Tools

Python 3 scripts in `tools/`; none are needed to use the library.

| Script | Does | Needs |
|---|---|---|
| `analyze.py` | Regenerates `src/score.h` from the recording, and scores a render against it | numpy, scipy |
| `mid2notes.py` | MIDI file to note list, one machine per note | nothing |
| `make_animation.py` | Note list to a self-contained HTML lamp-tape animation | nothing |
| `render_video.py` | The same animation as an MP4 | Pillow, ffmpeg |
| `render_spectra.py` | An MP4 of scrolling spectrograms, one per machine | numpy, scipy, Pillow, ffmpeg, the built `besm6_synth` |
| `render_scopes.py` | An MP4 of oscilloscope traces, one per machine | the same |

The recording itself is not in this repository. To fetch it for `analyze.py`:

```
yt-dlp -x --audio-format wav -o ref.wav https://www.youtube.com/watch?v=pOdrYOrZTFM
```

## License

MIT. See [LICENSE](LICENSE).
