"""The HTTP API, one file per feature. Each file has an `api` router; main.py includes them all.

  system.py      the page, /api/config, health, setup check
  assets.py      uploads, their checks, a product's box and colour
  generate.py    making new jobs: video from a photo, edits, photo edits, images, a person speaking, the router
  jobs.py        one job: list, read, review, motion checks, cancel, deliver, continue, sequence, upscale
  direction.py   direction presets and checks, copying an ad's structure
  audio.py       music, effects, voices, dubbing, mixing, localising, voiceover fit and translation
  spend.py       usage, spend, budget, policy, the outside-services log, who is signed in
  brand.py       brand kits and product cards
  boards.py      moodboards
  timeline.py    the hand-edit timeline
  canvas.py      the canvas
  media.py       video tools on finished jobs: video upscale, frame rate, hiding faces
  runs.py        templates and runs: start, quote, captions, listing scenes and takes, the run's video, order, zip
  approvals.py   agency sign-off and the client's review link
  ads.py         social ads and the ad batch
  finish.py      finishing: voiceover, music, captions, tuning
  storyboard.py  storyboard film: shots, keyframes, animating, assembling
  quality.py     quality numbers, experiments, lessons
  model3d.py     3D product files: rendered angles as product photos, turntable clips
  office.py      office layout: a floor plan from a size, teams and rooms
  models.py      request models used by several files
"""
from . import (ads, approvals, assets, audio, boards, brand, canvas, direction, finish, generate, jobs, media,  # noqa: F401
               model3d, office, quality, runs, spend, storyboard, system, timeline)
