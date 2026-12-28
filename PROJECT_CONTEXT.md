# FretScope project context

Use this alongside [AGENTS.md](AGENTS.md) and the [user guide](README.md). It records why FretScope behaves as it does and how to investigate the next problem.

## What the guitarist needs

The project started with a short solo and a moving line over the tab. The core workflow is still to hear a phrase, slow it down, see where to put your fingers and fix anything that sounds wrong. Users often drop in a whole song. They need precise boundaries to keep a vocal entrance out of the solo.

The maintainer uses Windows with Ubuntu under WSL and an NVIDIA GPU. Support CPU-only Linux too. The 21-fret neck is intentional. Keep the player compact and let the fretboard replace the waveform or pop out onto another display.

On a Windows-mounted drive, uv may warn that it cannot hardlink from its Linux cache. It falls back to copying files. Set `UV_LINK_MODE=copy` for that install if needed. The app and optional audio workers have different NumPy requirements, so keep their environments separate. [start.sh](start.sh) detects the optional executables or accepts `FRETSCOPE_DEMUCS` and `FRETSCOPE_PITCH_PYTHON` overrides.

## Follow one take through the code

| Stage | Where to look | What matters |
| --- | --- | --- |
| Import | [app.py](app.py) · `import_song`, `decode` | FFmpeg decodes a stereo 44.1 kHz WAV once. The UI gets a small waveform envelope. Imports accept MP3, WAV and FLAC up to 350 MiB and 15 minutes. |
| Select | [static/app.js](static/app.js) · `chooseRegion`, `readTimes`, `setRegion` | Drag handles and typed timestamps share the same passage. Only the untouched one-minute suggestion may move automatically when typing a later Start. Preserve a manually chosen End. |
| Analyze | [app.py](app.py) · `analyze`, `separate`, `neural_frames` | Analyze 0.25–180 seconds. Estimate tempo and optional attack alignment from the mix before separation. Alignment can advance Start by less than a sixteenth. End stays fixed. |
| Transcribe | [engine.py](engine.py) · `transcribe`, `positions` | Turn 16 kHz mono audio into one lead line by default. Assign guitar positions across the phrase with dynamic programming. Preferred fret is a soft cost. |
| Double stops and chords | [neural_guitar.py](neural_guitar.py) · `predict`, [polyphony.py](polyphony.py) · `transcribe` | Get simultaneous pitches from the aligned clip. Group by attack tick and keep compatible ringing strings under the hand. |
| Practice | [static/app.js](static/app.js) · `prepare`, `syncPlayer`, `barSVG` and [static/neck.js](static/neck.js) | Use the audio clock for the cursor and finger position. The fretboard's Auto scale looks at the whole take. Display settings do not edit the tab. |
| Export | [portable.py](portable.py), [scores.py](scores.py), [engine.py](engine.py) · `guide` | HTML embeds the selected mix, synthesized guide and optional guitar stem. PDF, MIDI, MusicXML, JSON and WAV use the current editor state, including unsaved edits. |

**Refactoring caution.** `portable.runtime` extracts JavaScript by matching function names and boundary comments in `static/app.js`. If these move, check the extraction points and open an exported HTML page with the server stopped. The page should play without network access or take-management controls.

## Timing and note format

For a note such as `{"t":16,"d":4,"s":1,"f":13,"fx":"bend","amount":2}`, the guitarist starts on B-string fret 13 at bar 2, beat 1 and bends C up to D. The event occupies a quarter note.

- `t` and `d` are start and length in sixteenths. Each cell lasts `15 / bpm` seconds. The full-song timestamp is `take.start + t * 15 / take.bpm`. UI bars start at 1 and internal ticks start at 0.
- `s` indexes high e, B, G, D, A, low E in that order. Open-string MIDI pitches are 64, 59, 55, 50, 45, 40. `f` is the physical fret. `amount` is measured in semitones.
- Notes are ordered by start and bounded by the take. Missing `part` means `lead` (one voice). A `double` take allows two sounding strings and `chords` allows six. A string can never overlap itself. Identify an attack by both tick and string. An omitted note leaves its slot empty. Keep later attacks in their original slots.
- Full-song playback uses the absolute offset. Stems, the guide and all audio in the portable page start at passage time zero. Speed changes playback rate while preserving the stored BPM and note grid.

## How to judge a transcription

