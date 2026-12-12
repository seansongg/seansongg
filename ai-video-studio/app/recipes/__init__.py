"""Templates: finished multi-step flows that run on their own.

Each template is data (title, what it makes, the fields to fill) plus a run() that chains the
studio's own actions: generate, edit, mix, deliver... Every step is an ordinary job, so all results
land in the library and can be reviewed or redone one by one. A run is stored with its step log.

The studio's actions are bound from main.py at start-up (bind()), so this module never imports
main and the API stays the single place where inputs are checked.

Parts, by feature:
  core.py          runs: storage, locks, the step log (Ctx), start, and the run view (get_run)
  templates.py     the simple templates (product launch, presenter, social 3-cut, dance, lookbook, localised talk)
  amazon.py        Amazon listing and A+: scenes, takes, review actions, the listing video
  film.py          storyboard film: shots, keyframes, clips, assembling
  finish.py        finishing a film: voiceover, music, captions, effects, shapes
  ads.py           social ads and the ad batch
  youtube_edit.py  YouTube edit (local, free)
  registry.py      RECIPES: every template's title, fields and run()

Everything is re-exported here, so `from app import recipes` and `recipes.<name>` work as before. Names that tests
swap on this package (POLL, auto_mark, _flag_echo, _auto_review) are read from it when used, so swapping them here
still reaches the code that calls them.
"""
# the imports the single module had, so recipes.store, recipes.regions, recipes.OUTPUTS... still work
import asyncio
import os
import re
import shutil
import subprocess
import json
import threading
import traceback
import uuid
from datetime import datetime, timezone

import tempfile
from pathlib import Path

from .. import (
    aplus, assets, beats, config, faces, youtube, depth, finishing, router, direction, sfx, locate, media,
    motion_stats, perf, reframe, voice, lessons, listing, products, regions, review, social, store, metrics, translate,
    mosaic,
)
from ..config import OUTPUTS
from ..providers.audio import DUB_LANGS
from ..providers.avatar import PRESET_VOICES as _AVATAR_VOICES

from .core import (
    ACT, POLL, _tasks, bind, now, SCHEMA, init, _save, list_runs, Ctx, _heavy, _go, start, _run_locks, _run_lock,
    _inflight, _inflight_lock, _once, get_run, RUN, PromptProblem, problems, precheck, _own_text, _product_text, _strings,
)
from .templates import (
    CAMERA_SHOTS, MOODS, _url, _deliver, run_product_launch, _srt_file, run_presenter, run_social_3cut, run_dance,
    run_lookbook, run_localise_talk,
)
from .amazon import (
    _about, APLUS_ORDER, build_aplus, run_amazon_aplus, _lines, _features, _size, _report, LISTING_LOOK, SLOTS,
    SLOT_FIELDS, SCENE_SLOT, _style, _person_for, _scene_prompt, PROMPT_MAX, _fit_prompt, _scene_refs, _checks,
    _slot_texts, compose, _store_slot, run_amazon_listing, recompose, _regen, track_scene_job, _scene_label, check_set,
    _set_review_view, set_person_ref, undo_scene, regenerate_scene, _collect_takes, SCENE_CREDITS, _copy_of,
    _check_credits, _ad_scene_prompt, make_ad_scene, _collect_ad_scenes, _plain_prompt, start_experiment, experiment_preview,
    _collect_experiment, _scene_what, _auto_review, review_scene, pick_take, LISTING_MUSIC, _make_video,
    _video_durations, video_plan, make_video, reorder,
)
from .film import (
    CAMERA, CAMERA_WORDS, read_camera, camera_line, SHOT_RATIOS, HOLD_STILL, SHOT_RULES, HAND_ACTION, VIDEO_PHYSICS,
    CARD_PARTS, _video_prompt,
    VIDEO_PROMPT_MAX, OPEN_RX, CLOSED_RX, shot_state, _state_photos, _shot_state, PLACE_LIT, _place, shot_warnings,
    parse_shots, PACE, _keyframe_prompt, _sent_parts, _keyframe_refs, run_storyboard, _asset_path, ECHO_LIMIT,
    _flag_echo, auto_mark, _auto_claude, _shot, new_keyframes, _collect_keyframes, find_product, clear_interrupted,
    _review_keyframe,
    resume_collectors, track_shot_fix, _collect_shot_fix, shot_update, edit_shots, use_suggested, SHOT_MAX, SHOTS_BUSY, _animate_plan, FREE_WHY, FILM_CUT, _shot_route,
    QUOTE_NONE_APPROVED, QUOTE_ALL_DONE, animate_quote, animate, _refresh_videos, assemble, _end_card, _with_card,
    _shot_fades,
)
from .finish import (
    FINISH_MUSIC, DARK_MUSIC, STEADY, MUSIC_EXTRA, DARK_LOOK, _music_brief, _film_job, _brand_text_font, _versions,
    SHAPES, _job_lock, _film_path, _clip_track, _shot_lengths, _film_segments, _job_path, _has_voice, _target_film,
    _target_state, _set_target_state, _sfx_cues, finish_quote, finish_film, _finish_one, _finish_film, retune,
    tune_preview, _cut_on_beat, finished_view,
)
from .ads import (
    SOCIAL_MUSIC, _social_prompt, _guide_in, refresh_guide, _store_social, run_social_ads, AD_FIELDS, _ad_words,
    _version_label, _hand_layout, _ad_guide_checks, build_social_set, social_reel, build_social_reel, social_update,
    _social_update, _social_inputs, social_preview, social_layout, social_lang_save, social_lang_drop,
    social_translate, social_drop_variant, recent_scenes, BATCH_MAX, BATCH_FORMATS, _batch_scenes, batch_hooks,
    batch_size, build_ad_batch, run_ad_batch, _batch_ad, _batch_cta, _batch_render, batch_preview, batch_layout,
    ad_batch_use, ad_batch_hold, batch_file, import_results, perf_view, cell, ad_batch_manifest,
)
from .youtube_edit import (
    YT_CUTS_MAX, YT_CAPTION_STYLES, YT_LANGS, _clock, YT_FACES, YT_FACE_STRENGTH, run_youtube_edit, YtClips,
    yt_captions, yt_fix_captions, structure_analyse,
)
from .registry import RECIPES, catalogue, missing
