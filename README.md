# codex-video-use

`codex-video-use` is a Codex-native video editing skill and toolkit for turning a folder of source footage into a polished edit with subtitles, timing-aware cuts, optional overlays, and verification passes.

Run it either from Codex on your local machine or from a long-lived Codex host on a VPS or remote workstation. Keep the footage, this repo checkout, and the `ffmpeg` toolchain on the machine that will do the render.

It is designed around a simple idea:

- transcribe the footage with word timestamps
- compress that transcript into an edit-friendly reading surface
- reason about cuts from text first
- drill into visuals only when a decision needs visual confirmation
- render the result with clean audio edges, subtitles, and review artifacts

## What it includes

- A Codex skill at `skills/codex-video-use/SKILL.md`
- A Python package with CLIs for:
  - transcription
  - transcript packing
  - timeline image generation
  - grading
  - rendering
  - upstream sync scans and validation
- Tests, CI, and a daily Codex automation flow for tracking upstream changes

## Prerequisites

- Python 3.11+
- `ffmpeg` and `ffprobe`
- An ElevenLabs API key in `.env` or the environment as `ELEVENLABS_API_KEY`

Optional:

- `yt-dlp` if you want to pull reference footage
- Node.js and `npm` if a project needs HyperFrames or Remotion overlays. HyperFrames currently needs Node.js 22+.
- `hyperframes`, `remotion`, and `manim` only when a specific animation slot calls for them. Install those engines lazily inside the slot instead of during base setup.

## Setup prompt

Paste this into Codex on a fresh machine:

```text
Set up codex-video-use for me.

Read install.md first. Use it to create the venv, install the package, verify ffmpeg and ffprobe, register the skill with Codex, and configure ELEVENLABS_API_KEY in the repo .env if it is missing. Do not transcribe any footage yet. When setup is done, tell me the toolkit is ready and wait for source media.
```

## Manual install

If you prefer to set it up yourself:

```bash
git clone https://github.com/AxelkHellberg/codex-video-use ~/Developer/codex-video-use
cd ~/Developer/codex-video-use
uv venv .venv
uv pip install --python .venv/bin/python -e .
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -sfn "$(pwd)/skills/codex-video-use" "${CODEX_HOME:-$HOME/.codex}/skills/codex-video-use"
```

Create `.env` from the example:

```bash
cp .env.example .env
```

Then set:

```bash
ELEVENLABS_API_KEY=...
```

If a later edit needs motion graphics, add the engine inside that job's `edit/animations/slot_<id>/` directory rather than at the repo root. Use HyperFrames for HTML/CSS/GSAP-driven overlays, Remotion when a React composition is the simpler fit, and Manim for formal diagrams or math-heavy animation.

For a full first-time setup checklist, see [`install.md`](./install.md).

## Use from Codex

Open Codex inside a folder that contains your raw footage:

```bash
cd /path/to/my-footage
codex
```

The same workflow also works from a long-lived Codex host on a VPS or remote workstation. Keep the footage directory, this repo checkout, and the `ffmpeg` toolchain on that machine so renders stay local to the session.

Example prompts:

- `Use $codex-video-use to cut these takes into a 30 second launch edit.`
- `Use $codex-video-use to make a vertical talking-head video with bold subtitles.`
- `Use $codex-video-use to review the last edit and tighten pauses without changing the message.`

Outputs are written next to the footage in:

```text
<videos_dir>/edit/
```

Typical outputs:

- `transcripts/*.json`
- `takes_packed.md`
- `edl.json`
- `verify/*.png`
- `preview.mp4`
- `final.mp4`

## Use the CLIs directly

Transcribe a folder:

```bash
codex-video-use-transcribe-batch /path/to/my-footage
```

Pack transcripts:

```bash
codex-video-use-pack --edit-dir /path/to/my-footage/edit
```

Build a decision image:

```bash
codex-video-use-timeline-view /path/to/my-footage/clip.mp4 12.0 18.0 -o /path/to/my-footage/edit/verify/cut-01.png
```

Render from an EDL:

```bash
codex-video-use-render /path/to/my-footage/edit/edl.json -o /path/to/my-footage/edit/preview.mp4 --preview --build-subtitles
codex-video-use-render /path/to/my-footage/edit/edl.json -o /path/to/my-footage/edit/final.mp4 --build-subtitles
```

Grade a clip:

```bash
codex-video-use-grade /path/to/my-footage/clip.mp4 --filter neutral -o /path/to/my-footage/graded.mp4
```

Grading, like EDL rendering, converts sources tagged as PQ or HLG HDR to BT.709
SDR before applying the selected preset or custom filter. This also applies with
an empty `--filter`; exports use 8-bit H.264 rather than retaining HDR. The HDR
conversion requires FFmpeg's `zscale` and `tonemap` filters. SDR sources keep the
existing grading path. Standalone grading does not resize the clip unless the
custom filter requests it.

Grading exports use the first video stream and preserve every audio track by
stream copy, including alternate languages or separate microphone recordings.
Videos without audio are also supported. Choose an output container compatible
with the source audio codecs; grading does not transcode the audio.

Scan upstream:

```bash
codex-video-use-sync scan --json
codex-video-use-sync validate
```

When publishing a sync, prepare and commit the validated upstream checkpoint with
the adaptations before pushing. See [the sync publishing procedure](sync/README.md)
for the command sequence and for recording reviewed changes that do not apply here.

## Repository layout

```text
codex-video-use/
├── skills/codex-video-use/
├── src/codex_video_use/
├── sync/
├── tests/
└── .github/workflows/
```

## Verification

The main local verification path is:

```bash
pytest
```

CI runs:

- unit tests
- a synthetic render smoke test
- sync dry-run validation