**Input, pitch detector and mode are independent.** Demucs isolates guitar with `htdemucs_6s`. It can retain rhythm guitar or other instruments. Reanalyzing a take with an existing stem and unchanged boundaries reuses that separation. Auto pitch uses Hybrid when a guitar stem and the optional worker are available. It uses Spectral on the full mix, where a voice or bass can dominate.

[neural_pitch.py](neural_pitch.py) runs torchcrepe in a separate process. It estimates one frequency and periodicity every 10 ms. Hybrid compares that estimate with spectral harmonics and nearby pitches. Auto can fall back to Spectral on worker failure. Explicit Hybrid surfaces the error. Check `detector`, `device`, `fallback` and `alignment_ms` on the resulting take. The reported device describes the pitch worker. To compare on CPU, use `FRETSCOPE_DEVICE=cpu bash start.sh`.

**Playable** makes the following judgments before the user hears the guide.

1. **Overtones.** A distorted guitar's second harmonic can be louder than its fundamental. In `track` and `combine_pitch`, look for lower-frequency support and continuity. Test a real picked octave jump as a counterexample.
2. **Bends and trills.** `pitch_ramp` looks for ordered motion through intermediate pitches. A steady high peak alone can produce a spurious `21b23` if passed to `fit_neck`. Playable skips unsupported pitches above the neck before that fallback. Original and legacy refingering retain suggested bends. `playable_phrase` checks for oscillation faster than the grid before combining a run into a trill.
3. **Scale and ambiguity.** `local_scales` considers reliable pitches within four bars either side of a bar's center. Relative major and natural minor share the same pitch classes. `resolve_pitches` revisits only one-cell picked notes. A one-semitone correction needs agreement among plausible scales and evidence for the candidate in the actual frames. Keep clear chromatic pitches. Leave unresolved slots empty.
4. **Review.** Confidence is a listening hint. Values below 0.65 get an amber underline. `scale_corrected` identifies an adjusted note. Applying an edit clears the hint, and Undo can restore it. The sound of the tab guide reflects the inferred performance, so compare it with the stem and mix.

For repeated pitches, `repeated_attack` compares the attack with the surrounding spectral changes. A dip and recovery in harmonic strength can reveal a softer pick. Check that a long sustain still shows the review marker on an uncertain attack. In Hybrid, `resolve_octave_splits` checks whether CREPE settled on a lower pitch partway through a note or switched octaves over a continuous harmonic. Preserve a distinct second attack in either register.

With a separated guitar, `recover_repeated_picks` checks for a run of quieter attacks after the octave checks. At least two harmonics must rise together in both the guitar and the mix. Two consecutive reattacks establish the run. Hybrid can also restore a rejected one-cell pitch nearby if the two detectors agree for at least 40 ms. A single re-pick needs a deep dip in strength and steady neural pitch across the attack. It cannot establish a run on its own.

For gaps of one or two sixteenths, `continue_runs` checks for an eighth note whose two halves were judged separately. Both cells must show the same rising harmonic series in the stem and mix. Each missing cell needs at least 40 ms of neural support. Check a genuine high attack and a second pick before joining cells.

## Multi-note checks

Use `bash setup-guitar.sh` to add Guitar-GAPS to `.stems`. The launcher also accepts `FRETSCOPE_GUITAR_PYTHON` and `FRETSCOPE_GAPS_MODEL` for a custom worker and a copy of the pinned checkpoint. Do not send multi-note predictions through the lead octave and repetition filters. The worker returns start and end in passage seconds, MIDI pitch and onset strength. The latter is a review hint. Multi-note takes support manually added techniques.

Run `PYTHONPATH=. .venv/bin/python tests/compare_guitar.py` to compare the same generated attacks on both detectors. Check the octave, six-string grip, distortion, fast run and ending by ear on additional recordings. With a separated take, listen to the guitar stem first. An empty stem cannot establish the quality of the pitch model. Check manual double stops without the optional environment, including separate durations, a bend against a steady string, a tied chord across a bar line and offline playback.

## Listening checks from development

These observations come from one muddy, AI-generated electropop solo. The recording stays outside the repo. Use these cases to design general tests and avoid hardcoding a song or bar number. The reference run used an aligned start of 2:01.805, end of 2:29.001, 132.2 BPM, lowest pitch E3, preferred fret 12, Demucs guitar and Hybrid pitch.

