# Working on FretScope

FretScope helps a guitarist learn a lead line from a local recording. Keep the tab playable, the audio and cursor in sync, and uncertain notes easy to check by ear.

## Start a session

- Check `git status --short --branch` and recent commits. Preserve local edits. The maintainer currently prefers `main` for authorized commits and pushes. Check the remote head before pushing and use a normal fast-forward.
- Read [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for design decisions, known failure cases and listening checks. See [README.md](README.md) for the user workflow. Check the current code before relying on a historical example.
- Keep the focus on guitar. Lyrics, chord charts and full arrangements are outside the current scope unless requested.
- Match the surrounding Python and plain browser JavaScript. Comment the reasoning behind signal thresholds, timing conversions and fallbacks so the maintainer can follow the code later.

## Run locally

Use the repository root in Linux or Ubuntu under WSL. The usual setup is Python 3.12, uv and FFmpeg, with Node 20+ for player tests.

- Run `bash start.sh` and open `http://127.0.0.1:8765`. On WSL, `bash start.sh --open` opens the Windows browser. Stop with Ctrl+C.
- For disposable browser tests, launch with `FRETSCOPE_DATA="$(mktemp -d)" bash start.sh`. Use the generated C minor study or synthetic audio.
- The launcher manages `.venv`. Optional Demucs and CREPE run in `.stems`. Run `bash setup-stems.sh` for initial optional setup or a dependency upgrade, then restart. Reuse it across tracks. Keep the basic CPU path usable without PyTorch.
- Keep recordings, practice exports, SQLite databases, model files, credentials and virtual environments out of commits. Review staged files explicitly. Use generated fixtures for tests.

## Preserve these behaviors

- Use standard tuning, high e first, frets 0–21. Both trill frets must fit. An evidenced or manually entered bend may reach above 21.
- **Playable** is the default. Favor a gap over an unsupported attack. Protect clear chromatic notes and genuine register changes. Keep **Original** available for comparisons and preserve saved edits.
- A take uses a 4/4 grid of sixteenths. Keep the passage start offset on the full mix only during local playback. Check seeks, speed changes, loops, the neck and exports together when touching timing.
- Analysis creates a sibling take. Preserve version checks, confirmation before deletion and separate reference checks for the shared mix and stem pair. Use temporary data for destructive tests.
- Keep processing local. Preserve the loopback binding, host checks and `X-FretScope` header on writes.

## Verify changes

After the first launch, install the test client once if needed, then run the checks relevant to the change.

```bash
uv pip install --python .venv/bin/python httpx
.venv/bin/python -m unittest discover -s tests -v
node tests/player.cjs
git diff --check
```

Add regression coverage for fixes. The Python tests use temporary storage and simulate optional model routing. The Node harness simulates the DOM and audio clock. For UI or export changes, also exercise the affected path in a browser. For pitch changes, compare identical sections with the same settings and inspect or listen to the results. Say which detector and device actually ran and what remains unverified.
