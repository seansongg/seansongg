# Studio Desk — AI video studio (prototype)

A white-label web studio that puts several AI video models behind one interface.
The first connected feature is **dance / motion transfer**: upload a photo of a person and a
reference dance video, and the person performs the moves.

This is a personal prototype with no company data in it. A company build belongs in the
company's own repository, cloud and vendor contracts.

## How it is built

```
Browser UI (static/)  →  FastAPI (app/main.py)  →  Provider adapters (app/providers/)
                              │                        ├─ runway.py  Runway Act-Two (real API)
                              │                        └─ mock.py    offline demo, no cost
                              ├─ worker.py   submits jobs, polls every 5 s, downloads results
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

```bash
pip install -r requirements.txt          # ffmpeg/ffprobe recommended for input checks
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

## Next

- Text-to-video and image-to-video adapters (candidates to compare: Veo on Vertex AI,
  Firefly Services, Runway Gen-4.5).
- Sign-in, per-team budgets, and pushing `usage_events` to the cost dashboard database.