| Passage | What went wrong | What to listen for |
| --- | --- | --- |
| Bar 2 near 2:03.96 | Take 21 followed a fading 311 Hz tone down to D13. The 622 Hz lead was already sounding and continued across the apparent octave switch. | In Take 22 listen for a picked high e11 lasting two sixteenths, then 11b13 near 2:04.19. Check that a real low attack or an earlier re-pick still keeps its timing when changing `bend_pickup`. |
| Bar 2 near 2:05 | A short rise through E♭ toward E became a hard-picked high e fret 12. | Playable suggested `10–11–10` with E♭ flagged for review. A small bend is also plausible. Bar 6 had a similar ambiguity. |
| Bar 5 near 2:09.52 | A strong overtone around 1,050 Hz interrupted a C near 525 Hz with a one-cell octave jump. | Hold C and listen for C–D alternation. The reference fingering used B-string `13tr15`. Other positions can produce the same pitches. |
| Bars 7–8 at half speed | Take 19 joined several E♭ picks into holds and rejected two short notes. The reference tab starts about three sixteenths earlier, so compare by recording time. | Take 20 adds ten repeat attacks, A♭ at G13 near 2:13.95 and E♭ at B16 near 2:14.29. Compare the D13 and B16 octaves with the stem. The G at the end of bar 8 should still ring into bar 9. |
| End of bar 7 near 2:14.400 | Take 18 dropped to A18. CREPE moved to 311 Hz after both detectors briefly agreed on 622 Hz. The upper E♭ dominates most of the note, though the lower peak grows toward the end. | Compare B16 with A18. Keep the earlier D13 picks where the lower fundamental is clear. Check a fresh low attack when changing `resolve_register_dips`. |
| End of bar 8 near 2:16.102 | Take 18 split G between D17 and high e 15. The 784 Hz peak overtakes the 392 Hz fundamental longer than the short overtone check allows. The lower peak persists and the detectors return to it without a distinct octave attack. | Listen for one held G on B8 into the bar 9 shape. Compare a real octave pick or a disappearing fundamental when changing `ringing_fundamental`. |
| Bar 9, beat 2 near 2:16.782 | The isolated guitar favored 622 Hz while the lower E♭ at 311 Hz was still ringing. The following G pulled the local register away from E♭. | Listen for one E♭ lasting two sixteenths, then G. With preferred fret 10, the small barre puts these on G8 and B8. Compare with a separately picked octave when changing `ringing_octaves`. |
| Bar 10, last sixteenth of beat 1 near 2:18.484 | The spectral peak at 622 Hz lasted long enough to dominate the local median. CREPE tracked 311 Hz and the stem also carried its third harmonic near 933 Hz. | Listen for F–E♭–G. Playable with Hybrid and preferred fret 10 suggests G10–G8–B8. Check that the E♭ still lasts two sixteenths and the preceding F stays intact. |
| Bar 10 near 2:18.71 | Broadband changes split the G into three picks. | Compare one held G with a half-step bend from F♯. The trace settles on G without a clear upward sweep. |
| End of bar 10 through bar 11 | Take 20 dropped a D and joined two B picks across the bar line. Another D started a sixteenth late. | In Take 21 listen for G7 near 2:19.62, the D9 re-pick near 2:20.07 and G7 near 2:21.21. |
| Bar 12 near 2:21.89 | A loud 622 Hz overtone won the first cell. The single-cell filter dropped the next one as CREPE settled on 311 Hz. | Compare Take 21's G8 with D9 a beat earlier. The odd harmonics near 934 and 1556 Hz favor E♭4. Listen for G10 ringing through the later pitch wobble and two high E♭ picks at the end. |
| End of bar 14 near 2:26.95–2:27.34 | A distorted sound has strong peaks spaced roughly 104 Hz apart. | Lowering the pitch floor to E2 for a separate check suggests A♭2 (low E fret 4). The bass also plays A♭. Keep the E3 lead cutoff for matched comparisons. |
| Bar 15 near 2:27.34 and 2:28.24 | High peaks in the backing produced two synthesized whole-step bends. | The recording lacked convincing upward sweeps. The E3 Playable take left the lead silent here. Check that a genuine high bend still works. |

**Picked shapes in bars 9–12.** With the Take 16 settings (end 2:29.505, E2, preferred fret 10, Hybrid on the guitar stem), check that the E♭ major triad fits on D8, G8 and B8 after the high pickup. In bar 11, hold D9 and G7 for the alternating third and reach D10 for C. `picking_targets` only changes fret preferences. Take 17 preserved Take 16's pitches and timing and kept the fingerings in bars 1–8 and 13 onward intact.

