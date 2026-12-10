# Aurum (아우름) — creative AI studio (prototype)

Formerly "Studio Desk".

- First time using it: [docs/사용안내.md](docs/사용안내.md) (Korean, one page).
- Preparing the pitch: [docs/발표준비.md](docs/발표준비.md) (demo order, expected questions).
- Server setup: [deploy/README.md](deploy/README.md).

The sections below describe the first feature (dance / motion transfer); the studio has since grown into
templates, canvas, timeline, review and sign-off, ads in several languages, YouTube editing and more.

A white-label web studio that puts several AI video models behind one interface.
The first connected feature is **dance / motion transfer**: upload a photo of a person and a
reference dance video, and the person performs the moves, with the song.

## The flow (one screen)

1. **Person:** upload a photo. Optional clean-up: type what to remove (laundry, toys, the thing
   in their hands) and a Gemini image edit returns a cleaned copy (about 11 credits).
2. **Reference dance:** upload a video. Screen recordings are fine: the studio suggests a crop
   that drops the phone's status bar and buttons, or detects black bars. Pick start and end; the
   pink box shows what the model will see.
3. **Checks before any spend:** face found and big enough, one person in the photo, one dancer
   in the reference, recording not silent, 3-30 s segment.
4. **Generate:** "Test 3 s first" runs a cheap clip so a vendor rejection (moderation) costs
   ~57 credits instead of hundreds. Then the full length.
5. **Finishing:** the song from the same segment is put back on the result, and a side-by-side
   with the reference is built.

Every one of these steps was done by hand on the first real job; each check maps to a failure
we hit (see `app/checks.py`).

This is a personal prototype with no company data in it. A company build belongs in the
company's own repository, cloud and vendor contracts.

## How it is built

```
Browser UI (static/)  →  FastAPI (app/main.py)  →  Provider adapters (app/providers/)
                              │                        ├─ kling.py       Kling 4 via Runway (default for dance)
                              │                        ├─ runway.py      Runway Act-Two (face / upper body)
                              │                        ├─ image_edit.py  Gemini photo clean-up via Runway
                              │                        └─ mock.py        offline demo, no cost
                              ├─ assets.py   uploads + generated photos, with size/sound/crop info
                              ├─ media.py    ffmpeg: probe, crop suggestion, cut, song, side-by-side
                              ├─ checks.py   pre-flight checks (OpenCV face detection)
                              ├─ worker.py   submits jobs, polls every 5 s, saves + finishes results
                              └─ store.py    SQLite: jobs + usage_events (cost log, CSV export)
```

- **Adapters.** Each vendor is one class that implements `estimate`, `submit`, `poll` and `cancel`
  (`app/providers/base.py`). To add Veo, Firefly or a self-hosted GPU model, write one file and
  list it in `ROUTING` in `app/config.py`. The UI doesn't change.
- **Auto routing.** "Auto" picks the first available provider for the task from `ROUTING`.
- **Usage log.** Every finished job writes a `usage_events` row (provider, model, seconds,
  credits, USD, project code). `GET /api/usage.csv` exports it for a cost dashboard.
- **White label.** Name and colours come from `STUDIO_BRAND_*` env vars (`app/config.py`).
- **Privacy.** Uploads and outputs live in `data/`, which git ignores. Rejected uploads are
  deleted straight away.

## Run

**Easiest:** double-click `start-mac.command` (macOS) or `start-windows.bat` (Windows). The first
run installs ffmpeg and the Python packages, asks once for the Runway key (or press Enter for the
offline demo) and opens the studio at http://localhost:8000.

By hand:

```bash
pip install -r requirements.txt          # needs ffmpeg/ffprobe on the PATH
uvicorn app.main:app --port 8000         # open http://localhost:8000
```

Without a key, the studio runs in mock mode: it returns the reference video after about
12 seconds, so the whole flow can be tried offline.

To use Runway, set `RUNWAYML_API_SECRET=key_...`. If a network proxy adds the key for you,
set `RUNWAY_KEY_FROM_PROXY=1` instead.

## Runway Act-Two facts used

From https://docs.dev.runwayml.com (read 2026-12-05):

