# ![FretScope — Learn the solo you keep rewinding.](docs/fretscope.svg)

**FretScope turns a recording into editable guitar tab.** Pick a passage, slow it down and follow each note on a live fretboard. Loop the tricky bars, compare your tab with the isolated guitar, then play along with the backing track.

Runs locally on Linux or Ubuntu under WSL. Start with the included C minor study, or import an MP3, WAV or FLAC.

## Start here

1. Clone the repository and open it in your terminal.

   ```bash
   git clone https://github.com/kumdorobot/fretscope.git
   cd fretscope
   ```

2. In Ubuntu on WSL, install FFmpeg if needed. Use Python 3.12 with uv, or Python 3.12 with the venv module. The uv route can fetch Python automatically.

   ```bash
   sudo apt update
   sudo apt install -y ffmpeg
   uv --version
   ```

   If you need uv, follow the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/). For a system Python 3.12 installation without uv, install the matching python3-venv package.

3. Run `bash start.sh` and open [FretScope](http://127.0.0.1:8765) in your browser. On WSL, `bash start.sh --open` opens your Windows browser automatically. Keep the terminal open. Stop the server with Ctrl+C.

   You can also double-click **FretScope.cmd** from a Windows drive with Ubuntu as the default WSL distribution.

The first launch installs dependencies inside .venv without modifying system Python. Future launches reuse them. For faster installs and database access, clone into your WSL home directory and launch there with bash start.sh --open. If the machine has multiple WSL distributions, use the terminal method in the distribution where you installed FFmpeg.

## First five minutes

- Press Play on the demo. Drag Speed to **50%** for a 60 BPM practice tempo. Use + or − for five percentage points at a time, or focus the slider and press the arrow keys for one point. Browser pitch preservation is enabled.
- Loop bars 7–8 to practice string skips and the final resolution. The red line reads the audio clock. Switch between Original mix and Tab guide to hear the study with or without the metronome.
- Select **Edit notes**. Click a fret to change it or a string in an empty column to insert. The beat slot runs from 1 to 16 within the bar. Duration is counted in sixteenths. A new note can shorten a preceding sustain. Lead takes allow one note at a time. For stacked frets, see [Double stops and chords](#double-stops-and-chords).
- Use **Hear fret** to audition the base pitch. Set a technique and press Apply. A bend on fret 13 with two semitones targets fret 15. Slide in uses the previous note as its starting pitch. Hammer-ons and pull-offs change the guide attack. The guide is a synthesized reference.
- Undo and Redo work on note changes within the current session. Click the large title to rename a take. Use **Save** before leaving. Exports include your current edits even if you have not saved them yet.
- To compare the example with the algorithm, select **Select region**, keep its boundaries, clear the tempo field for automatic detection and choose **Create take**. The program creates a sibling take with the same source audio. Your existing saved take stays in the menu.

## How it works

FretScope defaults to one lead guitar line. Choose another part for double stops or chords. **Your audio stays on your computer.** Transcription uses no large language model or cloud API. Once the software and model weights are installed, you can work offline.

### Processing pipeline

With **Demucs guitar** as the input and **Hybrid** pitch detection, the recording follows this path.

```text
Recording
    ↓
Demucs (guitar separation)
    ↓
CREPE (pitch detection) + spectral analysis
    ↓
FretScope transcription engine
    ↓
Guitar fingering optimization
    ↓
Editable tablature
```

You can also transcribe the original mix with **Spectral** pitch detection, which works without any AI models.

### Local AI models

All three models are optional and run locally with PyTorch on a CPU or a CUDA-enabled NVIDIA GPU.

| Model | What it does |
| --- | --- |
| **Demucs** (`htdemucs_6s`) | Separates the recording into a guitar track (the stem) and a backing track. Some vocals or rhythm guitar can bleed into the stem. |
| **CREPE** (full model via `torchcrepe`) | Estimates one pitch every 10 milliseconds and reports how strongly the sound repeats at that frequency. |
| **Guitar-GAPS** | Detects simultaneous pitches and estimates when each note starts and stops. FretScope assigns strings and frets. |

For setup and detector options, see [Local pitch detection and guitar separation](#local-pitch-detection-and-guitar-separation).

### How FretScope handles a lead line

- **Pitch detection** — A fast Fourier transform (FFT) reveals the frequencies in the audio. FretScope checks their harmonic relationships to catch octave errors. Hybrid also weighs CREPE’s pitch estimate.
- **Note timing** — The engine maps attacks and sustains onto a 4/4 sixteenth-note grid. A dip and rebound in harmonic strength can reveal a second pick on the same fret.
- **Musical context** — Playable checks uncertain pitches against nearby notes and likely scales. It can compare the guitar stem with the mix to recover missed attacks.
- **Technique detection** — Changes in pitch and attack suggest bends, releases, slides, hammer-ons, pull-offs, vibrato and trills.
- **Fingering** — Dynamic programming compares string and fret choices across the phrase. Playing a note on a different string can save a hand shift several notes later.

Use **Review next** to check uncertain notes by ear.

## Fretboard view

Press **Fretboard** beside Follow to swap the waveform for a 21-fret neck. Press it again to hide the neck. Use **↗** to open a separate window, drag it to another display and press **Dock** to bring it back. If your browser blocks pop-ups the inline neck stays available. On a phone the neck scrolls horizontally to follow your hand.

- The top string is high e. Column 0 means an open string. Both the tab editor and the automatic fingering use frets 0–21.
- Bends can target a pitch above fret 21. For example, `21b23` means bend fret 21 up a whole step. The finger stays at 21 and the readout shows the target pitch. A trill needs two reachable frets.
- When opening an older take, FretScope moves notes above 21 to a higher string where possible and suggests a bend for pitches beyond the neck. Review those suggestions before saving. Opening a take leaves the saved version intact.
- Mint dots mark the root. Coral marks the current finger position. A ring shows a bend target without suggesting a second picked note. Amber marks a pitch outside the selected scale.
- Choose **Notes** or **Degrees** to see pitch names or scale degrees relative to the root. The live readout gives the pitch, string, fret and degree. The dots follow the written part, so they follow the same notes when you switch to backing playback.
- **Auto** compares the pitches in the whole take with the twelve natural minor scales. Each also fits its relative major, so treat the result as a suggestion. Choose the root and scale manually to explore another interpretation. For the included demo, pick E♭ and Major for the relative major, or C and Harmonic minor to see B natural as the seventh. Returning to Auto restores the natural minor suggestion.
- In the app, applying edits updates the analysis. Display choices are temporary and do not alter notes or audio. Standalone HTML exports include the same fretboard.

To update an existing checkout, stop the server, run `git pull --ff-only`, and restart. Refresh the browser if it still shows the previous controls.

## Your own music

Drop a local MP3, WAV or FLAC on the page. **Choose a passage** opens automatically. To pick another section of a song you already imported, click **Select region**.

1. Drag across the waveform in either direction, or type **Start** and **End**. For a 28-second solo, enter `2:01` and `2:29` (or `121` and `149`). Both formats accept fractions of a second, such as `2:01.451`. On a fresh import, typing a Start past the default first minute moves the suggested End forward. An End you set yourself stays put.
2. Drag either handle to refine that edge. With a handle focused, use the arrow keys for 0.1-second steps or Shift + arrow for whole seconds.
3. Click **Preview** to hear the passage or **Last 3 s** to check the ending for vocals. Both use the original recording. Choose **Input → Demucs guitar** for separation if installed, then **Create take** to transcribe the selection. To print the resulting tab, choose **Export → PDF tab**.

**Align to attacks** estimates sixteenth-note timing from the mix. If the pulse is clear it can move Start forward by less than one sixteenth. End stays fixed. The player shows the adjustment in milliseconds. Uncheck it for an exact cut. Leave a little space before the first note when using automatic timing. You still choose which beat starts bar 1.

The adjusted start is bar 1, beat 1. Leave the BPM field empty to estimate tempo, or supply the known BPM. A steady drum pulse helps. If the result has twice or half the expected tempo, enter the correct value and create another take.

Use **E3** for a typical lead and **C4** to reduce interference from bass and low chords. Use **E2** to include the whole standard-tuned neck. Preferred fret is a suggestion for the fingering algorithm. Use **Empty tab** for manual transcription. Import accepts up to 15 minutes and 350 MiB per file. A take spans up to three minutes. For longer solos, select multiple passages.

### Double stops and chords

In **Select region → Part**, choose **Lead + double stops** for up to two strings ringing at once or **Polyphonic guitar** for up to six. **Lead** keeps the existing single-note workflow. Creating a take leaves your previous takes and edits intact.

**To enter notes by hand**, select **Input → Empty tab** and choose a part. No model installation is needed. Click different strings in the same column to stack frets. A new attack shortens a sustain on that string. Other strings keep ringing. Each note has its own duration and technique. The fretboard and the tab guide follow all sounding notes.

**For automatic transcription**, stop FretScope and run the following once. Setup needs uv and Git. It reuses the optional PyTorch environment or creates it if needed, then installs the [inference library](https://github.com/xavriley/piano_transcription_inference) and verifies the [Guitar-GAPS weights](https://huggingface.co/xavriley/midi-transcription-models) (about 99 MB).

```bash
bash setup-guitar.sh
bash start.sh --open
```

1. Choose **Original mix** for a recording of one guitar. For a song with other instruments try **Demucs guitar** and listen to the stem. Separation can remove notes or retain a second guitarist.
2. Choose **Lowest pitch → E2** to include the low strings. The lead default of E3 excludes the bottom octave. Select your part and create a take.
3. Both multi-note parts use Guitar-GAPS automatically. **Playable** skips weaker attacks. **Original** includes more of them. When a shape cannot fit, FretScope keeps the stronger playable notes and flags the reduced shape for review.
4. Check amber notes, distortion and octaves by ear. The detector can miss a pitch, hear an overtone as a string or misjudge a sustain. It generates picked notes. Add bends, slides and other techniques in the editor.

Each model runs in a separate process and releases its GPU memory when that step finishes. Playback and editing do not load models. To force CPU inference, launch with `FRETSCOPE_DEVICE=cpu bash start.sh`.

### Choose a lead transcription mode

Under **Select region**, choose **Mode** independently of **Input** and **Pitch**. Both modes work with Spectral and Hybrid. No extra installation is needed.

- **Playable** is the default for new takes. It checks for a lower note under a loud overtone, reduces string skips during fast runs and looks for rapid alternation before suggesting a trill. It can leave gaps where the lead disappears into the backing. Quiet or unusual notes can be missed.
- **Original** runs the earlier transcription algorithm for comparison. It keeps more uncertain pitches and suggests bends for pitches above the 21st fret.

When several strings can play the same pitch, Playable favors keeping a run in one of the five pentatonic boxes. For example, with F and E♭ on high e at frets 13 and 11, you can play C on B at fret 13 and keep your hand in place. In a lower position, high e at fret 8 may be easier. Preferred fret helps choose between positions. Longer gaps make a shift easier, and notes outside the box can still be played.

For picked arpeggios, Playable looks for a small barre near your preferred fret. For example, you can hold D, G and B at fret 8 and pick the three notes of an E♭ major triad. When a melody rocks back and forth by a third, Playable also considers holding the two notes on adjacent strings. These suggestions use pitches already detected in the recording.

Playable also checks short, uncertain notes against the scales that fit the surrounding bars. It can move a note by one semitone when the likely scales agree and the audio supports that pitch. Clear chromatic notes, sustained notes, bends, releases and trills keep their pitches. When the evidence is too weak, the cell stays empty and later notes keep their timing.

Use **Review next** to audition amber underlines. A note labeled **Scale correction** is a suggestion. Apply to accept it or change the fret. You can fill any gap in Edit mode. The fretboard scale menu only controls the display. To use the new analysis on a saved recording, create another Playable take.

Short notes can fall across a sixteenth boundary and be hard to detect in either cell alone. Playable checks gaps for groups of harmonics that rise together at nearby boundaries. With **Demucs guitar**, it also compares the stem with the original mix to catch rising or falling runs where separation weakened some overtones. Recovered notes get amber underlines. Slow down the recording and compare both sources with the guide.

If a solo drops onto the low strings, try **Lowest pitch → E2 · full neck** with **Playable** and **Demucs guitar**. The default E3 cutoff excludes the entire bottom octave, including E♭3. In Full Neck, FretScope checks gaps for evenly spaced overtones that can reveal a distorted low note. It needs at least two consecutive sixteenths of evidence. Hybrid also checks CREPE. Recovered notes get an amber underline because rhythm guitar or bass can produce the same pattern. Compare with the stem before accepting them.

In Playable mode, a bend needs a rising pitch trace. A steady high E♭ on its own won’t produce a `21b23` marking. If a bend starts before the clip or the movement is obscured, you can add it by hand. A slide can also look like a bend, so check suggested techniques against the recording.

To compare modes, open a saved take, choose **Select region**, keep the same boundaries, tempo, preferred fret and pitch settings, and uncheck **Align to attacks**. Change **Mode** and choose **Create take**. The new take shows its mode next to the pitch detector. Your existing takes and edits stay intact.

The Lead detector estimates a single lead note at a time over a fixed 4/4 sixteenth-note grid. It cannot reliably resolve chords, triplets, tempo changes, or overlapping voices. Bends, vibrato, slides and legato are suggestions. Sustain dots indicate where an attack continues. When a likely bend is split into two attacks, delete the target attack, extend the first note and set its bend amount. The location of a fretted note on a recording is inherently ambiguous.

## Local pitch detection and guitar separation

The basic app works without a GPU. For Demucs and neural pitch detection, stop the server and run these commands. If you installed Demucs before CREPE was added, rerun setup once to upgrade the existing environment. You can reuse it for every song.

```bash
bash setup-stems.sh
bash start.sh --open
```

This optional setup needs uv. It installs Demucs, [torchcrepe](https://github.com/maxrmorrison/torchcrepe) and a matching PyTorch/torchaudio pair in a separate .stems environment. Allow several GB for packages and model weights. The first separation downloads the six-source model. Choose **Select region → Demucs guitar → Create take**. Then choose Guitar stem or Backing track in the audio menu. Demucs may take minutes on CPU. The guitar stem may contain rhythm guitar, leakage or missing notes.

For **Lead**, set **Input** and **Pitch** independently under **Select region**.

- **Auto** uses Hybrid on Demucs guitar when CREPE is installed. It uses Spectral for the original mix. If the neural worker fails, Auto shows a warning and returns a spectral take.
- **Hybrid** combines CREPE and spectral pitch evidence. It uses local CUDA when available and otherwise runs on CPU. The take shows the actual pitch device. Explicit Hybrid reports model errors so you can diagnose setup problems.
- **Spectral** runs the harmonic detector alone. Choose this for quick comparisons. Reanalyzing the same guitar take with unchanged limits reuses the stem.
- Amber underlines mark unstable pitches, conflicting estimates or high bends worth checking. **Review next** jumps into the note editor. Apply to accept or correct a note and remove its marker. Undo restores it. These are listening aids, not calibrated probabilities.

If you already installed Demucs in a WSL virtual environment, point the server at that executable instead of installing it again.

```bash
FRETSCOPE_DEMUCS="$HOME/path/to/venv/bin/demucs" bash start.sh --open
```

For a custom Python environment containing torchcrepe, set `FRETSCOPE_PITCH_PYTHON` to its Python executable. Demucs chooses an available device by default. To check CUDA with the optional install, run

```bash
.stems/bin/python -c "import torch; print(torch.cuda.is_available())"
```

If the GPU runs out of memory, start with `FRETSCOPE_DEVICE=cpu bash start.sh`. See the [Demucs model and command reference](https://github.com/facebookresearch/demucs#separating-tracks).

## Manage saved takes

Takes stay on this computer until you delete them. Restarting FretScope or updating the code keeps your takes. Use the wide dropdown for quick switching or **Manage takes** to browse the full list.

- Search by name and filter by recording, input or transcription mode. **Same recording** shows takes made from the same import, even after you rename them.
- Sort by creation order, name or passage length. Sorting also changes the dropdown order. Search and filters apply inside the manager.
- Choose **Open** to switch takes or **Delete** to permanently remove one after confirmation.
- To delete several takes, check their names or use **Select all shown**, then choose **Delete selected** and confirm once. Sorting keeps your selection. Searching or filtering deselects any takes that disappear from view. If a selected take has changed or is missing, the whole deletion is canceled.

If you delete the open take, FretScope opens another take of the same recording when available. The built-in study stays available. Deleting takes removes local audio copies only when no other take uses them. Your original recording and exported files stay untouched. Back up the data folder before deleting anything you might want to restore.

## Data and export

- Local SQLite holds the project list, grid settings, waveform peaks and notes. Each imported song has a decoded stereo WAV. Analysis takes reuse it. Allow approximately 10 MiB per minute for the source WAV and additional space for stems.
- Back up the entire **data** folder with the server stopped. To use another directory set FRETSCOPE_DATA before starting. The first launch seeds the example automatically. FretScope generates the demo audio locally from a C minor study. Keep exported practice pages private if they contain private recordings.
- The server binds to localhost. Audio processing runs locally. Initial package and optional model downloads require internet access.
- **Export → Practice HTML** creates a read-only player with the selected audio, synthesized guide and, for separated takes, the isolated guitar WAV embedded. The playback menu switches between them. It runs offline in a desktop browser, without WSL. A long selection can produce a large HTML file.
- PDF is the print layout. MIDI includes tempo and pitch wheel movements. WAV is the synthesized guide. JSON records the editable note values and timing, without audio. MusicXML carries pitches, durations and string/fret numbers. In Guitar Pro 8 use [File → Import → MusicXML](https://www.guitar-pro.com/docs/gp8/import-export/import/import-musicxml-powertab-tabledit). Some articulations are text annotations and may be lost in import.

## Follow the code

| File | Where to begin |
| --- | --- |
| static/index.html and style.css | Controls, waveform, editor and sticky transport |
| static/neck.js | Scale suggestion, fret positions, technique markers and pop-out view |
| static/app.js | showTakes, chooseRegion, drawScore, selectCell, prepare and frame |
| app.py | import_song, analyze, update, delete_take and render |
| engine.py | guess_bpm, grid_delay, track, combine_pitch, transcribe, positions, contour and guide |
| neural_pitch.py | Optional PyTorch worker for frame pitch and periodicity |
| neural_guitar.py | Optional Guitar-GAPS installation and inference worker |
| polyphony.py | Group simultaneous attacks and choose playable string combinations |
| portable.py | Self-contained practice page export |
| scores.py | pdf, midi and musicxml |
| demo/solo.json | A small readable example of each note field |
| tests/ | Audio, workflow and player tests |

For example, a note with `t=16, d=4, s=0, f=13, fx="bend", amount=2` begins at bar 2, lasts a quarter note and bends the high e from F to G. The start in song seconds is `take.start + t * 15 / take.bpm`. Both the synthesis engine and the playback line use that relationship.

The detector computes short Fourier transforms at 10 ms intervals, ranks pitch candidates by harmonic strength, groups observations into rhythmic cells, then uses dynamic programming to choose string and fret combinations across the phrase. In `engine.py`, see `track` and `combine_pitch` for octave checks, `pitch_ramp` for bends and releases, `playable_phrase` for gaps and trills, and `positions` for fingering costs. Run a fresh analysis to compare it with your previous take.

## Developer checks

From the project folder after first launch, run

```bash
uv pip install --python .venv/bin/python httpx
.venv/bin/python -m unittest discover -s tests -v
node tests/player.cjs
```

The Node test uses Node 20+ and simulates the browser clock and document. It requires no npm packages. To compare Hybrid and Guitar-GAPS after installing both, run `PYTHONPATH=. .venv/bin/python tests/compare_guitar.py`. This optional check reports the device and detected pitches on identical synthetic plucks.

The Python tests use temporary storage and a fake separator to check routing without downloading the model. They do not exercise real GPU inference. Node and httpx are only needed for development tests.

## License

See the [GNU Affero General Public License v3.0](LICENSE).