**Bar 10 descent near 2:19.05.** Take 17 skipped the short F after G and dropped to E♭3 on A6. The guitar trace moves from about 392 to 349 Hz within one cell. On the following note CREPE tracks 156 Hz and the spectral peak favors 622 Hz. The stem also carries harmonics near 933 and 1556 Hz that support E♭4. Take 18 suggests sliding from B8 to B6 and moving to G8. Compare both amber notes at half speed. When changing `resolve_register_dips`, check that a strong low fundamental or its own odd harmonics still protect a real bass-register note.

**Full Neck listening check.** The early hand-reviewed ending suggested D-string 6 and G-string 8 as an optional octave. Its grid began about 354 ms earlier. Compare by timestamp. With the aligned settings above and only the floor changed to E2, the Take 5 stem has partials spaced about 104 Hz apart near 2:26.99, then 156 Hz apart near 2:27.34. Playable with Hybrid on CPU suggests A♭2 (low E 4, bar 14 ending) and E♭3 (A 6, bar 15). Both need review. Bass leakage is possible, and evidence for repeating the pair later is weaker. `recover_low_notes` only checks unoccupied cells. Preserve clear attacks, the chosen pitch floor and gaps with no persistent harmonic series.

**Fast notes in bar 15.** Take 14 used the same start and tempo, end 2:29.505, E2, preferred fret 10 and Hybrid on the guitar stem. Beats 2–3 were empty. Near 2:27.9 the 311 Hz estimate straddles a grid line and neither cell alone is convincing. Take 15 recovered A♭3–E♭4–A♭3 on beat 2 and F3 on beat 3, but missed the rise after F. Peaks near 700, 872, 1047 and 1225 Hz suggest F3, while CREPE follows E♭3.

**Rising line at 2:28.13–2:29.04.** Compare the mix and stem together. Separation weakened the 699 Hz peak under the 934 Hz peak, and the 880 and 1173 Hz pair is much stronger in the mix. With the Take 14 settings, check F3–A♭3–B♭3–C4–D4–E♭4. The A♭ after F is less certain. Near 2:28.81, CREPE briefly supports 312 Hz under the loud 1249 Hz peak. Check the final E♭ against the octave above. `continue_runs` looks for at least three consecutive attacks in both sources, accepts either direction and stops at the first unsupported step.

**Bar 16, beat 1.** At the 2:29.590 cutoff, the loud 695 Hz partial led to high e13 and the A♭ attack had no following note to bound the gap. With Hybrid and Playable, compare the mix and the guitar stem for F4 on G10 near 2:29.26 and A♭4 on B9 near 2:29.38. The latter rings into the partial final cell. `finish_run` checks both attacks against the preceding register and the harmonics in both recordings. Test a real octave jump and a silent ending as controls. Take 23 included the vocal channel in its extended ending. Use Take 24 or 25 for a guitar-only comparison.

For comparisons, hold the source, precise boundaries, BPM, low pitch and preferred fret fixed. Disable alignment when reusing an already aligned start. Loop at 50–75% and switch between mix, guitar and guide. Compare pitches, attacks and musical continuity. Total note count alone is a poor measure of accuracy.

## Persistence and safety

`FRETSCOPE_DATA` overrides the default `data/` directory. SQLite in `projects.sqlite` stores take JSON and versions. Imported mixes use an asset ID and separated pairs use a stem ID. Back up the whole directory with the server stopped. A JSON export alone does not contain the recording.

Takes have no automatic expiry. Creating a take preserves its siblings. Save and delete check versions to guard against stale tabs. `delete_take` checks the final owner of each audio resource separately, commits the database change and then removes unused WAVs. The demo is protected. The tests use a temporary database and generated audio.

## Possible next experiments

Lead assumes one melody. All parts use a fixed sixteenth-note grid in 4/4. Layered guitars, vocals, distortion, tempo changes and triplets can defeat that assumption. Exact string choice and the distinction between slides and bends often remain uncertain.

- Compare a short bend, a chromatic passing note and a deliberately omitted attack with matched audio examples. Preserve the ability to hear and override each suggestion.
- Evaluate new thresholds on multiple recordings and synthetic fixtures in [tests/test_app.py](tests/test_app.py). Track missed real attacks alongside false octave jumps and invented bends.
- For playback changes, try entering Start `2:01` before End `2:29` on a fresh five-minute import. Check looping across a bar line, switching sources at reduced speed and reopening an offline export. [tests/player.cjs](tests/player.cjs) covers the simulated clock.

These are ideas for future requests. No new feature is pending from the handoff.