- `POST /v1/character_performance`, model `act_two`, header `X-Runway-Version: 2024-11-06`.
- The reference video must be 3 to 30 seconds long, and inputs must have an aspect ratio between
  0.5 and 2.358. A recognisable face must stay in frame.
- Files go up through `POST /v1/uploads` (ephemeral, up to 200 MB, `runway://` URI valid 24 h).
- Price: 5 credits per second at $0.01 per credit, so about $0.05 per second.
- Output URLs expire in 24 to 48 hours. The worker downloads each one as soon as it is ready.
- The API docs don't say whether inputs are used for training. Check Runway's terms before
  uploading client material.

## What we learned on the first real job (2026-12-05/06)

| Try | Model | Result |
|---|---|---|
| 1 | Act-Two | Face drifted to a different person, body melted mid-clip. Act-Two is for face and upper-body acting. |
| 2 | Kling 4, 8 s | Good: face, room and moves kept. |
| 3 | Kling 4, 20 s | Rejected by moderation (`SAFETY.INPUT.MULTIMODAL`) and still charged 376 credits. |
| 4 | Kling 4, 20 s, new reference | Good, with the song. |

## Phase 2: more than dance

- **Text / image to video:** Gen-4.5 (2-10 s, 12 credits/s, the default) and Veo 3.1 (4/6/8 s,
  optional sound, 1080p, 20-40 credits/s). Add a still to use it as the first frame.
- **Edit a video:** Aleph 2 changes an existing 2-30 s clip from a written instruction (night,
  season, remove a logo, change clothes). The original sound is put back and a side-by-side is built.
- **Spend panel:** totals, by model, project and month, and money lost on rejected jobs, from
  the same `usage_events` log the CSV export uses.

Request formats for these models were read from the API's own validation messages (no paid calls),
see `app/providers/generate.py`.

## Images (Midjourney-style)

Four images per prompt by default, each its own take so it can be reviewed, varied, upscaled or
animated on its own. Five models, chosen by what they're best at: Nano Banana 2 (default; keeps
people and products consistent with references), Nano Banana Pro (detail), GPT Image 2 (long
instructions), Ideogram 4.5 (lettering), Seedream 5.5 (fast, cheapest), plus Runway Gen-4 Image
(@tag references). Actions: **Vary** (four more using the image as a reference), **Upscale 2×**
(Magnific), **Animate** (opens it as the first frame of a video), **Use as reference**.

## Moodboards

A board is a named set of images (each marked style, product, person or location) plus look
notes, usually one per project; typing a project code picks its board. When generating:
images get the board's pictures as references (people and products first, up to what the model
accepts) and the look notes in the prompt; videos and edits get the look notes. Any finished
image, or a video's poster frame, can be added to a board from the monitor.

## Audio

- **Voiceover:** 49 preset voices, ElevenLabs v4 Turbo (3 credits per 1,000 characters) or v3
  for expressive reads with tags like [whispers]; speed and language.
- **Music** (ElevenLabs Music, about 0.33 credits/s, instrumental option) and **sound effects**
  (1 credit/s, seamless loops).
- On any clip, the **Sound** panel: mix voice, music and effects with levels and start times (music
  dips under the voice automatically), generate effects that match the picture (Mirelo), or
  **dub** the speech into 28 languages, keeping the speaker's voice (ElevenLabs dubbing; the new
  voice goes back on the picture).

## Templates

Finished flows that run every step on their own, with a price quote before you start and a
step-by-step log while they run. Every step is an ordinary job in the library, so any part can be
redone by hand.

| Template | Makes |
|---|---|
| Product launch film | 3 moving shots from one product photo, edited, music + voiceover, 9:16/1:1/16:9, optional language versions |
| Social 3-cut | 3 shots from 3 prompts cut to a music bed, 9:16 + 4:5 |
| Dance challenge | photo + dance video with the song; a 3 s test first so a rejected clip costs little |
| Lookbook stills | the same product or person in up to 4 scenes, optional 2× upscale |
| Talking-head localisation | someone speaking to camera, dubbed into several languages in their own voice |

## Next

- Sign-in, per-team budgets, and pushing `usage_events` to the cost dashboard database.
- More adapters behind the same tabs (Seedance, Wan, Kling text-to-video) and upscaling.
