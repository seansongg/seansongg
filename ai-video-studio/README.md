# Aurum (아우름) — creative AI studio (prototype)

Formerly "Studio Desk".

A white-label web studio that puts several AI image, video and voice models behind one interface,
and adds what those tools leave out: checks against the real product, a quality record that turns every
bad result into a guard and a test, prices shown before anything is spent, editing, and sign-off.

- First time using it: [docs/사용안내.md](docs/사용안내.md) (Korean, one page).
- Preparing the pitch: [docs/발표준비.md](docs/발표준비.md) (demo order, expected questions).
- Server setup (a company VM, sign-in through the company's SSO): [deploy/README.md](deploy/README.md).
- Moving it to the company (order of steps, what security will ask): [docs/회사이전.md](docs/회사이전.md).
- Example work for an offline demo (made-up products, no cost): `python scripts/demo_seed.py` with the studio running offline.
- What went wrong and what stops it now: [QUALITY.md](QUALITY.md). Rules for working on it: [CLAUDE.md](CLAUDE.md).

This is a personal prototype with dummy data and a neutral product (a mug). A company build belongs in
the company's own repository, cloud and vendor contracts.

## What it does

| Area | What | Cost |
|---|---|---|
| Templates | Storyboard film (stills first, motion after approval), product launch, social 3-cut, ad sets and batches, Amazon listing and A+, lookbook, presenter, YouTube edit, talking-head dubbing, dance | generation steps only |
| Canvas | Cards joined by lines: photo, text, image / video generation, voiceover, music, sound mix, ad set, talking person | generating cards only |
| Timeline | Trim, reorder, transitions, captions (styles, places), music with waveform, voice lines; one shape out | free |
| Images · Video · Audio | Several models each, picked by task ("Auto") with the price before running | per model |
| Talking person | Photo + script read by a voice (exact words), avatar video; the photo's own background kept | about 4 credits / 8 s |
| Ads in languages | Language versions laid out in three sizes, fonts for Korean / Japanese / Chinese, brand guide checks | free (translation ~5¢) |
| YouTube edit | Silence and filler cuts, zoom cuts, captions, chapters, thumbnail, highlights, face hiding | free (this computer) |
| Face hiding | Every face / all but the main person / faces picked from thumbnails; number plates and logos marked once and followed | free |
| Office plan | Size in pyeong or m², teams and rooms with − / + buttons; drawn to scale with who sits where; drag, tap a desk to name it; picture, print, plan file | free |
| Review and sign-off | Maker → art director → client; client link without an account; timed comments on video, pins on pictures; versions side by side | free |
| Checks | Product shape and state, motion glitches, ad layout, brand guide, speech against the script (and risky words before paying) | free |
| Control | Spend limits per month, project and person; a log of every file sent to an outside AI service; a rule to keep faces in | free |

## How it is built

```
Browser UI (static/)  →  FastAPI (app/main.py)  →  Provider adapters (app/providers/)
                              │                        ├─ generate.py   Gen-4.5, Veo 3.1 (+Fast), Kling 3 / 4 via Runway
                              │                        ├─ images.py     image models via Runway
                              │                        ├─ audio.py      ElevenLabs voice, music, effects via Runway
                              │                        ├─ avatar.py     talking person (Runway avatars)
                              │                        ├─ still.py      free camera move on a still
                              │                        └─ mock.py       offline demo, no cost
                              ├─ routes/        the endpoints, one file per feature
                              ├─ recipes/       templates: each step a job, redo any part (one file per template family)
                              ├─ canvas.py / timeline.py   the board and the editor
                              ├─ approvals.py / auth.py    sign-off, roles, client links
                              ├─ budget.py / egress.py     spend limits, log of data sent out
                              ├─ lessons.py / checks.py / vcheck.py / speechcheck.py   guards and checks
                              ├─ mosaic.py / keepset.py / youtube.py / voice.py        local video work
                              ├─ officeplan.py  office floor plans: layout and drawing
                              ├─ worker.py      submits jobs, polls, saves and finishes results
                              └─ store.py       SQLite: jobs + usage_events (cost log, CSV export)
```

- **Adapters.** Each vendor is one class that implements `estimate`, `submit`, `poll` and `cancel`
  (`app/providers/base.py`). A new vendor is one file listed in `ROUTING` in `app/config.py`; the UI doesn't change.
- **Auto routing.** "Auto" picks a model per shot by cost of a usable clip (`app/router.py`), with the reason shown.
- **Usage log.** Every finished job writes a `usage_events` row (provider, model, seconds,
  credits, USD, project code). `GET /api/usage.csv` exports it.
- **White label.** Name and colours come from `STUDIO_BRAND_*` env vars and the brand kit.
- **Privacy.** Uploads and outputs live in `data/`, which git ignores (no photos or videos are committed;
  tests draw their own pictures).
- **Tests.** `python -m pytest -q -n 4 tests` (needs `requirements-dev.txt`): offline, no credits, about 6 minutes.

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

To have a finished video watched from start to end by an outside model (the whole-video check, OpenAI GPT-6.3
Astra), set `OPENAI_API_KEY=...` (or `OPENAI_KEY_FROM_PROXY=1` where a network proxy adds the key) and turn OpenAI on under Data sent out; it is off by default. The video is uploaded,
read once and deleted. Its price is not known beforehand (OpenAI bills what the model reads and publishes no rate
per second of video); the result shows what the check cost.

## History: the first feature, dance / motion transfer

Upload a photo of a person and a reference dance video, and the person performs the moves, with the
song. Checks before any spend (face, one person, one dancer, sound, 3-30 s), a cheap 3 s test first,
the song put back and a side-by-side built (`app/checks.py`).

### Runway Act-Two facts used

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
