"""Fast checks of the building blocks, each tied to a real failure in QUALITY.md."""
from pathlib import Path
import base64
import math
import io
import json
import types
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from app import lessons, products, regions, review, social
from app import listing


def _mask_url(size, rect):
    m = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(m).rectangle(rect, fill=(255, 0, 0, 255))
    b = io.BytesIO()
    m.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_partial_edit_keeps_everything_outside_the_painted_part(tmp_path):
    """AI edits redrew the rim and the key (2026-12-07): outside the mask must stay pixel-identical."""
    orig = tmp_path / "o.png"
    edit = tmp_path / "e.png"
    Image.new("RGB", (400, 400), (10, 120, 200)).save(orig)
    Image.new("RGB", (400, 400), (250, 20, 20)).save(edit)
    m = regions.save_mask(_mask_url((400, 400), (150, 150, 250, 250)), (400, 400), tmp_path / "m.png")
    assert m["where"] == "centre"
    out = regions.restore_outside(orig, edit, Path(m["path"]), tmp_path / "out.png")
    a = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert (a[:100, :100] == [10, 120, 200]).all()            # far outside: original
    assert (a[200, 200] == [250, 20, 20]).all()               # inside: the edit


def test_mask_must_be_painted_and_not_everything(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        regions.save_mask(_mask_url((100, 100), (0, 0, -1, -1)), (100, 100), tmp_path / "a.png")
    with pytest.raises(ValueError):
        regions.save_mask(_mask_url((100, 100), (0, 0, 99, 99)), (100, 100), tmp_path / "b.png")


CARD = {"facts": ["Two layers of signal-blocking fabric", "Silver latch, upright two-piece clasp"],
        "avoid": ["A curved U-shaped latch", "Visible stitching"], "size": "19 x 12 x 7 cm", "photos": []}


def test_fact_check_flags_wrong_layer_count_and_size():
    out = products.fact_checks(["Three layers of shielding.", "Measures 20 x 12 x 7 cm", "Two layers, not one."], CARD)
    texts = " ".join(c["text"] for c in out)
    assert "3 layer" in texts and "doesn't match" in texts
    assert len(out) == 2                                       # the correct line is not flagged


def test_card_prompt_restates_never_show_as_a_final_check():
    """'No stitching' alone was ignored (2026-12-08)."""
    p = products.prompt(CARD)
    assert "check the product" in p and "no visible stitching" in p and "19 x 12 x 7 cm" in p


def test_lessons_reach_prompts_and_checks():
    item = lessons.add("Chrome lip under the thumb", "Is the latch free of a lip?", guard="Latch ends flat in its frame.", product="pc_x")
    try:
        assert "Latch ends flat in its frame." in lessons.guards("pc_x")
        assert "Latch ends flat in its frame." not in lessons.guards("pc_other")   # scoped to its product
        ids = {c["id"] for c in lessons.checks("pc_x", CARD)}
        assert {"hardware-shape", "state-physics", item["id"], "fact-1", "avoid-2"} <= ids
    finally:
        lessons.remove(item["id"])


def test_review_parses_verdicts_and_marks_failures(monkeypatch, photos):
    """The reviewer turns Claude's per-check answers into pass/fail (stubbed: no network in tests)."""
    import anthropic

    class Msgs:
        def create(self, **kw):
            self.kw = kw
            ids = [l.split(":")[0].strip("- ") for l in kw["messages"][0]["content"][-1]["text"].splitlines() if l.startswith("- ")]
            body = {"checks": [{"id": i, "ok": i != "hardware-shape", "note": "lip under thumb"} for i in ids], "summary": "Latch lip."}
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=json.dumps(body))],
                                         stop_reason="end_turn", model="claude-opus-5-5")
    msgs = Msgs()
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: types.SimpleNamespace(beta=types.SimpleNamespace(messages=msgs)))
    r = review.review(photos["scene"]["id"], photos["product"]["id"], CARD, None, "a test")
    assert r["verdict"] == "fail"
    assert [c["id"] for c in r["checks"] if not c["ok"]] == ["hardware-shape"]
    assert msgs.kw["model"] == "claude-opus-5-5" and msgs.kw["output_config"]["format"]["type"] == "json_schema"
    assert review.get(photos["scene"]["id"])["verdict"] == "fail"


def _st():
    return listing.Style({})


def test_ad_words_never_cover_the_product(photos):
    """Headline on the product, badge on the lid (2026-12-08): every format and background must pass."""
    prod = Path(photos["product"]["path"])
    for scene in (None, Path(photos["scene"]["path"]), Path(photos["tall"]["path"])):
        for fmt in social.FORMATS:
            img, checks = social.compose(fmt, scene, prod, _st(), "Your car key, safely offline.", "Two layers.", "Shop now", "Free delivery")
            assert img.size == social.FORMATS[fmt]["size"]
            warn = [c["text"] for c in checks if c["level"] == "warn"]
            assert not any("sit on the product" in t for t in warn), (fmt, scene, warn)
            if fmt.startswith("story"):
                assert any("safe area" in c["text"] and c["level"] == "ok" for c in checks)


def test_ad_layout_uses_the_product_box_when_known(photos):
    prod = Path(photos["product"]["path"])
    tall = Path(photos["tall"]["path"])
    box = (180 / 576, 160 / 1024, 400 / 576, 380 / 1024)
    _, c_side = social.compose("feed_1x1", tall, prod, _st(), "Your key, offline.", "", "Shop now", "", box)
    assert any(("photo on the left" in c["text"] or "fills the frame" in c["text"]) for c in c_side)
    _, c_none = social.compose("feed_1x1", tall, prod, _st(), "Your key, offline.", "", "Shop now", "", None)
    assert any("whole photo" in c["text"] for c in c_none)          # no box: never crop into the photo


def test_an_object_drawn_across_the_painted_edge_is_kept_whole(tmp_path):
    """A watch drawn half outside the painted area came out ghosted (2026-12-08)."""
    o = Image.new("RGB", (400, 400), (200, 160, 130))               # skin
    e = o.copy()
    ImageDraw.Draw(e).ellipse([150, 150, 250, 250], fill=(20, 20, 30))   # the 'watch', centred on the mask's left edge
    o.save(tmp_path / "o.png"); e.save(tmp_path / "e.png")
    m = regions.save_mask(_mask_url((400, 400), (200, 140, 300, 260)), (400, 400), tmp_path / "m.png")
    out = regions.restore_outside(tmp_path / "o.png", tmp_path / "e.png", Path(m["path"]), tmp_path / "out.png")
    a = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert (np.abs(a[200, 160] - [20, 20, 30]) < 25).all()          # left half of the object: kept, not faded
    assert (a[20, 20] == [200, 160, 130]).all()                      # far away: original


def test_product_card_gaps_name_what_pictures_would_guess():
    """B drew a standing latch loop and a white lining: the card had no open photo and no inside colour (2026-12-08)."""
    card = {"facts": ["Two layers of signal-blocking fabric"], "photos": [{"asset": "x", "part": "latch, closed"}], "size": ""}
    g = " ".join(products.gaps(card, ["Put your key inside.", "Close the lid."]))
    assert "no photo of it open" in g and "inside" in g and "outer size" in g
    full = {"facts": ["Lining inside is a warm gold champagne tone"], "photos": [{"asset": "x", "part": "latch, closed"},
            {"asset": "y", "part": "box open"}], "size": "19 x 12 x 7 cm",
            "colours": products.parse_colours("lining = #89817b")}
    assert products.gaps(full, ["Put your key inside."]) == []


def test_same_person_check_only_with_a_reference():
    ids = {c["id"] for c in lessons.checks(None, None, person_ref=True)}
    assert "same-person" in ids and "open-state" in ids
    assert "same-person" not in {c["id"] for c in lessons.checks(None, None)}


def test_quality_numbers_count_first_try_fixes_and_reports(tmp_path, monkeypatch):
    """The studio's edge (cards, lessons, checks) had no numbers behind it (2026-12-08)."""
    from app import metrics
    monkeypatch.setattr(metrics, "PATH", tmp_path / "ev.jsonl")
    log = metrics.log
    log("made", rid="r", key="step0", asset="a1", credits=7, source="run", used=True)          # used as it came
    log("made", rid="r", key="step1", asset="b1", credits=7, source="run", used=True)
    log("fixed", rid="r", key="step1", asset="b2", credits=11, source="fix", used=True)      # needed a fix
    log("made", rid="r", key="life", asset="c1", credits=7, source="run", used=True)
    log("reported", rid="r", key="life", asset="c1", problem="Latch stands up like a handle")  # never usable
    log("reviewed", asset="b2", verdict="pass", failed=[], asked=["hardware-shape"])
    log("reviewed", asset="a1", verdict="pass", failed=[], asked=["hardware-shape"])           # judged usable
    log("made", rid="r", key="step2", asset="x", credits=7, source="experiment")             # experiments don't count here
    m = metrics.summary()
    assert m["pictures"] == 3
    assert m["first_try_rate"] == round(1 / 3, 3) and m["usable_rate"] == round(2 / 3, 3)
    assert m["fixes_per_picture"] == round(1 / 3, 2)
    assert m["credits"] == 32 and m["credits_per_usable"] == 16
    assert m["mistakes"][0]["title"] == "Latch stands up like a handle"


def test_near_copy_tells_an_echoed_reference_from_a_new_take(tmp_path):
    rng = np.random.default_rng(1)
    base = (rng.random((256, 256, 3)) * 255).astype("uint8")
    Image.fromarray(base).save(tmp_path / "a.png")
    Image.fromarray(np.clip(base.astype(int) + rng.integers(-6, 7, base.shape), 0, 255).astype("uint8")).save(tmp_path / "b.png")
    Image.fromarray((rng.random((256, 256, 3)) * 255).astype("uint8")).save(tmp_path / "c.png")
    assert regions.near_copy(tmp_path / "a.png", tmp_path / "b.png")
    assert not regions.near_copy(tmp_path / "a.png", tmp_path / "c.png")



def test_hands_lesson_counts_hands():
    """Three hands on one box in an experiment picture (2026-12-08)."""
    assert "at most two, five fingers" in lessons.guards(None)
    q = next(c["question"] for c in lessons.checks(None) if c["id"] == "hands")
    assert "no more than two hands" in q



def test_military_grade_is_a_claim_that_needs_proof():
    """'Three layers of military-grade shielding' passed the claim check in the first ad batch (2026-12-08)."""
    assert any("Grade or test claim" in c["text"] for c in listing.text_checks(["Military-grade shielding."]))


def _clip(path, kind, secs=4, fps=24):
    """A synthetic clip: a textured product moving smoothly over a textured background, with one fault."""
    import cv2
    rng = np.random.default_rng(0)
    bg = cv2.resize(rng.integers(60, 200, (18, 32, 3)).astype(np.uint8), (640, 360), interpolation=cv2.INTER_CUBIC)
    prod = cv2.resize(np.random.default_rng(5).integers(0, 255, (10, 14, 3)).astype(np.uint8), (140, 100), interpolation=cv2.INTER_NEAREST)
    other = cv2.resize(np.random.default_rng(9).integers(0, 255, (10, 14, 3)).astype(np.uint8), (140, 100), interpolation=cv2.INTER_NEAREST)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (640, 360))
    for i in range(secs * fps):
        t = i / fps
        f = bg.copy()
        x = int(200 + 40 * t)
        p = other if kind == "morph" and t >= 2.0 else cv2.resize(prod, (200, 70)) if kind == "stretch" and t >= 2.0 else prod
        f[120:120 + p.shape[0], x:x + p.shape[1]] = p
        if kind == "flicker" and abs(t - 1.5) < 0.09:
            f = np.clip(f.astype(int) + 60, 0, 255).astype(np.uint8)
        if kind == "hand" and 1.0 <= t < 2.5:       # a skin-toned hand rests over the product, then leaves
            f[110:200, x + 20:x + 120] = (95, 135, 195)
        if kind == "cut" and t >= 2.0:
            f = cv2.resize(np.random.default_rng(3).integers(60, 200, (18, 32, 3)).astype(np.uint8), (640, 360), interpolation=cv2.INTER_CUBIC)
        out.write(f)
    out.release()
    first = bg.copy()
    first[120:220, 200:340] = prod
    cv2.imwrite(str(path.with_suffix(".png")), first)
    return path


def test_motion_check_finds_morphs_jumps_and_flicker_at_the_right_time(tmp_path):
    """AI clips melt or swap the product mid-move (a real Gen-4.5 headphone clip turned into one cup and cut at
    0.8-1.0 s on 'slow push-in'): the check must say what and when, and stay quiet on a clean clip."""
    from app import vcheck
    box = (200 / 640, 120 / 360, 340 / 640, 220 / 360)
    res = {k: vcheck.check(_clip(tmp_path / f"{k}.mp4", k), tmp_path / f"{k}.png", box, tmp_path / f"{k}.jpg")
           for k in ("ok", "morph", "stretch", "flicker", "cut")}
    warn = lambda k: [c for c in res[k]["checks"] if c["level"] == "warn"]
    assert res["ok"]["verdict"] == "ok" and not warn("ok")
    for k in ("morph", "stretch"):
        assert any("changes shape" in c["text"] and abs(c["t"] - 2.0) < 0.3 for c in warn(k)), k
    assert any("flickers" in c["text"] for c in warn("flicker")) and not any("jump" in c["text"] for c in warn("flicker"))
    assert any("Sudden jump" in c["text"] and abs(c["t"] - 2.0) < 0.3 for c in warn("cut"))
    assert (tmp_path / "morph.jpg").exists()
    assert any("Starts on your picture" in c["text"] for c in res["ok"]["checks"])


def test_a_hand_on_the_product_is_never_called_fine(tmp_path):
    """A car key stuck to the fingers and a latch that slid as one block both came out 'ok' from the motion check
    and were reported as passed (2026-12-08). A clip with a hand on the product must ask a person to watch it."""
    from app import vcheck
    box = (200 / 640, 120 / 360, 340 / 640, 220 / 360)
    r = vcheck.check(_clip(tmp_path / "hand.mp4", "hand"), None, box)
    hand = [c for c in r["checks"] if "hand is on or over the product" in c["text"]]
    assert r["verdict"] == "check" and hand and abs(hand[0]["t"] - 1.0) < 0.3
    assert not any("keeps its look" in c["text"] for c in r["checks"])
    clean = vcheck.check(_clip(tmp_path / "ok.mp4", "ok"), None, box)
    assert not any("hand is on" in c["text"] for c in clean["checks"])
    frames = [(t / 6, None, None) for t in range(12)]
    blip = [{"t": t / 6, "box": list(box)} for t in range(12)]
    import numpy as _np
    col = _np.zeros((180, 320, 3), _np.uint8)
    hand = col.copy(); hand[60:110, 100:170] = (95, 135, 195)
    fr = [(t / 6, None, hand if t < 2 else col) for t in range(12)]    # skin for 0.2 s only: not a hand
    assert vcheck._handling([(t, _np.zeros((180, 320), _np.float32), c) for t, _, c in fr], blip) == []


def test_hand_actions_get_physics_and_the_parts_facts_in_the_video_prompt(monkeypatch):
    """The video model got only the shot sentence: no physics, nothing about the latch's two halves (2026-12-08)."""
    from app import recipes
    card = {"facts": ["Latch: two flat chrome halves, upper clasp on the lid, lower plate on the base",
                      "Lining: soft warm grey"]}
    monkeypatch.setattr(recipes.products, "get", lambda cid: card)
    f = {"product_name": "Key box", "product_card": "pc_x"}
    p = recipes._video_prompt({"text": "A man's hand rests on the fastened latch", "camera": "Static"}, f)
    assert "Real-world physics" in p and "two flat chrome halves" in p and "warm grey" not in p
    q = recipes._video_prompt({"text": "The closed box on a console", "camera": "Static"}, f)
    assert "Real-world physics" not in q and "chrome halves" not in q
    w = " ".join(recipes.shot_warnings("a man's hand drops a car key into the open box"))
    assert "stick to the fingers" in w
    assert "can't work small mechanisms" in " ".join(recipes.shot_warnings("the hand presses the silver latch flat"))
    assert not recipes.shot_warnings("The grey key box on a console, the lid is shut and the silver latch is fastened flat")


def test_ad_report_parsing_reads_meta_and_korean_exports():
    from app import perf
    meta = ("Reporting starts,Ad name,Impressions,Link clicks,Amount spent (USD),Purchases\n"
            "2026-12-01,TEST-abc123-S1H1-1x1,\"12,000\",120,$45.10,3\n")
    rows, _ = perf.parse(meta)
    assert rows == [{"name": "TEST-abc123-S1H1-1x1", "impressions": 12000.0, "clicks": 120.0, "spend": 45.1, "conversions": 3.0}]
    ko = "광고 이름\t노출\t링크 클릭\t지출 금액 (KRW)\nTEST-abc123-S2H1-9x16\t5,000\t40\t₩30,000\n"
    rows, _ = perf.parse(ko)
    assert rows[0]["impressions"] == 5000 and rows[0]["clicks"] == 40 and rows[0]["spend"] == 30000


def test_a_winner_is_called_only_with_enough_data():
    """Results must not crown a headline on a handful of clicks (dummy numbers)."""
    from app import perf
    ads = [{"slot": f"ad_{i}", "scene": "a1", "scene_n": 1, "hook_n": h, "hook": f"Hook {h}", "format": "feed_1x1"}
           for i, h in enumerate((1, 2))]
    big = {"ad_0": {"impressions": 8000, "clicks": 80, "spend": 40, "conversions": 0},
           "ad_1": {"impressions": 8000, "clicks": 160, "spend": 40, "conversions": 0}}
    a = perf.analyse(big, ads)
    calls = {r["key"]: r["call"] for r in a["by"]["hook"]}
    assert calls == {"2": "winner", "1": "behind"} and "wins" in " ".join(a["insights"])
    nb = perf.next_batch(a, {"hooks": "Hook one\nHook two", "scenes": ["a1"]})
    assert nb["hooks"] == "Hook two" and nb["dropped_hooks"] == ["Hook one"]
    small = {"ad_0": {"impressions": 300, "clicks": 3, "spend": 2, "conversions": 0},
             "ad_1": {"impressions": 300, "clicks": 9, "spend": 2, "conversions": 0}}
    a = perf.analyse(small, ads)
    assert all(r["call"] == "too early" for r in a["by"]["hook"]) and "too early" in " ".join(a["insights"])
    assert perf.next_batch(a, {"hooks": "Hook one\nHook two", "scenes": ["a1"]})["hooks"] == "Hook one\nHook two"


def test_script_fit_pronunciation_and_captions():
    from app import voice
    long = "Your car key talks to thieves all night long. Thorne & Vale keeps it quiet with two layers of shielding."
    w = voice.fit(long, 6)
    assert w["level"] == "warn" and "cut about" in w["text"]
    assert voice.fit(long, 20)["level"] == "ok"
    mid = voice.fit("Your car key talks to thieves. Keep it quiet tonight.", 5.4)
    assert mid["level"] in ("check", "ok") and (mid["speed"] is None or 1.0 < mid["speed"] <= 1.15)
    assert voice.fit("차 키가 도둑과 대화합니다.", 5)["lang"] == "ko"
    said = voice.pronounce("THORNE & VALE keeps it. Thorne & Valery stays.", "Thorne & Vale = Thorn and Vale")
    assert said.startswith("Thorn and Vale keeps it.") and "Thorne & Valery" in said       # whole words only
    cs = voice.cues(long, 0.4, 6.0)
    assert cs[0][0] == 0.4 and abs(cs[-1][1] - 6.4) < 0.05 and all(len(l) <= 34 for c in cs for l in c[2].split("\n"))
    assert voice.srt(cs).startswith("1\n00:00:00,400 --> ")


def test_film_sound_is_levelled_to_minus_14_lufs(tmp_path):
    """Quiet or loud mixes get turned down or up by every platform; the finished film is set to -14 LUFS."""
    import subprocess
    from app import voice
    src = tmp_path / "quiet.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x568:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-af", "volume=0.03", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True)
    lv = voice.normalise(src, tmp_path / "level.mp4")
    assert lv["before"] < -30 and abs(lv["after"] + 14) <= 1.0 and lv["peak"] <= -0.5
    assert voice.loudness_check(lv)["level"] == "ok"


def test_captions_never_draw_empty_boxes_for_korean():
    """The bundled caption font has no Hangul: Korean captions would have been empty boxes (2026-12-08)."""
    from app import voice
    jost = Path(__file__).resolve().parent.parent / "app" / "fonts" / "Jost-Regular.ttf"
    assert voice.covers(jost, "Your car key") and not voice.covers(jost, "차 키")
    font, note = voice.caption_font("차 키를 안전하게.", jost)
    assert font != jost and note                          # a Korean font, or no burn-in and only the SRT
    if font:
        assert voice.covers(font, "차 키를 안전하게.")
    assert voice.caption_font("Your car key.", jost) == (jost, "")
    ja = voice.cues("車のキーを、安全にオフラインへ。今夜から。", 0.4, 4.0)
    assert all(len(l) <= 16 for c in ja for l in c[2].split("\n"))


def test_translation_keeps_brand_names_and_drops_unasked_languages(monkeypatch):
    import anthropic
    from app import voice
    seen = {}

    class Msgs:
        def create(self, **kw):
            seen["prompt"] = kw["messages"][0]["content"]
            body = {"versions": [{"lang": "ko", "script": "Thorne & Vale이 차 키를 지켜요."}, {"lang": "xx", "script": "?"}]}
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=json.dumps(body))], stop_reason="end_turn")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: types.SimpleNamespace(beta=types.SimpleNamespace(messages=Msgs())))
    out = voice.translate("Thorne & Vale keeps your key quiet.", ["ko"], 6, ["Thorne & Vale"])
    assert out == [{"lang": "ko", "script": "Thorne & Vale이 차 키를 지켜요."}]
    assert "Thorne & Vale" in seen["prompt"] and "Do not add claims" in seen["prompt"]


def test_camera_move_is_read_from_the_brief():
    from app import motion_stats as ms
    assert ms.camera_of({"prompt": "Slow cinematic push-in on headphones"}) == "Push in"
    assert ms.camera_of({"prompt": "Smooth orbit around a perfume bottle"}) == "Orbit"
    assert ms.camera_of({"prompt": "x", "camera": "Orbit right"}) == "Orbit"
    assert ms.camera_of({"prompt": "A bottle on a table"}) == "Unstated"


def _wide_clip(path, textured=True, fps=24, secs=4):
    import cv2
    W, H = 1280, 720
    bg = cv2.resize(np.random.default_rng(0).integers(60, 200, (18, 32, 3)).astype(np.uint8), (W, H), interpolation=cv2.INTER_CUBIC)
    prod = np.zeros((200, 200, 3), np.uint8)
    prod[:] = (255, 0, 255)
    if textured:
        t = cv2.resize(np.random.default_rng(5).integers(0, 255, (10, 10)).astype(np.uint8), (200, 200), interpolation=cv2.INTER_NEAREST)
        prod[:, :, 0] = np.maximum(t, 210)
        prod[:, :, 1] = np.minimum(t, 40)
        prod[:, :, 2] = np.maximum(t, 210)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    for i in range(secs * fps):
        f = bg.copy()
        x = int(150 + 180 * i / fps)
        f[260:460, x:x + 200] = prod
        out.write(f)
    out.release()
    first = bg.copy()
    first[260:460, 150:350] = prod
    cv2.imwrite(str(path.with_suffix(".png")), first)
    return path, (150 / W, 260 / H, 350 / W, 460 / H)


def test_a_new_shape_follows_the_product_and_never_cuts_it(tmp_path):
    """A centre crop of a wide film cuts a product that moves to the side; the new frame follows it, and when the
    product can't be followed (a flat colour tracker loses) the whole picture goes on a blurred fill (2026-12-08)."""
    import cv2
    from app import reframe, vcheck
    src, box = _wide_clip(tmp_path / "wide.mp4")
    r = vcheck.check(src, src.with_suffix(".png"), box)
    path = [(x["t"], x["box"], x["prev"]) for x in r["track"]]
    p = reframe.render(src, tmp_path / "sq.mp4", (1080, 1080), path)
    assert p["mode"] == "follow"
    cap = cv2.VideoCapture(str(tmp_path / "sq.mp4"))
    n = 0
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        m = (fr[:, :, 1] < 70) & (fr[:, :, 0] > 190) & (fr[:, :, 2] > 190)
        xs = np.where(m.any(0))[0]
        assert len(xs) and xs.min() > 10 and xs.max() < fr.shape[1] - 10, n      # whole product inside, every frame
        n += 1
    assert n >= 90
    assert reframe.render(src, tmp_path / "tall.mp4", (1080, 1920), path)["mode"] == "fill"      # would keep 32%: fill
    assert reframe.render(src, tmp_path / "x.mp4", (1080, 1080), None)["mode"] == "fill"         # unknown: fill
    flat, fbox = _wide_clip(tmp_path / "flat.mp4", textured=False)
    rf = vcheck.check(flat, flat.with_suffix(".png"), fbox)
    assert reframe.render(flat, tmp_path / "f.mp4", (1080, 1080), [(x["t"], x["box"], x["prev"]) for x in rf["track"]])["mode"] == "fill"


def _product_scene(tmp_path, present=True):
    import cv2
    prod = cv2.resize(np.random.default_rng(5).integers(0, 255, (12, 16, 3)).astype(np.uint8), (480, 360), interpolation=cv2.INTER_NEAREST)
    photo = np.full((800, 800, 3), 245, np.uint8)
    photo[220:580, 160:640] = prod
    cv2.imwrite(str(tmp_path / "photo.png"), photo)
    scene = cv2.resize(np.random.default_rng(1).integers(60, 200, (18, 18, 3)).astype(np.uint8), (1024, 1024), interpolation=cv2.INTER_CUBIC)
    if present:
        M = cv2.getPerspectiveTransform(np.float32([[0, 0], [480, 0], [480, 360], [0, 360]]),
                                        np.float32([[300, 420], [640, 440], [620, 700], [290, 680]]))
        w = cv2.warpPerspective(prod, M, (1024, 1024))
        m = cv2.warpPerspective(np.full((360, 480), 255, np.uint8), M, (1024, 1024))
        scene[m > 0] = w[m > 0]
    cv2.imwrite(str(tmp_path / "scene.png"), scene)
    return tmp_path / "photo.png", tmp_path / "scene.png"


def test_product_is_found_locally_only_when_sure(tmp_path):
    """Marking the product by hand on every still was the price of full-frame ads and reshaping: a free local match
    finds it when the picture carries the product's own marks, and says so when it can't (no guessing)."""
    from app import locate
    photo, scene = _product_scene(tmp_path)
    r = locate.find(photo, scene)
    truth = (290 / 1024, 420 / 1024, 640 / 1024, 700 / 1024)
    assert r["sure"] and all(abs(a - b) < 0.02 for a, b in zip(r["box"], truth))
    photo, empty = _product_scene(tmp_path, present=False)
    r = locate.find(photo, empty)
    assert not r["sure"] and r["box"] is None and "by hand" in r["why"]


def test_a_persons_mark_is_never_overwritten_by_an_automatic_one(tmp_path):
    from app import review
    review.mark_box("as_test_box", [0.1, 0.1, 0.5, 0.5])
    assert review.mark_box("as_test_box", [0.6, 0.6, 0.9, 0.9], by="auto-local") == (0.1, 0.1, 0.5, 0.5)
    assert review.box_source("as_test_box") == "person"
    review.mark_box("as_test_box2", [0.2, 0.2, 0.6, 0.6], by="auto-claude")
    assert review.box_source("as_test_box2") == "auto-claude"
    review.mark_box("as_test_box2", [0.3, 0.3, 0.7, 0.7])
    assert review.box_source("as_test_box2") == "person" and review.marked_box("as_test_box2") == (0.3, 0.3, 0.7, 0.7)


def test_shot_wording_that_breaks_stills_is_flagged():
    """'The latch hangs undone' drew a hanging U-loop; 'closes the lid and fastens the latch' drew a half-closed lid
    with the latch done up (real keyframes, 2026-12-08)."""
    from app import recipes
    shots = recipes.parse_shots("A hand drops the key in; the latch hangs undone // Static\n"
                                "The hand closes the lid and fastens the silver latch // Static\n"
                                "The closed box on a console, morning light // Push in")
    assert "hanging" in " ".join(shots[0]["warnings"]) and "half-closed" in " ".join(shots[1]["warnings"])
    assert shots[2]["warnings"] == []


def test_subtle_colours_are_measured_not_described_with_loud_words(tmp_path):
    """'Warm, slightly gold champagne' turned a warm-grey lining (#89817b) tan (#a38972) in a real still (2026-12-08)."""
    card = {"facts": ["The lining inside the lid is a warm, slightly gold champagne tone"], "photos": [], "size": "19 x 12 x 7 cm"}
    assert any("too yellow" in w for w in products.colour_warnings(card))
    name = products.colour_name("#89817b")
    assert "grey" in name and not any(h in name for h in ("orange", "gold", "yellow", "beige"))
    card["colours"] = products.parse_colours("lid lining = #89817b\nnonsense line")
    assert card["colours"] == [{"part": "lid lining", "hex": "#89817b", "name": name}]
    assert not products.colour_warnings(card)                     # measured: the loud word no longer matters
    assert "#89817b" in products.prompt(card) and "don't exaggerate" in products.prompt(card)
    im = Image.new("RGB", (100, 100), (200, 200, 200))
    im.paste((137, 129, 123), (20, 20, 80, 80))
    im.save(tmp_path / "p.png")
    assert products.sample_colour(tmp_path / "p.png", (0.25, 0.25, 0.75, 0.75)) == "#89817b"


def test_whole_product_photos_are_told_from_close_ups():
    """'box closed, front, latch fastened' was taken for a latch close-up, so the real closed photo wasn't used."""
    assert products.is_whole("box closed, front, latch fastened") and products.is_whole("box open, lid up")
    assert not products.is_whole("latch, closed")


def _router_case(text, camera=None, secs=5, ratio="720:1280", table=None, **kw):
    from app import router
    from app.providers import PROVIDERS
    need = router.read_need(text, camera, secs, ratio, **kw)
    return router.choose(need, PROVIDERS, table=table or [], usable=lambda p: p.id != "mock")


def test_the_router_reads_the_shot_and_picks_a_model_that_can_do_it():
    """Gen-4.5 broke hand physics and push-ins on real clips (2026-12-08); people don't know the models, so the
    studio picks per shot and says why."""
    calm = _router_case("The closed grey key box on a console")
    hands = _router_case("A man's hand drops a car key into the open box")
    assert not calm["need"]["hands"] and hands["need"]["hands"]
    assert hands["pick"]["model"] != "gen4.5" and hands["pick"]["risk"] < next(
        o["risk"] for o in hands["options"] if o["model"] == "gen4.5")
    assert "person or hand acts" in hands["why"]
    assert calm["pick"]["credits"] <= min(o["credits"] for o in calm["options"]) + 1      # calm: no need to pay more
    talk = _router_case("A woman says: keep your car safe")
    assert talk["need"]["sound"] and all(o["audio"] for o in talk["options"])
    long = _router_case("Slow product reveal", secs=20)
    assert long["pick"]["model"] == "kling_4" and "always adds sound" in long["why"]
    hd = _router_case("The box on a console", ratio="1080:1920")
    assert all(o["model"] in ("veo3.1", "veo3.1_fast", "kling3.0_pro") for o in hd["options"])


def test_the_studios_own_clips_outweigh_the_starting_assumptions():
    row = lambda m, n, bad: {"model": m, "camera": "Push in", "clips": n, "problems": bad}
    before = _router_case("The box on a console", "Push in")
    assert before["pick"]["model"] != "gen4.5"
    after = _router_case("The box on a console", "Push in", table=[row("gen4.5", 20, 0)] +
                         [row(m, 20, 12) for m in ("veo3.1", "veo3.1_fast", "kling3.0_pro", "kling_4")])
    assert after["pick"]["model"] == "gen4.5" and "20 of the studio's own clips" in after["why"]


def test_priorities_and_fitting_length_and_frame():
    from app.providers import PROVIDERS
    cheap = _router_case("A man's hand drops a car key into the open box", priority="cheapest")
    safe = _router_case("A man's hand drops a car key into the open box", priority="best")
    assert cheap["pick"]["credits"] == min(o["credits"] for o in cheap["options"] if o["risk"] < 0.5)
    assert safe["pick"]["risk"] == min(o["risk"] for o in safe["options"])
    assert PROVIDERS["veo"].fit_duration(5) == 6 and PROVIDERS["kling3"].fit_ratio("image_to_video", "720:1280") == "1080:1920"
    veo = next(o for o in safe["options"] + cheap["options"] if o["model"] == "veo3.1")
    assert "makes 6 s instead of 5 s" in " ".join(veo["notes"])


def test_a_camera_move_on_a_still_keeps_the_product_whole_and_really_moves():
    """The free way to a film: no redrawing, so the product can't melt. Clamping every frame first made slides and
    tilts stall at an edge (2026-12-08): each move must travel, and the product must stay inside every frame."""
    from app.providers import still
    box = [0.196, 0.524, 0.75, 0.676]                     # a real marked box on a 768x1376 still
    W, H = 768, 1376
    bx0, by0, bx1, by1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    for cam in still.MOVES:
        frames, note = still.plan(W, H, 720, 1280, cam, 120, box)
        for cx, cy, ww in frames:
            wh = ww * 1280 / 720
            assert cx - ww / 2 >= -0.5 and cx + ww / 2 <= W + 0.5 and cy - wh / 2 >= -0.5 and cy + wh / 2 <= H + 0.5, cam
            assert cx - ww / 2 <= bx0 and cx + ww / 2 >= bx1 and cy - wh / 2 <= by0 and cy + wh / 2 >= by1, cam
        travel = max(abs(frames[-1][0] - frames[0][0]), abs(frames[-1][1] - frames[0][1]), abs(frames[-1][2] - frames[0][2]))
        if cam != "Handheld":
            assert travel > 0.02 * W, (cam, travel)
    full = still.plan(W, H, 720, 1280, "Slide sideways", 60, [0.01, 0.3, 0.99, 0.7])
    assert "pushes in instead" in full[1] or "moves less" in full[1]


def test_a_camera_move_clip_is_rendered_at_the_asked_shape_and_length(tmp_path):
    from app import media
    from app.providers import still
    im = Image.new("RGB", (768, 1376), (230, 225, 220))
    ImageDraw.Draw(im).rectangle([150, 720, 576, 930], fill=(120, 120, 125))
    im.save(tmp_path / "s.png")
    still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 3, "Push in", [0.196, 0.524, 0.75, 0.676])
    m = media.probe(tmp_path / "c.mp4")
    assert (m["width"], m["height"]) == (720, 1280) and abs(m["seconds"] - 3) < 0.15


def test_direction_catches_the_slideshow_storyboard_and_passes_a_preset():
    """The first free film looked cheap: three same-distance shots of one box, the product 8% of the frame, and
    dissolves between look-alike frames (2026-12-08). The assistant wrote those shots."""
    from app import direction, recipes
    weak = recipes.parse_shots(
        "The closed grey key box on a hallway console, morning light // Static\n"
        "On the same oak console, the open grey key box with a car key inside // Static\n"
        "Close view of the front of the closed grey key box on the console // Static")
    notes = direction.check(weak, [[0.196, 0.524, 0.75, 0.676], None, None])
    text = " ".join(n["text"] for n in notes)
    assert "same distance" in text and "Shots 1 and 2" in text and "only 8% of the frame" in text
    cut = direction.check([{"text": "Medium shot: the box", "camera": "Static"}], [[0.12, 0.41, 1.0, 0.71]])
    assert any("edge of the frame" in n["text"] for n in cut)
    for key in direction.PRESETS:
        f = direction.fill(key, "grey suede key box", {"facts": ["Latch: two flat chrome halves"]})
        shots = recipes.parse_shots(f["shots"])
        assert not [n for n in direction.check(shots, None, f["look"]) if n["level"] == "warn"], key
        assert not any(recipes.shot_warnings(s["text"]) for s in shots), key        # no hand actions video gets wrong
    assert "latch" in direction.fill("premium", "box", {"facts": ["Latch: two flat chrome halves"]})["shots"]
    run_f = {"product_name": "box", "product_photo": None, "_shots": [{"text": "Macro detail: the latch", "camera": "Static"}]}
    assert "Macro framing" in recipes._keyframe_prompt(0, run_f, {})
    assert recipes.FILM_CUT == 0


def test_a_two_line_caption_breaks_without_a_stray_backslash(tmp_path):
    """The first finished film showed "Two layers of shielding, and\\" : the line break was written as two
    backslashes and N (2026-12-08)."""
    import subprocess
    from app import voice
    assert voice.ass_text("Two layers, and\na latch") == "Two layers, and\\Na latch"
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x568:d=1", "-pix_fmt", "yuv420p",
                    str(clip)], check=True)
    voice.burn(clip, [(0.0, 1.0, "Two layers, and\na latch")], tmp_path / "o.mp4", (320, 568), None)
    ass = (tmp_path / "o.ass").read_text()
    assert "and\\Na latch" in ass and "and\\\\N" not in ass


def test_shape_versions_are_decided_shot_by_shot():
    """One macro shot sent the whole square version to a blurred fill (2026-12-08), and the shot after a boundary
    was judged by the next shot's first moment."""
    from app import reframe
    pts = lambda t0, t1, box: [(t0 + k * 0.25, box, 1.0) for k in range(int((t1 - t0) / 0.25))]
    path = pts(0, 5, [0.3, 0.45, 0.7, 0.6]) + pts(5, 10, [0.12, 0.4, 0.93, 0.7]) + pts(10, 15, [0.0, 0.2, 1.0, 0.9]) \
        + pts(15, 20, [0.05, 0.45, 0.94, 0.71])
    segs = [(0, 5, "wide"), (5, 10, "medium"), (10, 15, "detail"), (15, 20, "hero")]
    modes = [s["mode"] for s in reframe.plan_shots(1080, 1920, (1080, 1080), path, segs)]
    assert modes == ["follow", "follow", "detail", "follow"]
    assert reframe.plan(1080, 1920, (1080, 1080), path, 20)["mode"] == "fill"      # the whole film at once: fill
    big = [s["mode"] for s in reframe.plan_shots(1080, 1920, (1080, 1080), path, [(0, 5, "wide"), (10, 15, "close")])]
    assert big == ["follow", "fill"]                                                 # a close-up is never cut


def test_a_camera_move_clip_knows_exactly_where_the_product_is():
    from app.providers import still
    tr = still.track(768, 1376, "720:1280", 4, "Push in", [0.196, 0.524, 0.75, 0.676])
    assert tr and all(0 <= v <= 1 for x in tr for v in x["box"])
    w0, w1 = tr[0]["box"][2] - tr[0]["box"][0], tr[-1]["box"][2] - tr[-1]["box"][0]
    assert w1 > w0 * 1.1                                                             # pushing in: it grows


def test_music_under_a_short_voiceover_runs_to_the_end_of_the_film(tmp_path):
    """The music was cut where the voice ended: a 20 s film had 13.2 s of sound (2026-12-08)."""
    import subprocess
    from app import finishing, media
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    run("-f", "lavfi", "-i", "color=c=gray:s=320x568:d=6", "-pix_fmt", "yuv420p", str(tmp_path / "v.mp4"))
    run("-f", "lavfi", "-i", "sine=frequency=330:duration=6", str(tmp_path / "m.wav"))
    run("-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(tmp_path / "s.wav"))
    finishing.mix(tmp_path / "v.mp4", tmp_path / "o.mp4", 0.0,
                  [{"path": tmp_path / "s.wav", "kind": "voice", "volume": 1, "start": 0.4},
                   {"path": tmp_path / "m.wav", "kind": "music", "volume": 0.35}], True)
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=duration", "-of", "csv=p=0",
                          str(tmp_path / "o.mp4")], capture_output=True, text=True).stdout
    assert float(out.strip()) > 5.8


def test_a_designed_voice_is_used_by_name_and_presets_still_work(tmp_path, monkeypatch):
    """Preset voices have no accent listed, so a British narrator is designed once and then chosen by name."""
    from app import voices
    monkeypatch.setattr(voices, "FILE", tmp_path / "voices.json")
    assert voices.body("Serene") == {"type": "runway-preset", "presetId": "Serene"}
    voices.add("British narrator", "66d776fb-a9f3-4e0c-99fc-5ec1bb06cac1", "A refined British man, RP accent, calm")
    assert voices.body("British narrator") == {"type": "custom", "id": "66d776fb-a9f3-4e0c-99fc-5ec1bb06cac1"}
    assert "British narrator" in voices.names()
    from app.config import MEASURED_CREDITS
    assert MEASURED_CREDITS["voice_design"]["credits"] == 50


def test_a_close_voice_tone_keeps_the_length_and_lowers_the_music(tmp_path):
    import subprocess
    from app import media, voice
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=3", str(tmp_path / "v.mp3")], check=True)
    out = voice.tone(tmp_path / "v.mp3", tmp_path / "c.mp3", "close")
    assert abs((media.probe(out)["seconds"] or 0) - 3) < 0.2
    assert voice.MUSIC_UNDER["close"] < 0.35


def test_voice_tuning_settings_are_clamped_and_presets_fill_the_rest():
    from app import voice
    st = voice.tune_settings({"preset": "close", "speed": 3, "pitch": -1})
    assert st["speed"] == 1.15 and st["pitch"] == -1 and st["warmth"] == 2.5 and st["music"] == 0.22
    assert voice.tune_settings(None)["music"] == 0.35
    f = voice.tune_filter(voice.tune_settings({"pitch": 1, "speed": 0.9}))
    assert "asetrate" in f and "atempo=0.900" in f


def test_depth_moves_the_background_but_never_bends_the_product(tmp_path, monkeypatch):
    """Parallax bent the box's edges when its front and lid got different depths, and a loose cut-out left a ghost
    edge (2026-12-08). The marked product must match a pure camera move; what's around it must not."""
    import cv2
    from app import depth
    from app.providers import still
    monkeypatch.setattr(depth, "MODEL", tmp_path / "none.onnx")        # the stand-in depth: no model in tests
    monkeypatch.setattr(depth, "OUTPUTS", tmp_path)
    rng = np.random.default_rng(1)
    img = cv2.resize(rng.integers(40, 220, (40, 24, 3)).astype(np.uint8), (768, 1376), interpolation=cv2.INTER_CUBIC)
    img[700:950, 200:560] = cv2.resize(rng.integers(0, 255, (10, 14, 3)).astype(np.uint8), (360, 250), interpolation=cv2.INTER_NEAREST)
    cv2.imwrite(str(tmp_path / "s.png"), img)
    box = [200 / 768, 700 / 1376, 560 / 768, 950 / 1376]
    frames, _ = still.plan(768, 1376, 720, 1280, "Push in", 48, box)
    cx, cy, ww = frames[47]
    s = 720 / ww
    ref = cv2.warpAffine(img, np.float32([[s, 0, 360 - cx * s], [0, s, 640 - cy * s]]), (720, 1280), flags=cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_REFLECT)
    x0, y0, x1, y1 = (int((200 - cx) * s + 360), int((700 - cy) * s + 640), int((560 - cx) * s + 360), int((950 - cy) * s + 640))

    def last_frame_diff(use_depth):
        still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 2, "Push in", box, depth=use_depth, light=False)
        cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
        cap.set(cv2.CAP_PROP_POS_FRAMES, 47)
        ok, f = cap.read()
        d = cv2.absdiff(f, ref)
        return float(d[y0:y1, x0:x1].mean()), float(d[:max(1, y0 - 80)].mean())
    flat_prod, flat_around = last_frame_diff(False)                     # a pure camera move: only compression differs
    prod, around = last_frame_diff(True)
    assert prod < flat_prod + 1.0, (prod, flat_prod)                     # the product: exactly the camera move
    assert around > flat_around + 2, (around, flat_around)               # the room around it: moved by depth


def test_depth_starts_from_the_approved_still_and_never_tears_a_thin_object(tmp_path, monkeypatch):
    """The first frame of a push in tore a vase into blocks and bent a table corner: the depth effect was strongest
    at the start and pulled thin objects against a far wall apart (2026-12-08)."""
    import cv2
    from app import depth
    from app.providers import still
    img = np.full((1376, 768, 3), 235, np.uint8)
    img[300:700, 380:392] = 40                                         # a thin dark stem against a pale wall
    img[700:950, 200:560] = 120                                        # the product
    dmap = np.zeros((1376, 768), np.float32)                           # what the depth model gives a real vase:
    dmap[300:700, 376:396] = 1.0                                       # sharply nearer than the wall behind it
    dmap[700:, :] = 0.8
    monkeypatch.setattr(depth, "estimate", lambda image, box=None: (cv2.GaussianBlur(dmap, (0, 0), 3), "test"))
    cv2.imwrite(str(tmp_path / "s.png"), img)
    box = [200 / 768, 700 / 1376, 560 / 768, 950 / 1376]
    still.render(tmp_path / "s.png", tmp_path / "flat.mp4", "720:1280", 2, "Push in", box, depth=False, light=False)
    still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 2, "Push in", box, depth=True, light=False)
    ok, ref = cv2.VideoCapture(str(tmp_path / "flat.mp4")).read()
    cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
    ok, f0 = cap.read()
    stem = (slice(150, 700), slice(250, 520))
    assert ok and float(cv2.absdiff(f0, ref)[stem].mean()) < 0.5         # the first frame is the still, as a plain move
    cap.set(cv2.CAP_PROP_POS_FRAMES, 47)
    ok, last = cap.read()
    dark = cv2.cvtColor(last, cv2.COLOR_BGR2GRAY) < 120
    rows = [np.flatnonzero(dark[y, :]) for y in range(150, 550, 20)]
    widths = [r.max() - r.min() + 1 for r in rows if r.size]
    assert widths and max(widths) < 3 * min(widths) + 4                # the stem stays a stem: not smeared or split


def test_the_room_slides_behind_the_product_without_bending_what_stands_behind_it(tmp_path, monkeypatch):
    """A vase standing behind the box sheared where the product's held margin ended (2026-12-09): its top moved,
    its foot near the box didn't. The room must slide behind the product as one piece."""
    import cv2
    from app import depth
    from app.providers import still
    img = np.full((1376, 768, 3), 235, np.uint8)
    img[420:700, 300:312] = 40                                         # a thin stem behind the box, down to its lid
    img[700:950, 200:560] = 120                                        # the product
    img[950:, :] = 170                                                 # the table
    dmap = np.full((1376, 768), 0.2, np.float32)                       # the wall and the stem: far
    dmap[700:950, 200:560] = 0.8                                       # the product: near
    dmap[950:, :] = 0.85
    monkeypatch.setattr(depth, "estimate", lambda image, box=None: (cv2.GaussianBlur(dmap, (0, 0), 3), "test"))
    cv2.imwrite(str(tmp_path / "s.png"), img)
    box = [200 / 768, 700 / 1376, 560 / 768, 950 / 1376]
    still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 2, "Slide sideways", box, depth=True, light=False)
    cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 47)
    ok, last = cap.read()
    g = cv2.cvtColor(last, cv2.COLOR_BGR2GRAY)
    frames, _ = still.plan(768, 1376, 720, 1280, "Slide sideways", 48, box)
    cx, cy, ww = frames[47]
    s = 720 / ww
    top = int((700 - cy) * s + 640)                                    # the box's lid in this frame
    centres = []
    for y in range(top - 240, top - 6, 8):
        xs = np.flatnonzero(g[y, :] < 100)
        if xs.size:
            centres.append(xs.mean())
    assert ok and len(centres) > 10
    assert max(centres) - min(centres) < 3, (min(centres), max(centres))   # straight all the way down to the lid


def test_a_table_edge_beside_the_product_stays_straight_and_a_wall_coloured_lid_stays_on(tmp_path, monkeypatch):
    """A strip of table held with the product broke the console's front edge where it met the moving table, and a
    brightly lit lid the colour of the wall fell out of the product and was smeared (2026-12-09)."""
    import cv2
    from app import depth
    from app.providers import still
    img = np.full((1376, 768, 3), 200, np.uint8)                       # the wall
    img[950:, :] = (60, 120, 170)                                       # the table
    img[1100:1106, :] = 30                                              # the table's front edge, a straight line
    img[760:950, 200:560] = 120                                         # the box
    img[700:760, 200:560] = 200                                         # its lid, lit to the wall's colour
    dmap = np.full((1376, 768), 0.1, np.float32)
    dmap[700:950, 200:560] = 0.75
    dmap[950:, :] = np.linspace(0.75, 1.0, 1376 - 950)[:, None]         # the table comes towards the camera
    monkeypatch.setattr(depth, "estimate", lambda image, box=None: (cv2.GaussianBlur(dmap, (0, 0), 3), "test"))
    cv2.imwrite(str(tmp_path / "s.png"), img)
    box = [200 / 768, 760 / 1376, 560 / 768, 950 / 1376]                # the mark misses the lid, as by eye
    layer = depth.product_layer(tmp_path / "s.png", box, cv2.GaussianBlur(dmap, (0, 0), 3))
    assert layer[730, 380] > 0.5 and layer[1040, 380] < 0.5             # the lid is on; the table is not
    still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 2, "Push in", box, depth=True, light=False)
    cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 47)
    ok, last = cap.read()
    g = cv2.cvtColor(last, cv2.COLOR_BGR2GRAY)
    rows = []
    for x in range(40, 680, 20):
        ys = np.flatnonzero(g[:, x] < 50)
        ys = ys[ys > 640]
        if ys.size:
            rows.append(ys.mean())
    assert ok and len(rows) > 20
    steps = np.abs(np.diff(rows))
    assert steps.max() < 3, steps.max()                                 # the edge has no break anywhere along it


def test_the_studio_catches_its_own_broken_depth_clip(tmp_path, monkeypatch):
    """Three broken depth clips were found only by the user's eye (2026-12-09). With the product not held as its
    own layer, the check must see the product move; with the shift unsmoothed, it must see the tear."""
    import cv2
    from app import depth
    from app.providers import still
    rng = np.random.default_rng(3)
    img = cv2.resize(rng.integers(60, 200, (40, 24, 3)).astype(np.uint8), (768, 1376), interpolation=cv2.INTER_CUBIC)
    img[700:950, 200:560] = cv2.resize(rng.integers(0, 255, (12, 16, 3)).astype(np.uint8), (360, 250), interpolation=cv2.INTER_NEAREST)
    dmap = np.full((1376, 768), 0.2, np.float32)
    dmap[700:950, 200:560] = np.linspace(0.6, 0.9, 250)[:, None]        # a product whose top and front differ in depth
    dmap[950:, :] = 0.9
    dmap[300:700, 380:392] = 0.9                                        # and something thin, near, against the wall
    monkeypatch.setattr(depth, "estimate", lambda image, box=None: (cv2.GaussianBlur(dmap, (0, 0), 2), "test"))
    cv2.imwrite(str(tmp_path / "s.png"), img)
    box = [200 / 768, 700 / 1376, 560 / 768, 950 / 1376]
    run = lambda: (lambda st: (still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 2, "Push in", box, True, True, st), st)[1])({})
    st = run()
    assert still.depth_problem(st, still.product_drift(tmp_path / "c.mp4", tmp_path / "s.png", "720:1280", 2, "Push in", box)) == ""
    monkeypatch.setattr(depth, "product_layer", lambda image, box, d=None: None)
    st = run()
    drift = still.product_drift(tmp_path / "c.mp4", tmp_path / "s.png", "720:1280", 2, "Push in", box)
    assert still.depth_problem(st, drift) == "the product moved", drift
    monkeypatch.undo()
    monkeypatch.setattr(depth, "estimate", lambda image, box=None: (cv2.GaussianBlur(dmap, (0, 0), 2), "test"))
    monkeypatch.setattr(still, "STRETCH", 0.0)
    monkeypatch.setattr(still, "MAX_SHIFT", 0.05)
    monkeypatch.setattr(still, "DOLLY", 0.08)
    assert "torn" in still.depth_problem(run(), 0.0)


def test_beats_are_found_and_cuts_move_back_onto_them(tmp_path):
    """Cuts on the beat feel edited. A whole number of frames per beat drifted 0.3 s over 15 s at 120 BPM, and beats
    timed from the start of each window came 0.07 s early (2026-12-09)."""
    import subprocess
    from app import beats
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    run("-f", "lavfi", "-i", "sine=frequency=880:duration=0.05", str(tmp_path / "c.wav"))
    run("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.45", str(tmp_path / "g.wav"))
    (tmp_path / "l.txt").write_text("".join(f"file '{tmp_path}/c.wav'\nfile '{tmp_path}/g.wav'\n" for _ in range(30)))
    run("-f", "concat", "-safe", "0", "-i", str(tmp_path / "l.txt"), "-ar", "44100", str(tmp_path / "k.wav"))
    bt, bpm = beats.beats(tmp_path / "k.wav")
    assert abs(bpm - 120) < 1.5
    assert max(abs(x - round(x * 2) / 2) for x in bt) < 0.042           # within a frame of every click
    new = beats.snap_cuts([5.0, 5.0, 5.0], [0.5 * k for k in range(40)])
    assert new == [5.0, 5.0, 5.0]                                        # already on the beat
    new = beats.snap_cuts([4.8, 4.8], [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    assert new == [4.0, 4.0]                                             # cut back onto 4.0, then end on 8.0
    assert beats.snap_cuts([3.0], [0.0, 2.0, 4.0]) == [3.0]              # never shorter than 2.5 s


def test_a_sequence_uses_only_the_lengths_asked_for(tmp_path):
    import subprocess
    from app import finishing, media
    for n in range(2):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=24", "-f", "lavfi",
                        "-i", "sine=frequency=440", "-t", "3", "-pix_fmt", "yuv420p", "-shortest", str(tmp_path / f"{n}.mp4")], check=True)
    secs = finishing.sequence([tmp_path / "0.mp4", tmp_path / "1.mp4"], tmp_path / "o.mp4", (320, 568), 0, None, True, [2.0, 2.5])
    m = media.probe(tmp_path / "o.mp4")
    assert abs(secs - 4.5) < 0.05 and abs(m["seconds"] - 4.5) < 0.15


def test_sound_effects_only_for_what_is_seen():
    """'key box' in a product name put a key sound on every shot, and a click on a still latch close-up and whooshes
    on calm cuts sounded random to the user (2026-12-09): a sound needs something seen to make it."""
    from app import sfx
    calm = [{"text": "Wide shot: the grey suede key box on a console", "camera": "Push in"},
            {"text": "Macro detail: extreme close-up of the latch", "camera": "Static"},
            {"text": "Hero shot: the key box", "camera": "Pull back"}]
    assert sfx.plan(calm, [4.6, 4.4, 4.4]) == []                         # nothing happens, no fast move: quiet
    busy = [{"text": "A hand drops the car key into the open box", "camera": "Handheld"},
            {"text": "Close-up: the hand presses the latch shut", "camera": "Static"}]
    cues = sfx.plan(busy, [4.0, 4.0])
    assert [c["prompt"].split(",")[0] for c in cues] == ["A car key fob set down softly", "A soft", "A small metal latch clicking shut"]
    assert sfx.credits(cues) == 3


def _three_shot_ad(path):
    """A synthetic ad: a still shot, a push in, a sideways move, each a different scene, cut together."""
    import cv2
    rng = np.random.default_rng(7)
    scenes = [cv2.resize(rng.integers(30, 225, (36, 64, 3)).astype(np.uint8), (1280, 720), interpolation=cv2.INTER_CUBIC)
              for _ in range(3)]
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 568))
    plan = [(0, 36, "static"), (1, 48, "push"), (2, 48, "slide")]       # 1.5 s, 2 s, 2 s
    for k, n, move in plan:
        img = scenes[k]
        for i in range(n):
            t = i / n
            if move == "static":
                x, y, w = 480, 0, 405
            elif move == "push":
                w = 405 * (1 - 0.18 * t)
                x, y = 640 - w / 2, 360 - w * 568 / 320 / 2
            else:
                w, x, y = 380, 300 + 400 * t, 20
            h = w * 568 / 320
            m = np.float32([[320 / w, 0, -x * 320 / w], [0, 320 / w, -y * 320 / w]])
            out.write(cv2.warpAffine(img, m, (320, 568), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT))
    out.release()
    return path


def test_an_ads_structure_is_read_cuts_lengths_and_moves(tmp_path):
    """Copy an ad's structure, never its content. A same-room cut and a push in centred off the middle were
    misread at first (2026-12-09)."""
    from app import structure
    a = structure.analyse(_three_shot_ad(tmp_path / "ad.mp4"))
    assert [round(s["seconds"], 1) for s in a["shots"]] == [1.5, 2.0, 2.0], a["shots"]
    assert [s["camera"] for s in a["shots"]] == ["Static", "Push in", "Slide sideways"], a["shots"]
    sb = structure.to_storyboard(a, "grey key box")
    assert sb["shots"].count("\n") == 2 and "// Push in" in sb["shots"] and sb["lengths"] == [1.5, 2.0, 2.0]


def test_a_dissolve_counts_as_one_transition_and_a_fade_in_is_not_a_shot(tmp_path):
    """A 1950s ad that changes scene by dissolves came out as a 17 s shot plus 0.1 s slivers (2026-12-09)."""
    import cv2
    from app import structure
    rng = np.random.default_rng(11)
    a, b = (cv2.resize(rng.integers(30, 225, (18, 32, 3)).astype(np.uint8), (320, 568), interpolation=cv2.INTER_CUBIC)
            for _ in range(2))
    out = cv2.VideoWriter(str(tmp_path / "d.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 568))
    for i in range(12):                                                 # a half-second fade in from black
        out.write((a * (i / 12)).astype(np.uint8))
    for i in range(60):
        out.write(a)
    for i in range(24):                                                 # a one-second dissolve, centred at 3.5 s
        out.write(cv2.addWeighted(a, 1 - i / 24, b, i / 24, 0))
    for i in range(60):
        out.write(b)
    out.release()
    an = structure.analyse(tmp_path / "d.mp4")
    assert len(an["shots"]) == 2, an["shots"]
    assert abs(an["shots"][1]["start"] - 3.5) < 0.45, an["shots"]


def _dark_ad(path, extra_ui=False):
    """A dark watch-style ad: each still shot lights up out of black and fades back into it (dips to black), then a
    short shot after a cut; optionally a bright player screen before it and an end screen after it."""
    import cv2
    rng = np.random.default_rng(5)
    def scene():
        img = np.zeros((568, 320, 3), np.uint8)
        blob = cv2.resize(rng.integers(0, 255, (12, 8, 3)).astype(np.uint8), (160, 240), interpolation=cv2.INTER_CUBIC)
        y, x = rng.integers(60, 268), rng.integers(20, 140)
        img[y:y + 240, x:x + 160] = blob                                 # a lit object on black
        return img
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 568))
    if extra_ui:
        ui = np.full((568, 320, 3), 200, np.uint8)
        for _ in range(36):                                              # 1.5 s of a bright, still player screen
            out.write(ui)
    for _ in range(3):                                                   # three 1.5 s shots: fade up, hold, fade out
        s = scene()
        for i in range(36):
            g = min(1.0, i / 10, (35 - i) / 10)
            out.write((s * g).astype(np.uint8))
    a, b = scene(), scene()
    for i in range(18):                                                  # a cut into a 0.75 s shot that fades out
        out.write(a)
    for i in range(18):
        out.write((b * min(1.0, (17 - i) / 6)).astype(np.uint8))
    for i in range(24):
        out.write((a * min(1.0, i / 6)).astype(np.uint8))
    if extra_ui:
        for _ in range(36):
            out.write(np.full((568, 320, 3), 120, np.uint8))
    out.release()
    return path


def test_a_dark_ad_that_dips_to_black_between_shots_is_read_shot_by_shot(tmp_path):
    """A dark watch ad lights each shot out of black: frame-to-frame change stayed tiny, so 8 shots read as 4, and
    a 0.74 s macro between a cut and a dip was merged away (2026-12-09)."""
    from app import structure
    an = structure.analyse(_dark_ad(tmp_path / "w.mp4"))
    starts = [s["start"] for s in an["shots"]]
    assert len(starts) == 6, an["shots"]
    for want, got in zip([0, 1.5, 3.0, 4.5, 5.25, 6.0], starts):
        assert abs(got - want) < 0.2, an["shots"]
    # each lit shot rises out of black and falls back: copied as plain cuts it read as a slideshow (2026-12-09)
    assert [s["fade"] for s in an["shots"][:3]] == ["both", "both", "both"], an["shots"]
    assert structure.to_storyboard(an)["fades"][:3] == ["both", "both", "both"]
    assert structure.to_storyboard(structure.analyse(_three_shot_ad(tmp_path / "a.mp4")))["fades"] is None


def test_a_film_can_rise_out_of_and_fall_into_black_per_shot(tmp_path):
    import subprocess
    import cv2
    from app import finishing
    for n in range(2):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=white:size=320x568:rate=24", "-t", "3",
                        "-pix_fmt", "yuv420p", str(tmp_path / f"{n}.mp4")], check=True)
    secs = finishing.sequence([tmp_path / "0.mp4", tmp_path / "1.mp4"], tmp_path / "o.mp4", (320, 568), 0, None, False,
                              [1.2, 1.2], ["both", ""])
    cap = cv2.VideoCapture(str(tmp_path / "o.mp4"))
    lum = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        lum.append(float(f.mean()))
    assert abs(secs - 2.4) < 0.05
    assert lum[0] < 40 and lum[14] > 200 and lum[28] < 80 and min(lum[30:]) > 200, [round(x) for x in lum]
    # it falls to black only at the very end, as the ad did (0-0.33 s); ours took 0.5-0.75 s and pulsed (2026-12-09)
    assert lum[23] > 200, [round(x) for x in lum]


def test_a_free_move_fits_the_length_used_and_can_sweep_light_across(tmp_path):
    """A 5 s free clip cut to an ad's 1.1 s showed a fifth of its camera move; and the ad revealed each shot with a
    moving light, which the even still never did (2026-12-09)."""
    import cv2
    from app import media
    from app.providers import still
    rng = np.random.default_rng(4)
    img = cv2.resize(rng.integers(90, 200, (24, 14, 3)).astype(np.uint8), (720, 1280), interpolation=cv2.INTER_CUBIC)
    cv2.imwrite(str(tmp_path / "s.png"), img)
    still.render(tmp_path / "s.png", tmp_path / "c.mp4", "720:1280", 1.2, "Static", None, False, True, None, True)
    assert abs(media.probe(tmp_path / "c.mp4")["seconds"] - 1.2) < 0.1
    cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32))
    top = [float(f[:300].mean()) for f in frames]
    bottom = [float(f[-300:].mean()) for f in frames]
    assert max(bottom) > 1.5 * min(bottom)                                    # the light moves across the picture
    assert int(np.argmax(top)) < int(np.argmax(bottom))                       # from top to bottom
    # and comes to rest instead of crossing and leaving: one that left every 1.1 s shot read as a cheap flash
    whole = [float(f.mean()) for f in frames]
    assert whole[-1] >= 0.9 * max(whole), [round(x) for x in whole]


def test_a_screen_recordings_player_and_end_screens_can_be_left_out(tmp_path):
    """A phone screen recording had the player's buttons before the ad and other screens after it, each read as a
    shot (2026-12-09): the ad's own part can be given."""
    from app import structure
    p = _dark_ad(tmp_path / "w.mp4", extra_ui=True)
    whole = structure.analyse(p)
    assert len(whole["shots"]) == 8, whole["shots"]
    an = structure.analyse(p, 1.5, 8.5)
    assert len(an["shots"]) == 6 and abs(an["seconds"] - 7.0) < 0.05, an["shots"]
    import pytest
    with pytest.raises(ValueError):
        structure.analyse(p, 3.0, 3.5)


def test_light_sweeping_in_doesnt_make_a_steady_shot_handheld():
    """Highlights sliding over metal as light swept in made 5 of 30 points fit a wild move, and slow, steady watch
    shots read as handheld (2026-12-09). Only steps where most points agree count."""
    import cv2
    from app import structure
    rng = np.random.default_rng(3)
    base = cv2.resize(rng.integers(0, 255, (24, 16)).astype(np.uint8), (240, 426), interpolation=cv2.INTER_CUBIC)
    frames = []
    for i in range(24):                                                  # 2 s at 12 fps: steady, lit from black
        g = min(1.0, (i + 1) / 8)
        img = (base * g).astype(np.float32)
        if i < 8:                                                        # while it lights up, glints jump around
            for _ in range(25):
                y, x = rng.integers(10, 416), rng.integers(10, 230)
                cv2.circle(img, (int(x), int(y)), 3, 255, -1)
        frames.append((i / 12, cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)))
    assert structure.camera_move(frames, 0.0, 2.0) == "Static"


def test_a_sweeping_light_is_not_flicker_but_a_wrong_start_still_shows(tmp_path):
    """A key light sweeping across on purpose was reported as 'doesn't start on your picture' and flicker on 5 of 7
    clips (2026-12-09); the start check still has to catch a clip that starts on another picture."""
    import cv2
    from app import vcheck
    from app.providers import still
    rng = np.random.default_rng(8)
    a, b = (cv2.resize(rng.integers(40, 230, (48, 27, 3)).astype(np.uint8), (720, 1280), interpolation=cv2.INTER_CUBIC)
            for _ in range(2))
    cv2.imwrite(str(tmp_path / "a.png"), a)
    cv2.imwrite(str(tmp_path / "b.png"), b)
    still.render(tmp_path / "a.png", tmp_path / "c.mp4", "720:1280", 1.5, "Push in", None, False, True, None, True)
    plain = vcheck.check(tmp_path / "c.mp4", tmp_path / "a.png")
    assert any("doesn't start" in c["text"] or "flickers" in c["text"] for c in plain["checks"])     # what went wrong
    lit = vcheck.check(tmp_path / "c.mp4", tmp_path / "a.png", lit=True)
    assert not [c for c in lit["checks"] if c["level"] == "warn"], lit["checks"]
    wrong = vcheck.check(tmp_path / "c.mp4", tmp_path / "b.png", lit=True)
    assert any("doesn't start" in c["text"] for c in wrong["checks"]), wrong["checks"]


def test_a_still_without_the_product_marked_is_moved_without_depth(tmp_path, monkeypatch):
    """No still of a dark storyboard had its product marked, and all were moved in depth anyway: the box could bend
    with the room and the self-check, which needs the mark, passed them (2026-12-09)."""
    import asyncio
    from app import review
    from app.providers import still
    seen = []
    monkeypatch.setattr(review, "marked_box", lambda aid: None)
    monkeypatch.setattr(still, "render", lambda *a, **k: seen.append(a[6] if len(a) > 6 else k.get("depth")) or "")
    job = {"id": "job_t", "inputs": {"image": str(tmp_path / "x.png"), "asset": "as_x"},
           "params": {"duration": 5, "camera": "Push in", "used": 1.2}}
    asyncio.run(still.StillMoveProvider().submit(job))
    assert seen == [False]


def test_a_copied_ads_tempo_and_a_dark_look_choose_the_films_music(tmp_path):
    """A dark black-studio film copied from a watch ad at 130 BPM got the calm felt-piano brief every film got
    (2026-12-09)."""
    import subprocess
    from app import recipes, structure
    ad = _three_shot_ad(tmp_path / "ad.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ad), "-f", "lavfi", "-i",
                    "aevalsrc='if(lt(mod(t\\,0.5)\\,0.03)\\,sin(2*PI*1000*t)\\,0)':s=44100:d=6", "-shortest",
                    "-c:v", "copy", "-c:a", "aac", str(tmp_path / "ad_music.mp4")], check=True)
    a = structure.analyse(tmp_path / "ad_music.mp4")
    assert a["bpm"] and abs(a["bpm"] - 120) < 4, a["bpm"]
    assert structure.to_storyboard(a)["music_bpm"] == a["bpm"]
    assert structure.analyse(ad)["bpm"] is None                          # no sound, no tempo
    dark = recipes._music_brief({"look": "Dark, moody low-key studio, pure black background", "music_bpm": 129.9})
    assert "ambient" in dark and "piano" not in dark
    # no tempo and no pulse: a pulse on every beat, then staccato notes, read as cheap to the user (2026-12-09)
    assert "BPM" not in dark and "groove" not in dark
    assert recipes._music_brief({"look": "Bright and airy"}) == recipes.FINISH_MUSIC + recipes.STEADY


def test_music_that_goes_quiet_or_dull_inside_the_film_is_flagged(tmp_path):
    """A 12 s track came back as a quiet drone with one hit, no top end, fading to silence 2.5 s before the film
    ended; nothing noticed it until the user called it bad (2026-12-09)."""
    import subprocess
    from app import finishing, recipes
    def make(name, expr):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=d=12:c=pink:a=0.3,{expr}",
                        "-ar", "44100", str(tmp_path / name)], check=True)
        return tmp_path / name
    good = make("good.wav", "volume=1")
    fading = make("fade.wav", "afade=t=out:st=8:d=2")
    dull = make("dull.wav", "lowpass=f=900,lowpass=f=900,lowpass=f=900")
    assert finishing.music_problems(good, 12) == []
    assert any("silent" in w for w in finishing.music_problems(fading, 12))
    assert any("muffled" in w for w in finishing.music_problems(dull, 12))
    assert any("shorter than the film" in w for w in finishing.music_problems(good, 15))
    brief = recipes._music_brief({"look": "Dark, low-key"})
    assert "no fade-out" in brief and "bright top end" in brief and "minimal" not in brief
    for b in (brief, recipes._music_brief({"look": "Bright"})):
        assert "no staccato, no repeated pulsing notes" in b.lower() and "pulse," not in b and "punchy" not in b


def test_the_films_music_starts_at_the_tracks_steadiest_stretch(tmp_path):
    """A 16 s track rose out of silence for 5 s and faded from 12 s whatever its brief said (2026-12-09)."""
    import subprocess
    from app import finishing
    # seeded: unseeded noise moved the steadiest start between 4.0 and 5 s, failing 3 runs in 20 (2026-12-10). From 4 s
    # the fade-in is already at 80%, which is the point: no 5 s rise out of silence
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=16:c=pink:a=0.3:seed=7",
                    "-af", "afade=t=in:d=5,afade=t=out:st=12:d=4", "-ar", "44100", str(tmp_path / "m.wav")], check=True)
    off = finishing.music_window(tmp_path / "m.wav", 6.0)
    assert 4.0 <= off <= 6.5, off
    assert finishing.music_problems(tmp_path / "m.wav", 6.0, off) == []
    assert any("silent" in w for w in finishing.music_problems(tmp_path / "m.wav", 6.0, 0.0))
    # the finished film is what is checked: its own short fade in and out are not holes (2026-12-09)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=8:c=pink:a=0.3:seed=7",
                    "-af", "afade=t=in:d=0.4,afade=t=out:st=6.5:d=1.5", "-ar", "44100", str(tmp_path / "f.wav")], check=True)
    assert finishing.music_problems(tmp_path / "f.wav", 8.0, 0.0, (0.6, 1.6)) == []
    assert any("silent" in w for w in finishing.music_problems(tmp_path / "f.wav", 8.0))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:size=320x568:rate=24", "-t", "6",
                    "-pix_fmt", "yuv420p", str(tmp_path / "v.mp4")], check=True)
    finishing.mix(tmp_path / "v.mp4", tmp_path / "o.mp4", 0, [{"path": tmp_path / "m.wav", "kind": "music", "volume": 0.8,
                                                              "start": 0, "offset": off}], False)
    head = finishing._mono(tmp_path / "o.mp4")[:22050]
    assert float(np.sqrt(np.mean(head[5000:] ** 2))) > 0.02             # music from the first second, not a rise


def _studio_still(path, product=(260, 560, 820, 1180), floor=True, bright=False):
    """A dark studio still: a lit grey box with a chrome latch on black, and a lit strip of floor along the bottom."""
    import cv2
    rng = np.random.default_rng(2)
    img = np.full((1920, 1080, 3), 200 if bright else 12, np.uint8)
    if floor:
        img[1400:] = 70                                                  # the floor, lit, from side to side
    x0, y0, x1, y1 = product
    suede = cv2.resize(rng.integers(120, 160, (20, 20)).astype(np.uint8), (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC)
    img[y0:y1, x0:x1] = suede[..., None]
    lx, ly = (x0 + x1) // 2, y0 + 120                                    # the latch: bright and dark bands, like chrome
    for k in range(20):
        img[ly + k * 6: ly + k * 6 + 6, lx - 50:lx + 50] = 250 if k % 2 == 0 else 25
    cv2.imwrite(str(path), img)
    return path


def test_the_product_is_found_in_a_dark_studio_still_and_not_the_floor(tmp_path):
    """Matching against the product photo found nothing in all 7 dark-studio stills; the first try at a fallback
    took the hero shot's lit floor for the product (2026-12-09)."""
    from app import depth
    b = depth.find_in_studio(_studio_still(tmp_path / "s.png"))
    assert b, "no box"
    assert abs(b[0] - 260 / 1080) < 0.06 and abs(b[2] - 820 / 1080) < 0.06 and b[3] < 1400 / 1920, b
    assert depth.find_in_studio(_studio_still(tmp_path / "b.png", bright=True)) is None      # not a dark studio
    assert depth.find_in_studio(_studio_still(tmp_path / "c.png", product=(0, 300, 1080, 1500), floor=False)) is None


def test_polished_metal_glints_as_the_light_passes_and_suede_does_not(tmp_path):
    """Darkening a still dulled its chrome to paint; the first metal mask lit suede seams and box outlines too."""
    import cv2
    from app.providers import still
    img = cv2.imread(str(_studio_still(tmp_path / "s.png")))
    m = still.metal_mask(img)
    assert m[690:780, 500:580].mean() > 0.3                              # the latch (its highlights)
    assert m[900:1150, 300:780].mean() < 0.02 and m[540:580, 300:400].mean() < 0.05   # suede, the box's top edge
    u = (540 * 0.8 + 735 * 0.6) / (1080 * 0.8 + 1920 * 0.6)              # when the glint is over the latch
    t = (u + 0.1) / 1.2
    lit = [still._grade(img, x, True, True, 2.0)[690:780, 500:580].astype(float).mean() for x in (t, min(1.0, t + 0.45))]
    assert lit[0] > lit[1] + 10, lit
    # the glint brightens the metal's own highlights only: squares painted white round them read as stickers
    # (2026-12-09). The dark bands of the latch and the suede round it stay dark under the glint
    at = still._grade(img, t, True, True, 2.0).astype(float)
    dark_bands = at[686:692, 500:580].mean()                                # a dark band of the latch
    assert dark_bands < 40, dark_bands
    assert still.metal_mask(img)[686:692, 500:580].mean() < 0.05            # dark reflections are not lit up
    assert still.metal_mask(img)[680:686, 500:580].mean() > 0.5             # its highlights are


def test_a_film_ends_on_the_brand_logo_revealed_by_light(tmp_path):
    """Storyboard films ended on the last product shot with no brand at all (2026-12-09)."""
    import cv2
    from app import finishing, media
    logo = np.full((120, 600, 3), 255, np.uint8)
    cv2.putText(logo, "THORNE", (20, 90), cv2.FONT_HERSHEY_SIMPLEX, 3, (20, 20, 20), 8)
    cv2.imwrite(str(tmp_path / "logo.png"), logo)
    finishing.reveal_card(tmp_path / "logo.png", 540, 960, 2.0, tmp_path / "c.mp4")
    assert abs(media.probe(tmp_path / "c.mp4")["seconds"] - 2.0) < 0.1
    cap = cv2.VideoCapture(str(tmp_path / "c.mp4"))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    assert frames[0].mean() < 2 and frames[-1].max() > 180 and frames[-1].mean() < 60   # light letters on black
    # a line under the logo saying what the product is (a viewer could not tell what a film's box was for, 2026-12-13)
    under = lambda f: f[int(960 * 0.46) + 80:int(960 * 0.46) + 200].astype(float).max()
    assert under(frames[-1]) < 12                                           # nothing below the logo without a line
    finishing.reveal_card(tmp_path / "logo.png", 540, 960, 2.0, tmp_path / "d.mp4", line="Signal-blocking key box")
    cap = cv2.VideoCapture(str(tmp_path / "d.mp4")); last = None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        last = f
    assert under(last) > 120
    cols = np.nonzero(last[int(960 * 0.46) + 80:int(960 * 0.46) + 200].max((0, 2)) > 60)[0]
    assert cols.min() > 540 * 0.06 and cols.max() < 540 * 0.94 and abs((cols.min() + cols.max()) / 2 - 270) < 12   # centred, inside the frame
    finishing.reveal_card(tmp_path / "logo.png", 540, 960, 2.0, tmp_path / "e.mp4", line="A much longer closing line than usual, said in one breath, to see that it still fits")


def test_the_light_reveal_preset_carries_the_watch_ads_timing_and_lessons():
    """The watch-ad film took a day of fixes; the preset keeps them: hardware straight on, its texture macro with the
    hardware out of frame, no angled hardware, each shot's length and fade, the closing logo (2026-12-09)."""
    from app import direction, recipes
    r = direction.fill("light_reveal", "grey key box", {"facts": ["Latch: two flat chrome halves"]})
    shots = recipes.parse_shots(r["shots"])
    assert len(shots) == len(r["lengths"]) == len(r["fades"]) == 7 and r["end_card"] is True
    assert not [w for sh in shots for w in sh["warnings"]]                 # no wording the studio warns about
    assert direction.check([{"text": s["text"], "camera": s["camera"]} for s in shots], None, r["look"]) == []
    assert "straight on" in shots[1]["text"] and "out of frame" in shots[2]["text"]
    assert "ambient" in recipes._music_brief({"look": r["look"]})          # its music: no pulse
    assert direction.fill("premium", "grey key box")["lengths"] is None     # other presets keep no timing


def test_presets_read_right_for_any_product_not_only_the_key_box():
    """A mug written as "a matte teal ceramic coffee mug" became "the a matte teal…", was "closed", and sat on the key
    box's hallway console."""
    from app import direction
    for key in direction.PRESETS:
        shots = direction.fill(key, "a matte teal ceramic coffee mug with a thin gold rim")["shots"].lower()
        assert "the a " not in shots and "closed" not in shots and " open" not in shots and "hallway" not in shots, key
        assert "mug with a thin gold rim's" not in shots, key
    box = direction.fill("light_reveal", "The grey key box", {"facts": ["Latch: two flat chrome halves"]})["shots"]
    assert "the closed grey key box" in box and "the the" not in box.lower()
    assert "open, its inside" in direction.fill("reveal", "grey key box")["shots"]
    from app import recipes
    still = recipes._keyframe_prompt(0, {"product_name": "a matte teal mug",
                                         "_shots": [{"text": "Wide shot: the mug on a table.", "camera": "Static"}]}, {})
    assert "the a " not in still and "the matte teal mug" in still


def test_demo_stills_differ_by_shot_so_a_demo_storyboard_reaches_a_film(tmp_path, monkeypatch):
    """Offline, every shot's still was the same test card, so shots 2-4 were failed as copies of shot 1 and the demo
    could never be approved through to a film."""
    from PIL import Image
    from app import recipes, regions
    from app.providers import mock
    monkeypatch.setattr(mock, "OUTPUTS", tmp_path)
    ref = tmp_path / "product.png"
    im = Image.new("RGB", (600, 600), (230, 230, 226))
    im.paste((40, 118, 120), (180, 150, 420, 480)); im.paste((212, 175, 55), (180, 140, 420, 160)); im.save(ref)
    lead = "The opening frame of a film shot, one single photograph, no text: "
    outs = [mock._test_image({"id": f"j{i}", "take": 1, "params": {"prompt": lead + t, "aspect": "9:16"},
                              "inputs": {"refs": [{"path": str(ref), "person": False}]}})
            for i, t in enumerate(["Wide shot: the mug on a table", "Medium shot: the mug fills half the frame",
                                   "Macro detail: extreme close-up of the gold rim", "Hero shot: the mug centred"])]
    for o in outs[1:]:
        assert not regions.near_copy(o, outs[0], limit=recipes.ECHO_LIMIT), o
    assert Image.open(outs[0]).size == (720, 1280)


def test_demo_clips_start_on_the_still_so_the_motion_check_stays_quiet(tmp_path, monkeypatch):
    """Demo clips were colour bars, so every demo shot got "the clip doesn't start on your picture"."""
    from PIL import Image
    from app import vcheck
    from app.providers import mock
    monkeypatch.setattr(mock, "OUTPUTS", tmp_path)
    still = tmp_path / "still.png"
    im = Image.new("RGB", (720, 1280), (200, 196, 190)); im.paste((40, 118, 120), (240, 420, 480, 860)); im.save(still)
    clip = mock._test_pattern({"id": "c1", "task_type": "image_to_video", "params": {"ratio": "720:1280", "duration": 4},
                               "inputs": {"image": str(still)}})
    r = vcheck.check(clip, still)
    assert not [c for c in r["checks"] if c["level"] == "warn"], r["checks"]


def test_the_korean_table_has_no_key_twice():
    """A key written twice silently keeps only the last Korean; it happened when popups got their words."""
    import pathlib, re
    src = (pathlib.Path(__file__).resolve().parents[1] / "static" / "i18n.js").read_text()
    table = src[src.index("const KO"):src.index("const PATTERNS")]
    keys = re.findall(r"""(?:^|[{,]\s*)('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")\s*:""", table, re.M)
    seen, twice = set(), []
    for k in keys:
        (twice.append(k) if k in seen else seen.add(k))
    assert len(keys) > 300 and not twice, twice[:10]


def test_demo_music_passes_the_music_check(tmp_path, monkeypatch):
    """Demo music was a bare tone, so every demo film's finish said "Music: it sounds muffled"."""
    from app import finishing
    from app.providers import mock
    monkeypatch.setattr(mock, "OUTPUTS", tmp_path)
    out = mock._test_tone({"id": "m1", "task_type": "music", "params": {"duration": 16}, "inputs": {}})
    assert finishing.music_problems(out, 16) == []


def test_lessons_about_hardware_reach_only_products_with_hardware():
    """A mug's still prompt carried the key box's lessons: "Fastened latch: lid fully down", screws and rivets, an open
    lid's hardware. Asking for a latch's state invites a model to draw one."""
    from app import lessons
    mug = lessons.guards(None, text=lessons.about("matte teal ceramic coffee mug with a handle"))
    assert "latch" not in mug.lower() and "screws" not in mug.lower() and "Hardware" not in mug and "Nothing floats" in mug
    assert "Polished metal" in lessons.guards(None, text=lessons.about("mug with a polished steel base"))
    assert "Polished metal" not in lessons.guards(None, text=lessons.about("mug with a thin gold rim"))   # decoration, not a part
    box = lessons.guards(None, text=lessons.about("grey key box", {"facts": ["Latch: two flat chrome halves"]}))
    assert all(w in box for w in ("Fastened latch", "Screws, rivets", "Polished metal", "Hardware exactly"))
    assert lessons.guards(None) == lessons.guards(None, text=None) and "Fastened latch" in lessons.guards(None)   # unknown: all
    from app import recipes
    f = {"product_name": "matte teal mug", "_shots": [{"text": "Wide shot: the mug on a table.", "camera": "Static"}]}
    assert "latch" not in recipes._keyframe_prompt(0, f, {}).lower()


def test_the_cut_out_keeps_a_separate_piece_of_the_product_and_drops_specks(tmp_path):
    """A mug's handle, apart from its body in the photo, was cut away as noise (under 1% of the frame), so every ad
    and A+ image showed a mug without a handle."""
    import numpy as np
    from PIL import Image, ImageDraw
    from app import listing
    im = Image.new("RGB", (1200, 1200), (236, 234, 230)); d = ImageDraw.Draw(im)
    d.rectangle((380, 380, 780, 900), fill=(40, 118, 120))                    # the body
    d.arc((720, 480, 900, 760), -90, 90, fill=(40, 118, 120), width=40)       # the handle, drawn apart from it
    for x, y in ((120, 150), (1050, 300), (200, 1000)):                       # dust on the backdrop
        d.ellipse((x, y, x + 6, y + 6), fill=(90, 90, 90))
    im.save(tmp_path / "mug.png")
    _, mask, _ = listing.cutout(tmp_path / "mug.png")
    assert mask[620, 880] > 127                       # the handle's far side is product
    assert mask[153, 123] < 128 and mask[303, 1053] < 128   # the specks are not


def test_youtube_captions_never_overlap_and_recognition_keeps_every_window(monkeypatch):
    """A one-word caption padded to half a second ran into the next one, so two stacked on screen; and with
    condition_on_previous_text on, a video whose sentences came round again lost its first 30 s of captions."""
    from app import youtube
    segs = [{"start": 30.0, "end": 35.2, "text": "x", "words": [(30.0, 30.4, " the"), (30.4, 35.24, " end.")]},
            {"start": 35.24, "end": 35.3, "text": "x", "words": [(35.24, 35.3, " the")]},
            {"start": 35.38, "end": 40.4, "text": "x", "words": [(35.38, 40.4, " channel.")]}]
    lines = youtube.caption_lines(segs)
    assert all(b <= n for (_, b, _), (n, _, _) in zip(lines, lines[1:])), lines
    seen = {}

    class Model:
        def __init__(self, *a, **k): pass
        def transcribe(self, audio, **kw):
            seen.update(kw)
            return iter([]), None
    import sys, types
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(youtube, "_pcm", lambda v: None)
    youtube.transcribe("x.mp4", "en")
    assert seen.get("condition_on_previous_text") is False and seen.get("vad_filter") is True


def test_a_two_line_thumbnail_title_is_balanced():
    """"SLOW COFFEE AT / HOME" left one word on its own line."""
    from PIL import Image, ImageDraw, ImageFont
    from app import finishing, youtube
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    f = ImageFont.truetype(finishing.font_path(), 120)
    lines = youtube._wrap(d, "SLOW COFFEE AT HOME", f, 1160)
    assert len(lines) == 2 and lines == ["SLOW COFFEE", "AT HOME"], lines


def test_youtube_jump_cut_zoom_frames_every_other_stretch_closer(tmp_path):
    """The jump-cut option: the second kept stretch is framed 10% closer, the first is not."""
    import subprocess
    import cv2
    from app import youtube
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=8",
                    "-f", "lavfi", "-i", "sine=frequency=300:duration=8", "-shortest", "-pix_fmt", "yuv420p", str(src)],
                   check=True, timeout=60)
    parts = [(0.0, 3.0), (5.0, 8.0)]
    plain, zoomed = tmp_path / "a.mp4", tmp_path / "b.mp4"
    youtube.cut(src, parts, plain)
    youtube.cut(src, parts, zoomed, zoom=True)
    def frame(p, t):
        c = cv2.VideoCapture(str(p)); c.set(cv2.CAP_PROP_POS_MSEC, t * 1000); ok, f = c.read(); c.release(); return f.astype(int)
    assert abs(frame(plain, 1.0) - frame(zoomed, 1.0)).mean() < 6        # first stretch as it was
    assert abs(frame(plain, 4.5) - frame(zoomed, 4.5)).mean() > 15       # second stretch framed closer
    assert abs(youtube.seconds(zoomed) - 6.0) < 0.2


def test_youtube_highlights_find_the_lively_part_and_start_on_a_sentence(tmp_path):
    """Shorts picked for the user: the liveliest stretch (louder than the video's usual level, exclamations), each
    starting and ending on a sentence edge, never overlapping."""
    import subprocess
    from app import youtube
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=90", "-f", "lavfi",
                    "-i", "aevalsrc='(if(between(t,40,70),0.45,0.06))*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*2*t))':d=90:s=44100",
                    "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(v)], check=True, timeout=60)
    segs = []
    for k in range(0, 90, 5):                       # a sentence every 5 s; exclamations in the loud part
        text = "This is amazing, look at it!" if 40 <= k < 70 else "Here is a plain sentence about it."
        n = len(text.split())
        segs.append({"start": k + 0.5, "end": k + 4.5, "text": text,
                     "words": [(k + 0.5 + i * 4 / n, k + 0.5 + (i + 1) * 4 / n, " " + w) for i, w in enumerate(text.split())]})
    picks = youtube.highlights(v, segs, 25)
    assert picks and len(picks) <= 3
    best = max(picks, key=lambda p: p["score"])
    assert 36 <= best["start"] <= 46 and "lively voice" in best["why"] and "a question or exclamation" in best["why"]
    assert all(any(abs(p["start"] - (k + 0.5)) < 0.01 for k in range(0, 90, 5)) for p in picks)    # on a sentence start
    assert all(a["end"] <= b["start"] for a, b in zip(picks, picks[1:]))                            # no overlap


def test_silence_is_judged_against_the_recordings_own_level(tmp_path):
    """A voice recorded quietly (around -42 dB) was all "silence" to a fixed -35 dB threshold and would be cut away;
    the threshold now sits between the recording's background and its voice."""
    import subprocess
    from app import youtube
    v = tmp_path / "quiet.mp4"
    # a voice-like tone at about -42 dB for 4 s of every 6 s, and a -70 dB hiss between
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=30", "-f", "lavfi",
                    "-i", "aevalsrc='if(lt(mod(t,6),4),0.011*sin(2*PI*200*t),0.0003*(random(0)-0.5))':d=30:s=44100",
                    "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(v)], check=True, timeout=60)
    quiet = youtube.silences(v, 0.7)
    cut = sum(b - a for a, b in quiet)
    assert 8 <= cut <= 12, quiet           # the five 2 s gaps, not the voice


def test_a_word_starting_inside_a_cut_silence_stays_in_the_captions():
    """Whisper put "I" mostly inside the silence before it; judged by its middle it was dropped, so the caption and
    the Short's title read "have tried a lot…"."""
    from app import youtube
    segs = [{"start": 9.6, "end": 12.0, "text": "I have tried.",
             "words": [(9.6, 10.0, " I"), (10.0, 10.4, " have"), (10.4, 12.0, " tried.")]}]
    parts = [(0.0, 5.0), (9.88, 20.0)]               # the silence 5-10 cut, 0.12 s of breath kept
    got = youtube.remap(segs, parts)
    assert got[0]["text"] == "I have tried." and got[0]["words"][0][0] == 5.0


def test_vertical_clips_start_on_a_real_sentence_and_hashtags_skip_filler_words():
    """A clip's caption began "grinder Grind them…" (a sentence's tail the recognition split off), the post caption
    stopped after 8 words, and the only hashtag was #today."""
    from app import youtube
    segs = [{"text": "Today we talk about coffee today."}, {"text": "Coffee beans matter, fresh beans matter."}]
    tags = youtube.keywords(segs)
    assert "today" not in tags and "coffee" in tags and "beans" in tags
    clip = {"start": 4, "end": 20, "first": "Grind them to a medium size, like",
            "sentence": "Grind them to a medium size, like coarse sand."}
    assert "like coarse sand." in youtube.post_text([clip], tags)


def test_a_clip_never_starts_on_a_lowercase_sentence_tail(tmp_path):
    import subprocess
    from app import youtube
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=40", "-f", "lavfi",
                    "-i", "aevalsrc='if(between(t,5.8,18),0.5,0.05)*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*2*t))':d=40:s=44100", "-shortest",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(v)], check=True, timeout=60)
    texts = ["Hello there friends.", "grinder.", "Grind them now please.", "Pour it slowly today.", "Taste the cup now.",
             "That is all for this.", "See you all soon."]
    segs = [{"start": 1 + 5 * i, "end": 4 + 5 * i, "text": t,
             "words": [(1 + 5 * i + j * 0.4, 1.3 + 5 * i + j * 0.4, " " + w) for j, w in enumerate(t.split())]}
            for i, t in enumerate(texts)]
    for p in youtube.highlights(v, segs, 12, count=3):
        assert not p["first"].startswith("grinder"), p        # the loud stretch starts on the fragment


def test_vertical_clip_captions_are_drawn_in_one_encode_inside_the_safe_area(tmp_path):
    """Vertical clips were encoded twice (frame, then captions); now once. The captions stay clear of TikTok's
    buttons (right 17%) and its caption (bottom 28%)."""
    import subprocess
    import cv2
    from app import finishing, voice, youtube
    src = tmp_path / "black.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "lavfi", "-i", "color=c=black:s=1280x720:d=6", "-f",
                    "lavfi", "-i", "sine=frequency=300:duration=6", "-shortest", "-pix_fmt", "yuv420p", str(src)],
                   check=True, timeout=60)
    lines = [(0.0, 5.5, "A long line of caption words\nthat fills the width")]
    vf = voice.caption_filter(lines, tmp_path / "c.ass", youtube.SHORT, Path(finishing.font_path()), safe=youtube.SAFE_VERTICAL)
    out = tmp_path / "v.mp4"
    youtube.short(src, 0, 5, out, "crop", youtube.SHORT, vf)
    c = cv2.VideoCapture(str(out)); c.set(cv2.CAP_PROP_POS_MSEC, 2000); ok, fr = c.read(); c.release()
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    assert (g > 128).sum() > 2000                                         # the captions are there
    assert (g[int(h * (1 - youtube.SAFE_VERTICAL[0])):, :] > 128).sum() == 0     # none in the bottom band
    assert (g[:, int(w * (1 - youtube.SAFE_VERTICAL[2])):] > 128).sum() == 0     # none under the right-side buttons


def test_caption_styles_use_the_brand_and_light_up_the_word_being_said(tmp_path):
    """Captions in the brand's look: a box in the brand colour with ink that reads on it, or word by word with the
    word being said in the brand accent."""
    from app import finishing, voice, youtube
    segs = [{"words": [(10.0, 10.3, " Why"), (10.3, 10.5, " did"), (10.5, 10.8, " nobody"), (10.8, 11.0, " tell"),
                       (11.0, 11.3, " me?"), (12.5, 12.8, " Look")]}]
    groups = youtube.word_groups(segs, 9.5, 10)
    assert [len(g[2]) for g in groups][:2] == [3, 2] and groups[0][1] <= groups[1][0] + 1e-9   # no overlap, no gap blink
    font = Path(finishing.font_path())
    voice.caption_filter(groups, tmp_path / "w.ass", youtube.SHORT, font, safe=youtube.SAFE_VERTICAL, style="words",
                         accent="#ff3366")
    ass = (tmp_path / "w.ass").read_text()
    accent = voice._ass_colour("#ff3366")
    assert f"{{\\1c{accent}&}}WHY{{\\1c&HFFFFFF&}} DID NOBODY" in ass and f"WHY DID {{\\1c{accent}&}}NOBODY" in ass
    voice.caption_filter([(0, 2, "Hello there")], tmp_path / "b.ass", youtube.SHORT, font, box="#f4e9d8", style="box")
    style = next(l for l in (tmp_path / "b.ass").read_text().splitlines() if l.startswith("Style:")).split(",")
    assert style[3] == voice._ass_colour("#000000") and style[11] == "3"     # dark ink on a light brand box, boxed


def test_korean_speech_splits_into_sentences_and_hashtags_without_periods():
    """A real Korean recording: Whisper left out the periods, so a clip caption ran on for sentences; "때마다" was
    then taken for a sentence's end; hashtags were #계속 #넣으면 #다음 #제대 while the brand (아우름) was missed."""
    from app import youtube
    w = lambda *xs: [(i, i + 1, " " + x) for i, x in enumerate(xs)]
    sents = youtube._sentences([{"start": 0, "end": 8, "text": "x",
                                 "words": w("처음엔", "시작했어요", "그래서", "할", "때마다", "원인을", "찾아서", "막아요")}])
    assert [t for _, _, t in sents] == ["처음엔 시작했어요", "그래서 할 때마다 원인을 찾아서 막아요"]
    segs = [{"text": "제품 사진 하나만 넣으면 광고 영상이 나오고 영상을 넣으면 계속 다음 달로 계속"},
            {"text": "이름은 아우름이에요 그래서 아우름은 제대로 돌아갔을 때 제대로 프로젝트 프로젝트"}]
    tags = youtube.keywords(segs, names=["Aurum", "아우름"])
    assert tags[0] == "아우름" and {"영상", "프로젝트"} <= set(tags)
    assert not {"계속", "넣으면", "다음", "제대", "제대로"} & set(tags)


def test_speech_recognition_is_told_the_names_to_hear(monkeypatch):
    """"아우름" came out as "아우룽" and "아우룸" in one recording; given as hotwords it came out right both times."""
    import sys, types
    from app import youtube
    seen = {}

    class Model:
        def __init__(self, *a, **k): pass
        def transcribe(self, audio, **kw):
            seen.update(kw)
            return iter([]), None
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(youtube, "_pcm", lambda v: None)
    youtube.transcribe("x.mp4", "ko", hotwords=["Aurum", "아우름", " ", None, "아우름"])
    assert seen["hotwords"] == "Aurum 아우름"


def test_captions_and_crops_keep_to_the_face(tmp_path):
    """A selfie's captions sat across the mouth, a 16:9 thumbnail cut the head off, and a wide video's vertical clip
    would be cut at the middle whoever was off to one side. Face boxes here are given, as a detector reports them."""
    import numpy as np
    from PIL import Image
    from app import faces, finishing, voice, youtube
    font = Path(finishing.font_path())
    style = lambda p: next(l for l in p.read_text().splitlines() if l.startswith("Style:")).split(",")
    # a face across the lower middle of a vertical clip: captions go above the head, or below the chin if room
    voice.caption_filter([(0, 2, "와 이거 진짜")], tmp_path / "a.ass", youtube.SHORT, font, safe=youtube.SAFE_VERTICAL,
                         avoid=(0.37, 0.75))
    st = style(tmp_path / "a.ass")
    assert st[7] == "8" and int(st[10]) < 0.37 * 1920                         # top-aligned, ending above the face
    voice.caption_filter([(0, 2, "와 이거 진짜")], tmp_path / "b.ass", youtube.SHORT, font, safe=youtube.SAFE_VERTICAL,
                         avoid=(0.15, 0.40))
    st = style(tmp_path / "b.ass")
    assert st[7] == "2" and 1920 - int(st[10]) - 1920 * 0.1 > 0.40 * 1920      # under the chin, well clear of it
    # a person on the right of a wide shot: the vertical crop is centred on them
    cx, cy = faces.crop_centre((0.70, 0.30, 0.10, 0.18), (1920, 1080), youtube.SHORT)
    assert 0.74 < cx < 0.76
    box = faces.through_crop((0.70, 0.30, 0.10, 0.18), (1920, 1080), youtube.SHORT, cx, cy)
    assert box and 0.2 < box[0] < 0.5                                           # the face is inside the clip
    # a tall face in a vertical picture: the thumbnail shows the whole picture on a blurred fill
    yy, xx = np.mgrid[0:1920, 0:1080]
    frame = np.repeat((((yy // 80 + xx // 80) % 2) * 255).astype(np.uint8)[..., None], 3, axis=2)   # a big checkerboard
    youtube.thumbnail(frame, "", tmp_path / "t.jpg", face=(0.2, 0.37, 0.5, 0.4))
    t = np.asarray(Image.open(tmp_path / "t.jpg").convert("L")).astype(float)
    assert t.shape == (720, 1280) and t[:, :200].std() < 0.4 * t[:, 560:720].std()   # blurred sides, sharp middle


def test_the_face_model_ships_with_the_studio_and_loads():
    """The detector works offline from the repository's copy; a frame with no one in it has no faces."""
    import numpy as np
    from app import faces
    assert faces.MODEL.exists() and faces.MODEL.stat().st_size > 100_000
    assert faces.detect(np.full((720, 1280, 3), 128, np.uint8)) == []


def test_a_corrected_caption_replaces_its_words_and_names_what_it_taught():
    """Recognition wrote "원을" for "원인을" and "아우룸" for "아우름"; a correction replaces the line's words (spread over
    its time, so word-by-word captions keep working) and reports the new words to learn."""
    from app import youtube
    segs = [{"start": 0, "end": 4, "text": "x", "words": [(0, 1, " 아우룸은"), (1, 2, " 원을"), (2, 3, " 찾아요."), (3.5, 4, " 끝.")]}]
    got = youtube.edit_segs(segs, 0.0, 3.0, "아우름은 원인을 찾아요.")
    words = [w for _, _, w in got[0]["words"]]
    assert words == [" 아우름은", " 원인을", " 찾아요.", " 끝."] and got[0]["words"][0][0] == 0.0
    assert all(a < b for a, b, _ in got[0]["words"])
    assert youtube.new_words("아우룸은 원을 찾아요.", "아우름은 원인을 찾아요.") == ["아우름", "원인"]     # particles off


def test_captions_end_where_a_sentence_ends():
    """Split by length alone a caption read "…인스타그램용으로도 한 / 번에 뽑아줘요" and another "진짜 대박이였어요 그리고"."""
    from app import youtube
    w = lambda t0, text: [(t0 + i * 0.4, t0 + i * 0.4 + 0.35, " " + x) for i, x in enumerate(text.split())]
    text = ("와 이거 진짜 처음 제대로 돌아갔을 때 소름 돋았어요 진짜 대박이였어요 그리고 유튜브용으로 만든 영상을 "
            "틱톡이랑 인스타그램용으로도 한 번에 뽑아줘요")
    lines = [t.replace("\n", " ") for _, _, t in youtube.caption_lines([{"start": 0, "end": 12, "text": "x", "words": w(0, text)}])]
    assert lines[0].endswith("돋았어요") and lines[1] == "진짜 대박이였어요" and lines[2].startswith("그리고")
    assert lines[2].endswith("한 번에 뽑아줘요")


def test_an_ad_arranged_by_hand_keeps_its_place_and_is_still_checked(photos):
    """The layout editor: words moved by hand land where they were put, the photo can be framed by hand, and the
    checks judge the hand layout (words on the product, a story's bars) instead of trusting it."""
    prod, tall = Path(photos["product"]["path"]), Path(photos["tall"]["path"])
    box = (180 / 576, 160 / 1024, 400 / 576, 380 / 1024)
    auto = {}
    a, _ = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box, info=auto)
    same, _ = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box, adj={})
    assert np.array_equal(np.asarray(a), np.asarray(same))                  # no hand changes: the automatic ad
    moved = {}
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box,
                            adj={"words": {"x": 0.5, "y": 0.6}}, info=moved)
    assert abs(moved["block"][1] - 0.6 * 1920) <= 2 and moved["block"][1] != auto["block"][1]
    assert moved["product"] and not any(c["level"] == "warn" for c in chk), (moved, chk)
    on = {}
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "", box=box,
                            adj={"words": {"x": 0.5, "y": moved["product"][1] / 1920}}, info=on)
    hit = [c for c in chk if "sit on the product" in c["text"]]
    assert on["product"] and hit and hit[0]["level"] == "warn"              # moved onto the product: warned, not hidden
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "", box=box, adj={"words": {"x": 0.5, "y": 0.02}})
    assert any("top 14%" in c["text"] for c in chk if c["level"] == "warn")   # into the story's top bar
    framed = {}
    img, _ = social.compose("feed_1x1", tall, prod, _st(), "Slow mornings", "", box=box,
                            adj={"photo": {"zoom": 2, "cx": 0.5, "cy": 0.2}}, info=framed)
    assert framed["layout"] == "bleed" and abs(framed["photo"]["zoom"] - 2) < 1e-6 and img.size == (1080, 1080)


def test_one_hand_layout_maps_onto_every_size_inside_its_safe_area():
    adj = {"words": {"x": 0.4, "y": 0.9}, "scale": 1.2}
    for dst in social.FORMATS:
        m = social.map_adj(social.clean_adj(adj), "feed_1x1", dst)
        top, bottom = social.FORMATS[dst]["safe"]
        assert top <= m["words"]["y"] <= 1 - bottom and m["scale"] == 1.2 and m["words"]["x"] == 0.4
    assert social.clean_adj({"words": {"x": 9, "y": -3}, "scale": 7, "align": "diagonal"}) == {"words": {"x": 1, "y": 0}, "scale": 1.5}


def test_a_scene_photo_given_as_the_product_is_shown_whole_not_cut_into(photos):
    """A scene photo (a mug on a table) in the product slot came out as a strip of table with the mug gone: the
    cut-out guessed a 'product' on a backdrop that wasn't one (2026-12-10)."""
    scene = Path(photos["scene"]["path"])                     # wall, table, the grey box at (300,260)-(720,560)
    for fmt in social.FORMATS:
        img, _ = social.compose(fmt, None, scene, _st(), "Slow mornings", "", "Shop now", "")
        a = np.asarray(img.convert("RGB")).astype(int)
        box = (np.abs(a - [140, 140, 145]).sum(2) < 12).sum()   # the product's grey
        lid = (np.abs(a - [20, 20, 30]).sum(2) < 12).sum()      # and its dark band
        assert box > 3000 and lid > 600, (fmt, box, lid)


def test_talking_person_price_follows_runways_published_rule_and_never_guesses_the_setup():
    """1 credit per 3 s of video; a script adds 1 per 50 characters (at least 2). Setting up a person from a photo
    has no published price: unknown until measured, never 0."""
    from app.providers import avatar
    text = "a" * 120
    secs = avatar.seconds_for({"text": text}, {})
    e = avatar.price({"text": text}, {}, 0)
    assert e.credits == math.ceil(secs / 3) + 3
    assert avatar.price({"text": "Hi"}, {}, 0).credits == 1 + 2                           # the 2-credit minimum
    rec = avatar.price({"text": ""}, {"audio": "/x.wav", "audio_seconds": 9.0}, 0)
    assert rec.credits == 3                                                                # a recording: no script charge
    unknown = avatar.price({"text": text}, {}, None)
    assert unknown.credits is None and unknown.usd is None and "unknown" in unknown.note


def test_talking_person_requests_match_runways_documented_shapes(monkeypatch, tmp_path):
    """The avatar is made once per photo and reused; the speech is sent as text with a preset voice, or as audio."""
    import asyncio, httpx, json as js
    from app.providers import avatar
    monkeypatch.setattr(avatar, "FILE", tmp_path / "avatars.json")
    sent, polls = [], {"n": 0}

    def handler(req: httpx.Request):
        body = js.loads(req.content) if req.content else None
        sent.append((req.method, req.url.path, body))
        if req.url.path == "/v1/avatars":
            return httpx.Response(200, json={"id": "av1", "status": "PROCESSING"})
        if req.url.path == "/v1/avatars/av1":
            polls["n"] += 1
            return httpx.Response(200, json={"id": "av1", "status": "READY"})
        if req.url.path == "/v1/avatar_videos":
            return httpx.Response(200, json={"id": "task1"})
        return httpx.Response(404)
    p = avatar.AvatarProvider()
    monkeypatch.setattr(p, "_client", lambda: httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(handler)))

    async def up(c, path):
        return "runway://" + Path(path).name
    monkeypatch.setattr(p, "_upload", up)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(avatar.asyncio, "sleep", lambda s: real_sleep(0))
    job = {"inputs": {"asset": "as_photo", "image": "/p/person.png"}, "params": {"text": "Hello there.", "voice": "clara"}}
    assert asyncio.run(p.submit(job)) == "task1"
    made = next(b for m, u, b in sent if u == "/v1/avatars")
    assert made["referenceImage"] == "runway://person.png" and made["voice"] == {"type": "runway-live-preset", "presetId": "clara"} and made["personality"]
    vid = next(b for m, u, b in sent if u == "/v1/avatar_videos")
    assert vid == {"model": "gwm1_avatars", "avatar": {"type": "custom", "avatarId": "av1"},
                   "speech": {"type": "text", "text": "Hello there.", "voice": {"type": "preset", "presetId": "clara"}}}
    sent.clear()
    job2 = {"inputs": {"asset": "as_photo", "image": "/p/person.png", "audio": "/p/line.wav"}, "params": {"text": ""}}
    asyncio.run(p.submit(job2))
    assert not any(u == "/v1/avatars" for m, u, b in sent)                                 # the same person: not made again
    vid = next(b for m, u, b in sent if u == "/v1/avatar_videos")
    assert vid["speech"] == {"type": "audio", "audio": "runway://line.wav"}
    assert p.estimate("talking_video", {"text": "Hi"}, {"asset": "as_photo"}).credits == 3   # set-up already paid


def test_a_speakers_shapes_are_cut_around_the_face_not_put_on_blurred_bands(tmp_path, monkeypatch):
    """A presenter's 9:16 came out as a small landscape picture between two blurred bands (2026-12-10): the
    product rules, which never cut in deep, were used for a person. A speaker's shape is cut around the face."""
    import subprocess
    from app import faces, media, reframe
    src = tmp_path / "talk.mp4"            # landscape like the avatar clips: the 'person' is the red left half
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=544x704:d=2", "-f", "lavfi",
                    "-i", "color=c=blue:s=544x704:d=2", "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
                    "-filter_complex", "[0][1]hstack[v]", "-map", "[v]", "-map", "2:a", "-c:a", "aac", "-pix_fmt", "yuv420p",
                    str(src)], check=True)
    monkeypatch.setattr(faces, "in_video", lambda v, a, b, n=8: (0.2, 0.2, 0.15, 0.3))   # a face on the left
    out = tmp_path / "v.mp4"
    p = reframe.render_face(src, out, (1080, 1920))
    meta = media.probe(out)
    assert p["mode"] == "face" and (meta["width"], meta["height"]) == (1080, 1920) and meta.get("has_audio")
    frame = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    px = np.frombuffer(frame, np.uint8).reshape(1920, 1080, 3).astype(int)
    assert (px[:, :, 0] > 180).mean() > 0.95                   # all of it is the speaker's side: no bands, no blue
    monkeypatch.setattr(faces, "in_video", lambda v, a, b, n=8: None)
    assert reframe.render_face(src, tmp_path / "n.mp4", (1080, 1920))["mode"] != "face"   # no face: the usual rules


def test_a_talking_clip_can_keep_the_photo_as_it_is_as_its_own_person(monkeypatch, tmp_path):
    """imageProcessing 'none' is sent as Runway documents it, and makes its own person: the default one made from
    the same photo is not reused for it."""
    import asyncio, httpx, json as js
    from app.providers import avatar
    monkeypatch.setattr(avatar, "FILE", tmp_path / "avatars.json")
    avatar.remember("as_photo", "av_default")
    sent = []

    def handler(req):
        body = js.loads(req.content) if req.content else None
        sent.append((req.url.path, body))
        if req.url.path == "/v1/avatars":
            return httpx.Response(200, json={"id": "av_none", "status": "READY"})
        return httpx.Response(200, json={"id": "task2"})
    p = avatar.AvatarProvider()
    monkeypatch.setattr(p, "_client", lambda: httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(handler)))

    async def up(c, path):
        return "runway://x.png"
    monkeypatch.setattr(p, "_upload", up)
    asyncio.run(p.submit({"inputs": {"asset": "as_photo", "image": "/p/x.png"}, "params": {"text": "Hi there.", "image_processing": "none"}}))
    made = next(b for u, b in sent if u == "/v1/avatars")
    assert made["imageProcessing"] == "none"
    assert next(b for u, b in sent if u == "/v1/avatar_videos")["avatar"]["avatarId"] == "av_none"
    assert avatar.known("as_photo") == "av_default" and avatar.known("as_photo:none") == "av_none"


def test_the_logo_words_and_button_can_each_be_moved_and_each_is_checked(photos):
    """Pieces moved on their own land where they were put, stay in the frame, and a piece on the product is
    flagged even when the others are clear."""
    prod, tall = Path(photos["product"]["path"]), Path(photos["tall"]["path"])
    box = (180 / 576, 160 / 1024, 400 / 576, 380 / 1024)
    auto = {}
    social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box, info=auto)
    assert set(auto["anchors"]) >= {"text", "button"}
    a = auto["anchors"]
    moved = {}
    adj = {"parts": {"text": {"x": a["text"][0] / 1080, "y": a["text"][1] / 1920}, "button": {"x": 0.8, "y": 0.7}}}
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box, adj=adj, info=moved)
    bt = moved["parts"]["button"]
    assert abs((bt[0] + bt[2]) / 2 - 0.8 * 1080) <= 2 and abs(bt[1] - 0.7 * 1920) <= 2
    assert moved["parts"]["text"][1] == auto["parts"]["text"][1]            # the words stayed where they were
    assert not any("sit on the product" in c["text"] and c["level"] == "warn" for c in chk)
    on = {}
    p = moved["product"]
    adj["parts"]["button"] = {"x": (p[0] + p[2]) / 2 / 1080, "y": (p[1] + p[3]) / 2 / 1920}
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "", box=box, adj=adj, info=on)
    assert any("sit on the product" in c["text"] and c["level"] == "warn" for c in chk)   # only the button is on it
    t = moved["parts"]["text"]                                             # the button dragged onto the words
    _, chk = social.compose("story_9x16", tall, prod, _st(), "Slow mornings", "Warm to the last sip", box=box, info={},
                            adj={"parts": {**adj["parts"], "button": {"x": (t[0] + t[2]) / 2 / 1080, "y": (t[3] - 30) / 1920}}})
    assert any(c["text"].startswith("Two pieces overlap") and c["level"] == "warn" for c in chk)
    edge = {}
    social.compose("feed_1x1", tall, prod, _st(), "Slow mornings", "", box=box, adj={"parts": {"button": {"x": 0.99, "y": 0.99}}}, info=edge)
    r = edge["parts"]["button"]
    assert r[2] <= 1080 and r[3] <= 1080                                   # pulled back inside the frame


def test_every_screen_takes_the_shared_helpers_it_calls():
    """The 3D screen called post() without taking it from window.studio: the placement preview failed silently
    inside a timer (2026-12-11). Each separate screen file must take every shared helper it calls."""
    import pathlib, re
    shared = {"$", "esc", "api", "post", "uploadFile", "S", "openAds", "openApproval"}
    for f in (pathlib.Path(__file__).resolve().parents[1] / "static").glob("*.js"):
        src = f.read_text()
        m = re.search(r"const \{([^}]*)\} = window\.studio;", src)
        if not m:
            continue
        taken = {x.strip() for x in m.group(1).split(",")}
        defined = set(re.findall(r"(?:const|let|function)\s+([A-Za-z_$][\w$]*)", src))
        called = {n for n in shared - {"S", "$"} if re.search(rf"(?<![\w.$]){re.escape(n)}\(", src)}
        missing = called - taken - defined
        assert not missing, (f.name, missing)


def test_the_pages_load_nothing_from_other_sites():
    """The studio and the client's review page loaded their fonts from Google: blocked on a company network, and each
    page open told an outside service who opened the studio (2026-12-11). Pages and styles only use this server."""
    import pathlib, re
    static = pathlib.Path(__file__).resolve().parents[1] / "static"
    for f in list(static.glob("*.html")) + list(static.glob("*.css")):
        src = f.read_text()
        outside = re.findall(r"""(?:src|href)\s*=\s*["'](?:https?:)?//[^"']+|url\(\s*["']?(?:https?:)?//[^)"']+""", src)
        assert not outside, (f.name, outside)
    for name in ("geist-latin-400-normal.woff2", "instrument-serif-latin-400-normal.woff2"):
        assert (static / "fonts" / name).stat().st_size > 5000


def test_an_offer_is_allowed_in_ads_but_not_in_listing_images():
    """Amazon's image rule (no price or promo words) was applied to social ads: an offer badge held back all 18 ads of
    a batch (2026-12-11). Ads may carry offers; a ranking word like "cheapest" still needs proof in both."""
    from app import listing
    from app.recipes import ads
    assert any("promo" in c["text"] for c in listing.text_checks(["Summer sale, 20% off"]))
    assert ads._ad_checks(["Summer sale, 20% off"], {}) == []
    assert any("Ranking" in c["text"] for c in ads._ad_checks(["The cheapest serum"], {}))


def test_korean_claims_are_checked_like_english_ones():
    """Korean copy passed every claim check (2026-12-11): rankings, guarantees, medical claims for cosmetics and food,
    and expert endorsements are flagged; ordinary words like 최고급 or 흠집 예방 are not."""
    from app import listing
    flagged = {"국내 판매 1위 세럼": "Ranking", "최고의 비타민C 세럼": "Ranking", "주름 개선 효과 보장": "Absolute",
               "기미 제거에 효과": "Medical", "아토피 피부에 좋은": "Medical", "피부과 테스트 완료": "Expert",
               "특허 받은 포뮬러": "Certification"}
    for text, kind in flagged.items():
        assert any(c["text"].split(": ", 1)[1].startswith(kind) for c in listing.text_checks([text], "ad")), text
    for text in ("최고급 원두", "흠집 예방 코팅", "매일 아침, 열 방울"):
        assert listing.text_checks([text], "ad") == [], text


def test_a_clip_whose_motion_check_never_ran_is_not_shown_as_passed():
    """The storyboard showed a green "No glitches" for any clip without a warning, including clips whose motion check
    could not run (verdict None) (2026-12-11). Only a check that ran and passed shows the pass."""
    import pathlib, re
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    body = js[js.index("function sbClip("):js.index("function sbClip(") + 900]
    assert "'Not checked'" in body
    assert not re.search(r":\s*\['pass',\s*'[^']*'\];", body)          # the pass is no longer the catch-all


def test_a_shot_written_in_korean_gets_the_same_guards_as_in_english():
    """A shot written in Korean skipped every learnt guard: shot-size framing, risky wording, hand physics, the model
    choice for hands and the open/closed reference photos (2026-12-11)."""
    import app.main  # noqa: F401
    from app import direction, router
    from app.recipes import film
    pairs = [("A hand presses the latch then drops the key", "손이 걸쇠를 누른 뒤 열쇠를 떨어뜨린다"),
             ("Macro detail: extreme close-up of the gold rim", "매크로 디테일: 금색 테두리 클로즈업"),
             ("Wide shot of the open box on a table, window light", "창문 빛이 드는 테이블 위 열린 상자 와이드 샷"),
             ("A hand closes the lid and fastens the latch", "손이 뚜껑을 닫고 걸쇠를 잠근다")]
    for en, ko in pairs:
        assert len(film.shot_warnings(ko)) == len(film.shot_warnings(en)), ko
        assert direction.shot_size(ko) == direction.shot_size(en), ko
        assert film.shot_state(ko) == film.shot_state(en), ko
        assert router.read_need(ko).hands == router.read_need(en).hands, ko
    # only for matching: words like "열 방울" (ten drops) or "상자 뒤" (behind the box) add nothing
    assert direction.en_hints("매일 아침, 열 방울") == "매일 아침, 열 방울"
    assert film.shot_warnings("상자 뒤에 놓인 머그") == []
    assert direction.en_hints("A hand on the lid") == "A hand on the lid"


def test_scripts_and_json_are_compressed_but_media_is_not(client, tmp_path):
    """About 800 KB of scripts and styles went uncompressed on every first load (2026-12-11). Text is compressed;
    pictures and videos are not, so their range requests keep working."""
    r = client.get("/static/app.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    r = client.get("/api/jobs", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") in ("gzip", None)          # small replies may stay plain
    from PIL import Image
    import io as _io
    b = _io.BytesIO(); Image.new("RGB", (400, 400), (10, 120, 120)).save(b, "PNG")
    a = client.post("/api/assets", files={"file": ("p.png", b.getvalue(), "image/png")}).json()
    r = client.get(a["url"], headers={"Accept-Encoding": "gzip", "Range": "bytes=0-99"})
    assert r.headers.get("content-encoding") is None and r.status_code in (200, 206)


def test_headline_lines_sit_on_evenly_spaced_baselines():
    """Ad headline lines were placed by the top of their own letters: a line without tall letters ("every") rode up
    into the one above (2026-12-11). Lines now sit on evenly spaced baselines."""
    import numpy as np
    from PIL import Image
    from app import listing, social
    st = listing.Style({}, None, {})
    st.start("Ten ace mom")
    hf = st.font("serif", 80)
    f = dict(hf=hf, hl=["Ten", "ace", "mom"], sf=st.font("light", 30), sl=[], cf=st.font("text", 30),
             of=st.font("num", 26), pill_h=60, inline_offer=False)
    c = Image.new("RGB", (1080, 1080), (255, 255, 255))
    social._draw_words(c, st, f, 60, 100, 900, "left", (0, 0, 0), (255, 255, 255), (255, 255, 255), "", "", "feed_1x1")
    ink = (np.asarray(c.convert("L")) < 128).any(1)
    rows = np.where(ink)[0]
    groups = np.split(rows, np.where(np.diff(rows) > 3)[0] + 1)
    bottoms = [g.max() for g in groups[:3]]                             # no descenders: the ink ends on the baseline
    gaps = np.diff(bottoms)
    assert len(groups) >= 3 and abs(int(gaps[0]) - int(gaps[1])) <= 2, bottoms


def test_captions_move_clear_of_the_product_while_it_is_low_in_the_frame(tmp_path):
    """In the finished film the burned-in caption sat across the bottom of the mug (2026-12-11). Each caption is
    placed clear of where the product is while it shows: above it when the product is low, as usual otherwise."""
    from app import voice
    cs = [(0.0, 1.5, "A slower morning."), (1.5, 3.0, "Gold only on the rim.")]
    path = [(0.2, [0.3, 0.55, 0.7, 0.95]), (1.0, [0.3, 0.56, 0.7, 0.95]),     # low in the frame
            (2.0, [0.3, 0.10, 0.7, 0.40]), (2.8, [0.3, 0.12, 0.7, 0.42])]     # high in the frame
    spans = voice.product_spans(cs, path)
    assert spans[0] == (0.55, 0.95) and spans[1] == (0.10, 0.42)
    ass = tmp_path / "c.ass"
    voice.caption_filter(cs, ass, (720, 1280), None, avoid=spans)
    ev = [l for l in ass.read_text().splitlines() if l.startswith("Dialogue:")]
    assert "{\\an8}" in ev[0] and int(ev[0].split(",")[7]) > 0          # moved above the product
    assert "{\\an" not in ev[1] and ev[1].split(",")[7] == "0"           # the usual place, below
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "app" / "recipes" / "finish.py").read_text()
    assert "voice.product_spans(cs, path)" in src and "avoid=avoid" in src


def test_a_korean_product_name_gets_the_same_picture_rules_as_in_english():
    """"무광 청록 세라믹 머그, 얇은 골드 림" gave no rules, while the English name gave "matte" and "gold only on the
    rim", the guards from two paid experiments (2026-12-11). Korean names are read word for word into English, and
    the English words count as the person's own, so the prompt gate doesn't refuse them as uninvited objects."""
    import app.main  # noqa: F401
    from app import lessons, products, promptlint
    from app.recipes import core
    ko, en = "무광 청록 세라믹 머그, 얇은 골드 림", "a matte teal ceramic mug with a thin gold rim"
    def rules(n):
        t = products.from_name(n)
        return t[t.index("): ") + 3:] if "): " in t else t.split(": ", 1)[1]
    assert rules(ko) == rules(en)
    assert "matte" in products.from_name(ko) and "Gold only on the rim" in products.from_name(ko)
    assert "Silver only on the cap" in products.from_name("브러시드 실버 캡의 앰버 유리 세럼 병")
    assert products.english_name("Slow mornings mug") == "Slow mornings mug"
    f = {"product_name": ko}
    prompt = "Medium shot of the product on a stone counter. " + products.from_name(ko)
    assert promptlint.strays(prompt, core._own_text(f)) == []
    assert "matte" in lessons.about(ko) and "rim" in lessons.about(ko)


def test_a_safety_claim_the_product_cant_back_is_caught_and_the_sample_no_longer_makes_one():
    """The listing template's own sample called a gold-rimmed mug microwave safe, no check caught it, and the key box's
    inside view (shielding layers) was drawn for every product (2026-12-11)."""
    from app import products
    from app.recipes import amazon, registry
    gold = "a matte teal ceramic mug with a thin gold rim"
    hits = products.care_checks(["Microwave safe, dishwasher safe."], gold, None)
    assert hits and hits[0]["level"] == "warn" and "spark" in hits[0]["text"]
    assert products.care_checks(["전자레인지 사용 가능"], "무광 청록 머그, 얇은 골드 림", None)
    assert products.care_checks(["Microwave safe."], "a plain white porcelain mug", None) == []
    assert products.care_checks(["BPA-free bottle"], "a glass bottle", None)[0]["level"] == "check"
    assert products.care_checks(["BPA-free bottle"], "a glass bottle", {"facts": ["BPA-free (test report 2026)"]}) == []
    src = __import__("pathlib").Path(registry.__file__).read_text()
    assert "Microwave safe" not in src and '"toggle_on": False' in src
    f = {"product_name": gold, "features": "A: b"}
    assert amazon._checks(["Microwave safe."], f)


def test_a_macro_detail_shot_is_cropped_where_the_detail_is():
    """The square version of a "Macro detail" shot cropped around the product's middle and dropped the mug's gold rim,
    leaving a plain teal frame (2026-12-11). The crop goes where the detail is; when no crop keeps most of it, the
    whole picture is shown."""
    import numpy as np
    from app import reframe
    noise = np.random.default_rng(0).normal(0, 2, (1280, 720, 3))
    def frame(*bands):
        f = np.zeros((1280, 720, 3)); f[:] = (118, 120, 20)                       # teal
        for y0, y1 in bands:
            f[y0:y1] = (70, 160, 200)                                              # a gold band
        return np.clip(f + noise, 0, 255).astype(np.uint8)
    cx, cy, kept = reframe.detail_window([frame((90, 150))], 720, 720)
    assert cy - 360 <= 90 and cy + 360 >= 150 and kept > 0.9                       # the rim is in the square
    assert reframe.detail_window([frame()], 720, 720)[2] < reframe.DETAIL_KEEP      # nothing to keep: shown whole
    assert reframe.detail_window([frame((90, 150), (1100, 1160))], 720, 720)[2] < reframe.DETAIL_KEEP
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "app" / "reframe.py").read_text()
    assert "detail_window(frames" in src[src.index("def _render_shots"):]


def test_offline_partial_fix_always_changes_the_painted_part(tmp_path):
    """The offline partial fix drew a whole new random studio scene, so the painted corner could come back the same
    cream wall: the fix looked like it did nothing, and the partial-fix test passed or failed by luck (2026-12-12).
    It now tints the photo toward the colour asked for and hatches it, even when the photo is that colour already."""
    from app.providers import mock
    for name, colour in (("cream", (232, 224, 210)), ("blue", mock.DEMO_COLOURS["blue"]), ("black", (30, 30, 34))):
        src = tmp_path / f"{name}.png"
        Image.new("RGB", (300, 200), colour).save(src)
        job = {"id": f"e_{name}", "task_type": "photo_edit", "params": {"instruction": "make this corner blue"},
               "inputs": {"image": str(src), "mask": {"path": "m.png"}}}
        out = np.asarray(Image.open(mock.MockProvider()._make(job)).convert("RGB")).astype(int)
        assert out.shape == (200, 300, 3)                                    # same frame as the photo
        assert np.abs(out - np.array(colour)).mean() > 20, name               # visibly changed everywhere it lands


def test_camera_moves_are_read_in_korean_and_common_spellings():
    """'푸시 인', 'zoom in' and 'dolly in' were refused as unknown camera moves, though Korean mode shows 푸시 인 in the
    shot box itself (2026-12-12). Common names and the Korean labels map to the studio's moves; speed words are read;
    a bare 'orbit' asks which way instead of guessing; a typo names the closest move."""
    import pytest
    from app import recipes
    cases = {"푸시 인": "Push in", "줌인": "Push in", "dolly in": "Push in", "Push-In": "Push in", "slow push in": "Push in",
             "풀백": "Pull back", "zoom out": "Pull back", "왼쪽 오빗": "Orbit left", "arc right": "Orbit right",
             "틸트 업": "Tilt up", "옆으로 슬라이드": "Slide sideways", "truck left": "Slide sideways",
             "핸드헬드": "Handheld", "hand-held": "Handheld", "고정": "Static", "locked-off": "Static", "천천히 줌인": "Push in"}
    for words, move in cases.items():
        sh = recipes.parse_shots(f"The mug on a table // {words}")[0]
        assert sh["camera"] == move, words
    fast = recipes.parse_shots("The mug on a table // fast push in")[0]
    assert fast["camera"] == "Push in" and fast.get("speed") == "fast"
    assert "slowly" not in recipes.camera_line(fast) and "quick" in recipes.camera_line(fast)
    assert "slowly" in recipes.camera_line(recipes.parse_shots("The mug // Push in")[0])
    with pytest.raises(ValueError, match="Orbit left or Orbit right"):
        recipes.parse_shots("The mug // orbit")
    with pytest.raises(ValueError, match="Pull back"):
        recipes.parse_shots("The mug // pull bak")


def test_quality_leaves_out_demo_pictures_and_counts_unjudged_apart(tmp_path, monkeypatch):
    """The Quality page could show "100% usable, 0 credits per usable picture" on a demo: free offline pictures were
    counted, and a picture nobody complained about counted as usable (2026-12-12). Demo pictures are left out and
    counted on their own; usable means the check passed or the client approved the set; the rest is "not judged yet";
    sign-off numbers come from the approval history."""
    from app import approvals, metrics
    monkeypatch.setattr(metrics, "PATH", tmp_path / "ev.jsonl")
    monkeypatch.setattr(approvals, "PATH", tmp_path / "ap.json")
    log = metrics.log
    log("made", rid="d", key="step0", asset="m1", credits=0, provider="mock", source="run", used=True)    # offline demo
    log("reviewed", asset="m1", verdict="pass")
    log("made", rid="r", key="step0", asset="a1", credits=7, provider="runway", source="run", used=True)  # nobody judged it
    log("made", rid="r", key="step1", asset="b1", credits=7, provider="runway", source="run", used=True)  # client approved
    log("made", rid="r", key="life", asset="c1", credits=7, provider="runway", source="run", used=True)
    log("reviewed", asset="c1", verdict="fail")
    hist = [{"t": 100, "action": "submit"}, {"t": 200, "action": "ad_approve"}, {"t": 300, "action": "request_changes"},
            {"t": 400, "action": "submit"}, {"t": 500, "action": "ad_approve"}, {"t": 500 + 7200, "action": "client_approve"}]
    approvals._save({"r": {"run": "r", "history": hist, "approved": {"outputs": {"step1": "b1"}}},
                     "d": {"run": "d", "history": [{"t": 1, "action": "ad_approve"}, {"t": 2, "action": "client_approve"}],
                           "approved": {"outputs": {"step0": "m1"}}}})
    m = metrics.summary()
    assert m["pictures"] == 3 and m["demo_pictures"] == 1
    assert m["usable_rate"] == round(1 / 3, 3) and m["unjudged_rate"] == round(1 / 3, 3)
    assert m["first_try_rate"] == round(1 / 3, 3)
    so = m["signoff"]
    assert so["sent"] == 1 and so["approved"] == 1 and so["rounds"] == 2 and so["first_round_rate"] == 0
    assert so["median_hours"] == round((7700 - 200) / 3600, 1)
    # pictures logged before the provider was recorded still count as real
    log("made", rid="old", key="step0", asset="o1", credits=7, source="run", used=True)
    assert metrics.summary()["pictures"] == 4


def test_zip_names_say_project_product_and_template():
    """Every download was named '<project>_<run id>.zip' ('listing_run_ab12cd.zip' without a project), so a folder
    of them could not be told apart (2026-12-12). It is '<project>_<product>_<template>_<4 of the run id>', DRAFT_
    first until the client approves, with an ASCII twin for old browsers (the product's English name when it is written in Korean)."""
    from app.routes.runs import zip_name
    run = {"id": "run_1a2b3c", "recipe": "amazon_listing", "project_code": "SPRING-26",
           "fields": {"product_name": "a matte teal mug"}}
    assert zip_name(run, True) == ("SPRING-26_matte-teal-mug_listing_2b3c", "SPRING-26_matte-teal-mug_listing_2b3c")
    name, plain = zip_name({**run, "recipe": "ad_batch", "project_code": "봄 캠페인", "fields": {"product_name": "청록색 머그컵"}}, False)
    assert name == "DRAFT_봄-캠페인_청록색-머그컵_ad-batch_2b3c"
    assert plain.startswith("DRAFT_") and plain.endswith("_ad-batch_2b3c") and plain.isascii() and "mug" in plain.lower()
    assert zip_name({"id": "run_9f8e7d", "recipe": "storyboard_film", "fields": {}}, True) == ("storyboard_8e7d", "storyboard_8e7d")


def test_wide_banner_formats_put_the_photo_left_and_readable_words_right(tmp_path):
    """Only Meta's three sizes existed, while a Cheil media plan has Naver GFA, Google Display (1.91:1) and YouTube
    16:9 (2026-12-12). Wide formats lay the photo on the left (never cropped without the product's box) and the words
    on the right, sized to stay readable on a phone; the ad batch offers them."""
    from app import social, listing
    from app.recipes import BATCH_FORMATS
    prod = tmp_path / "p.png"
    im = Image.new("RGB", (900, 900), (245, 245, 243)); ImageDraw.Draw(im).rounded_rectangle((220, 330, 680, 640), 30, fill=(30, 120, 118)); im.save(prod)
    scene = tmp_path / "s.png"
    sc = Image.new("RGB", (1200, 900), (222, 214, 200)); ImageDraw.Draw(sc).rectangle((0, 560, 1200, 900), fill=(170, 130, 96)); sc.save(scene)
    st = listing.Style({"name": "Demo"})
    for fmt, size in (("wide_191", (1200, 628)), ("wide_16x9", (1920, 1080))):
        for sp, box in ((scene, (0.37, 0.36, 0.63, 0.62)), (scene, None), (None, None)):
            info = {}
            c, checks = social.compose(fmt, sp, prod, st, "Coffee tastes better slow.", "Glazed inside and out.", "Shop now", "Free delivery", box=box, info=info)
            assert c.size == size and info["layout"] == "side"
            assert info["block"][0] > size[0] * 0.5                       # words on the right half
            assert not [x for x in checks if x["level"] in ("warn", "fail")], checks
    assert BATCH_FORMATS["Naver / Google 1.91:1 only"] == ["wide_191"] and "wide_191" in BATCH_FORMATS["Feed, story and Naver / Google wide"]


def test_ad_looks_render_in_the_brand_colour_and_names_read_back(tmp_path):
    """Every ad looked the same (a quiet photo over words) with no choice where taste decides; the wide banners' and
    looks' ad names would not have been read back from a results file; and a landscape photo with no product mark
    left black bands above and below it in a 4:5 or story ad (2026-12-12)."""
    from app import social, listing, perf
    prod = tmp_path / "p.png"
    im = Image.new("RGB", (900, 900), (245, 245, 243)); ImageDraw.Draw(im).rounded_rectangle((220, 330, 680, 640), 30, fill=(30, 120, 118)); im.save(prod)
    scene = tmp_path / "s.png"
    sc = Image.new("RGB", (1200, 900), (222, 214, 200)); ImageDraw.Draw(sc).rectangle((0, 560, 1200, 900), fill=(170, 130, 96)); sc.save(scene)
    st = listing.Style({"name": "Demo", "accent": "#1f4e5a"})
    for look in social.LOOKS:
        for fmt in ("feed_1x1", "feed_4x5", "story_9x16"):
            st.look = look
            info = {}
            c, checks = social.compose(fmt, scene, prod, st, "Coffee tastes better slow.", "Glazed inside and out.", "Shop now", "20% off", info=info)
            assert not [x for x in checks if x["level"] in ("warn", "fail", "block")], (look, fmt, checks)
            a = np.asarray(c).astype(int)
            assert (a.max(2).max(1) < 12).sum() == 0, (look, fmt)          # no black bands
            if look in ("colour_block", "split"):
                assert (np.abs(a - [31, 78, 90]).sum(2) < 12).mean() > 0.2    # the brand colour carries the words
            if look == "sticker":
                bx = info["parts"]["offer"]
                cx, cy = (bx[0] + bx[2]) // 2, (bx[1] + bx[3]) // 2
                assert np.abs(a[cy - 2, cx - int((bx[2] - bx[0]) * 0.4)] - [31, 78, 90]).sum() < 12
    name = perf.ad_name("SPRING", "run_ab12cd", 2, 3, "wide_191", "colour_block")
    assert name == "SPRING-ab12cd-S2H3-191-CB"
    ads = [{"slot": "ad_01", "scene_n": 2, "hook_n": 3, "format": "wide_191", "look": "colour_block"},
           {"slot": "ad_02", "scene_n": 2, "hook_n": 3, "format": "wide_191", "look": "editorial"}]
    got, missed = perf.match([{"name": name, "impressions": 1000, "clicks": 10, "spend": 5, "conversions": 1},
                              {"name": "SPRING-ab12cd-S2H3-191", "impressions": 500, "clicks": 2, "spend": 2, "conversions": 0}], "run_ab12cd", ads)
    assert set(got) == {"ad_01", "ad_02"} and not missed


def test_background_objects_must_make_sense_in_prompts_and_in_the_picture_check():
    """An empty double coat hook sat against the rim of a round mirror in a hallway listing picture, where nothing could
    hang from it; the prompts asked nothing of background objects and the check looked at the product only (2026-12-12).
    Every picture prompt now asks for background objects that are whole and placed where they would be used, without
    naming any object (a named thing gets drawn), and the picture check asks about them."""
    from app import lessons, promptlint
    about = lessons.about("grey key box", {"name": "grey key box", "facts": ["Seamless grey suede, polished silver latch."]})
    g = lessons.guards(None, text=about)
    assert "placed where it would be used" in g and "person" not in g   # (a word invites the thing)
    sentence = next(x["guard"] for x in lessons.BUILTIN if x["id"] == "background-sense")
    assert promptlint.check(sentence, about, product=about) == [] and not promptlint.strays(sentence, "")
    qs = lessons.checks(None, {"name": "grey key box"})
    q = next(x for x in qs if x["id"] == "background-sense")
    assert "mounted where a person would use it" in q["question"]
    # kept ahead of the general lessons, so a long prompt trimmed from the end keeps it
    ids = [x["id"] for x in lessons.BUILTIN]
    assert ids.index("background-sense") < ids.index("stray-text")


def test_every_face_keeps_the_materials_pattern_in_prompts_and_the_check():
    """A suede lid came out plain like plastic (2026-12-12): prompts ask every face to keep the material's pattern,
    naming no object, and the picture check asks it of every picture."""
    from app import lessons, promptlint
    about = lessons.about("grey key box", {"name": "grey key box", "facts": ["Seamless grey suede."]})
    assert "large evenly lit faces too" in lessons.guards(None, text=about)
    s = next(x["guard"] for x in lessons.BUILTIN if x["id"] == "plain-face")
    assert promptlint.check(s, about, product=about) == [] and not promptlint.strays(s, "")
    assert any(x["id"] == "plain-face" for x in lessons.checks(None, {"name": "grey key box", "facts": ["Seamless grey suede."]}))
    assert not any(x["id"] == "plain-face" for x in lessons.checks(None, {"name": "matte ceramic mug"}))    # no pattern to keep


def test_a_logo_from_a_close_up_taken_turned_comes_out_level(tmp_path, monkeypatch):
    """The factory close-up was taken a little turned: the letters rose 1.7-2° to the right, and every lid the logo was
    laid on, and the teaser made from it, carried the tilt (2026-12-12). The letters are levelled when they are taken."""
    import pathlib
    from PIL import ImageDraw, ImageFont
    from app import logo
    monkeypatch.setattr(logo, "OUTPUTS", tmp_path)
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 64)

    def tilt(mask):
        """Independent of the levelling: lines through the letters' tops and bottoms, column by column (the "&" and
        the gaps left out); the steeper of the two."""
        cols = np.array([x for x in range(mask.shape[1]) if (mask[:, x] > 128).any()])
        tops = np.array([np.nonzero(mask[:, x] > 128)[0].min() for x in cols])
        bots = np.array([np.nonzero(mask[:, x] > 128)[0].max() for x in cols])
        out = []
        for e in (tops, bots):
            k = np.abs(e - np.median(e)) < 4
            out.append(np.degrees(np.arctan(np.polyfit(cols[k], e[k], 1)[0])))
        return max(out, key=abs)
    for deg in (-2.0, 1.7, 0.0):
        plain = Image.new("RGB", (1000, 400), (165, 165, 163))
        ImageDraw.Draw(plain).text((80, 160), "THORNE & VALE", font=font, fill=(70, 68, 64))
        photo = plain.rotate(deg, Image.BICUBIC, fillcolor=(165, 165, 163))
        p = tmp_path / f"c{deg}.png"; photo.save(p)
        got = logo.extract(p, (0.03, 0.2, 0.97, 0.8))
        m = np.asarray(Image.open(got["mask"]))
        assert abs(tilt(m)) < 0.2, (deg, tilt(m), got["levelled"])
        assert abs(got["levelled"] + deg) < 0.3 or (deg == 0 and got["levelled"] == 0)
        assert got["aspect"] > 6                                   # still one line of letters, tightly cropped


def test_sentences_learned_on_one_product_stay_off_products_they_dont_fit():
    """Read before paying for a third mug experiment (2026-12-12): the mug's prompts still carried "every face shows
    the material's own pattern and grain" (learned on suede that same day), "same ... materials and hardware" (a mug
    has none), "One person: at most two hands" in a room shot with no one in it, and three shine words in the sentence
    that asks for matte."""
    from app import lessons, products, recipes
    mug = "a matte teal ceramic coffee mug with a thin gold rim"
    g = lessons.guards(None, text=mug)
    assert "pattern and grain" not in g and "One person" not in g
    assert "pattern and grain" in lessons.guards(None, text="a grey suede key box") and "pattern and grain" in lessons.guards(None, text="a walnut tray")
    f = {"product_name": mug, "product_photo": None, "steps": "Pour in your coffee."}
    for key in ("life", "step0"):
        p = recipes._scene_prompt(key, f, {})
        assert "hardware" not in p and "pattern and grain" not in p and "mirror" not in p, p
        shine = [w for w in ("gloss", "sheen", "wet", "shine", "highlight", "reflection") if w in p.lower()]
        assert shine == ["shine"], shine                    # said once, in "with no shine"
        assert p.lower().count("matte") >= 3


def test_a_drawn_product_picture_is_told_from_a_photo(tmp_path):
    """Two paid experiments (84 credits) used a drawing of a mug as the product photo: a flared lip and a band of
    highlight, which every prompt asked to copy "exactly". The glossy enamel mug that came back was blamed on the
    words alone. A drawn reference is now found before anything is sent."""
    from PIL import ImageDraw, ImageFilter
    from app import regions
    rng = np.random.default_rng(3)
    W = 600
    ramp = np.tile(np.linspace(60, 150, 240), (300, 1))                     # a smooth shaded body
    drawn = np.full((W, W, 3), 226.0); drawn[150:450, 180:420] = ramp[..., None] * np.array([0.3, 1.0, 0.95])
    Image.fromarray(drawn.astype("uint8")).save(tmp_path / "drawn.png")
    photo = drawn + rng.normal(0, 3.5, drawn.shape)                         # the grain any camera leaves
    photo = np.asarray(Image.fromarray(np.clip(photo, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.6))).astype(float)
    Image.fromarray(np.clip(photo, 0, 255).astype("uint8")).save(tmp_path / "photo.png")
    assert regions.looks_drawn(tmp_path / "drawn.png") and not regions.looks_drawn(tmp_path / "photo.png")
    Image.new("RGB", (W, W), (240, 240, 240)).save(tmp_path / "empty.png")
    assert not regions.looks_drawn(tmp_path / "empty.png")                   # nothing to judge is not a drawing


def test_a_room_shot_has_no_one_in_it_unless_asked_and_an_accent_colour_stays_on_its_part():
    """The paid matte check (2026-12-12): the mug was right, but a hand with a gold ring reached into the room shot and
    a gold-banded notebook lay beside it. The look every scene gets said "neat, well-kept hands", and "gold" was ruled
    out only on the rest of the product."""
    from app import listing, recipes
    mug = "a matte teal ceramic coffee mug with a thin gold rim"
    f = {"product_name": mug, "product_photo": None, "steps": "Pour in your coffee."}
    assert "hand" not in listing.DEFAULT_LOOK.lower()
    life = recipes._scene_prompt("life", f, {})
    assert "No people in view" in life and "hand" not in life.lower() and "finger" not in life.lower(), life
    assert "nowhere else on the product or in the picture" in life
    step = recipes._scene_prompt("step0", f, {})
    assert "neat, well-kept hands in view" in step and "five fingers" in step and "No people" not in step
    asked = recipes._scene_prompt("life", {**f, "people": "A woman in her thirties reading beside it"}, {})
    assert "No people in view" not in asked and "woman in her thirties" in asked and "five fingers" in asked
    kit = recipes._scene_prompt("life", f, {"people_gender": "women"})
    assert "No people in view" not in kit                                  # the brand's people are someone asked for


def test_a_card_photo_that_cuts_the_product_off_is_pointed_out(tmp_path, monkeypatch):
    """A regenerated hero (2026-12-12): the box had come out 11% too tall in every wide picture because the card's
    "box closed, front" photo ran off both sides of the frame, so nothing showed its width against its height. With a
    photo of the whole box the next picture was within 2%. The card now says so."""
    from PIL import ImageDraw
    from app import assets, products, regions
    def photo(name, box):
        im = Image.new("RGB", (800, 600), (226, 224, 220))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 420, 800, 600), fill=(240, 238, 235))             # the table under it
        d.rectangle(box, fill=(120, 120, 122))
        d.rectangle((box[0], box[1], box[2], box[1] + 60), fill=(150, 150, 151))     # its lid, lighter
        im.save(tmp_path / name)
        return str(tmp_path / name)
    cut, whole = photo("cut.png", (-10, 150, 810, 470)), photo("whole.png", (150, 220, 650, 470))
    assert set(regions.cut_sides(cut)) == {"left", "right"} and regions.cut_sides(whole) == ()
    monkeypatch.setattr(assets, "get", lambda aid: {"id": aid, "path": cut if aid == "a_cut" else whole})
    card = {"name": "Grey box", "size": "19 x 12 x 7 cm", "facts": ["Inside: grey lining"],
            "photos": [{"asset": "a_cut", "part": "box closed, front"}, {"asset": "a_latch", "part": "latch, closed"}]}
    assert any("cuts the product off" in g for g in products.gaps(card))
    card["photos"][0]["asset"] = "a_whole"
    assert not any("cuts the product off" in g for g in products.gaps(card))
    said = next(g for g in products.gaps({**card, "photos": [{"asset": "a_cut", "part": "box closed, front"}]}) if "cuts the product off" in g)
    import re, test_flows
    assert re.search("[가-힣]", test_flows._korean([said])[0])


def _project(points, f, cam, look, W, H):
    """Pixels of 3-D points for a pinhole camera at cam looking at look (z up)."""
    cam, look = np.array(cam, float), np.array(look, float)
    fwd = (look - cam) / np.linalg.norm(look - cam)
    right = np.cross(fwd, [0, 0, 1.0]); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    out = []
    for p in points:
        d = np.array(p, float) - cam
        out.append((W / 2 + f * (d @ right) / (d @ fwd), H / 2 - f * (d @ up) / (d @ fwd)))
    return out


def test_the_corners_marked_for_the_logo_say_when_the_product_is_out_of_proportion():
    """A box came out 11% too tall in every wide picture and a film (2026-12-12/13) and nothing in the studio measured
    it: the proportions were read off by eye, once 10% wrong. The four corners a person marks for the logo hold the
    answer: a rectangle's own right angle gives the camera, and with it the rectangle's real proportions."""
    from app import logo
    W, H = 1600, 1200
    lid = lambda w, d: [(-w / 2, -d / 2, 7), (w / 2, -d / 2, 7), (w / 2, d / 2, 7), (-w / 2, d / 2, 7)]   # front-left first
    for cam in ((30, -45, 30), (-25, -50, 22), (10, -60, 45)):
        q = _project(lid(19, 12), 1400, cam, (0, 0, 5), W, H)
        got = logo.proportion(q, W, H)
        assert got and abs(got / (19 / 12) - 1) < 0.02, (cam, got)
        assert logo.out_of_proportion(q, W, H, 19 / 12) == 0
        # corners marked a few pixels off stay within what is said
        rng = np.random.default_rng(1)
        wob = [(x + rng.normal(0, 3), y + rng.normal(0, 3)) for x, y in q]
        assert logo.out_of_proportion(wob, W, H, 19 / 12) == 0, logo.proportion(wob, W, H)
    near = (16, -24, 16)                                                         # a lid filling the frame
    assert logo.out_of_proportion(_project(lid(19, 12), 1400, near, (0, 0, 6), W, H), W, H, 19 / 12) == 0
    deep = _project(lid(19, 14.4), 1400, near, (0, 0, 6), W, H)                  # drawn 20% too deep
    off = logo.out_of_proportion(deep, W, H, 19 / 12)
    assert -24 <= off <= -14, off
    front = [(-9.5, 0, 0), (9.5, 0, 0), (9.5, 0, 8.4), (-9.5, 0, 8.4)]            # a front face 20% too tall
    off = logo.out_of_proportion(_project(front, 1400, (14, -22, 12), (0, 0, 4), W, H), W, H, 19 / 7)
    assert -24 <= off <= -14, off
    small = _project(lid(19, 14.4), 1400, (60, -90, 60), (0, 0, 5), W, H)        # the same lid small in the frame:
    assert logo.out_of_proportion(small, W, H, 19 / 12) == 0                     # too little to go on, so nothing is said
    # a view too flat to tell (a very long lens) says nothing rather than something wrong
    flat = _project(lid(19, 14.4), 60000, (1200, -1800, 1200), (0, 0, 5), W, H)
    assert logo.out_of_proportion(flat, W, H, 19 / 12) == 0


def test_a_whole_video_is_watched_by_an_outside_model_only_when_allowed_and_leaves_nothing_behind(tmp_path, monkeypatch):
    """Two films went out with flaws only a viewer saw: a latch near black in one shot and bright in the next, a stitch
    line on a seamless box, a logo that read as a smudge (2026-12-13). A finished video can now be sent to a model that
    watches the whole file. It leaves this computer, so: off until an admin allows it, logged, and deleted again."""
    import json as _j
    import httpx
    import pytest
    from app import egress, filmreview
    video = tmp_path / "film.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 2000)
    card = {"id": "pc_x", "name": "Grey key box", "size": "19 x 12 x 7 cm", "facts": ["Seamless grey suede, no stitching"],
            "avoid": ["Visible stitching"]}
    monkeypatch.setattr(egress, "has_face", lambda p: False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_KEY_FROM_PROXY", raising=False)
    assert filmreview.available()[0] is False
    with pytest.raises(RuntimeError):
        filmreview.review(video, card)
    # a key the network proxy adds counts as a key: a placeholder goes on the request, never a missing header
    monkeypatch.setenv("OPENAI_KEY_FROM_PROXY", "1")
    egress.set_policy({"openai": True})
    assert filmreview.available()[0] is True and filmreview._client().headers["Authorization"] == "Bearer from-proxy"
    monkeypatch.delenv("OPENAI_KEY_FROM_PROXY")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    egress.set_policy({"openai": False})
    calls = []

    def answer(body):
        def handler(req: httpx.Request) -> httpx.Response:
            calls.append((req.method, req.url.path, req.content))
            if req.url.path.endswith("/files") and req.method == "POST":
                return httpx.Response(200, json={"id": "file-abc"})
            if req.method == "DELETE":
                return httpx.Response(200, json={"deleted": True})
            return body if isinstance(body, httpx.Response) else httpx.Response(200, json=body)
        monkeypatch.setattr(filmreview, "_client", lambda: httpx.Client(base_url="https://api.openai.test/v1", transport=httpx.MockTransport(handler)))

    answer({})
    with pytest.raises(egress.Blocked):                              # the rule is off: nothing is sent, and it is written down
        filmreview.review(video, card)
    assert not calls and any(r["service"] == "openai" and r["blocked"] for r in egress.log(20))
    try:
        egress.set_policy({"openai": True})
        assert filmreview.available() == (True, "")
        found = {"findings": [{"check": "same", "at": 1.4, "shot": 2, "what": "The latch is near black here and bright chrome in shot 4."},
                              {"check": "seams", "at": 6.0, "shot": None, "what": "A stitch line runs along the lid's front edge."},
                              {"check": "x", "at": "soon", "what": ""}],
                 "summary": "The latch changes colour between shots."}
        answer({"output": [{"type": "video_read_call", "call_id": "c1"},
                           {"type": "message", "content": [{"type": "output_text", "text": "```json\n" + _j.dumps(found) + "\n```"}]}],
                "usage": {"input_tokens": 50000, "output_tokens": 1000}})
        r = filmreview.review(video, card, "pc_x", lengths=[1.1, 1.8])
        assert r["verdict"] == "fail" and r["by"] == filmreview.MODEL and len(r["findings"]) == 2
        assert r["findings"][0] == {"check": "same", "title": "The product changes between shots", "at": 1.4, "shot": 2,
                                    "what": "The latch is near black here and bright chrome in shot 4."}
        assert r["usd"] == round((50000 * 8 + 1000 * 40) / 1e6, 4)          # what it really cost, from what was read
        kinds = [(m, p.rsplit("/", 1)[-1]) for m, p, _ in calls]
        assert kinds == [("POST", "files"), ("POST", "responses"), ("DELETE", "file-abc")]
        assert b'name="purpose"' in calls[0][2] and b"user_data" in calls[0][2]
        body = _j.loads(calls[1][2])
        assert body["model"] == filmreview.MODEL and body["store"] is False and body["tools"] == [{"type": "video_read", "execution": "server"}]
        ref, ask = body["input"][0]["content"]
        assert ref == {"type": "input_video_reference", "execution": "server", "file_id": "file-abc"}
        for must in ("Seamless grey suede, no stitching", "Visible stitching", "phone", "shot 2: 1.1-2.9 s", "- same:", "- seams:", "- morph:"):
            assert must in ask["text"], must
        assert any(x["service"] == "openai" and not x["blocked"] and x["files"] for x in egress.log(20))
        # a failed check still deletes the upload, and a clean answer passes
        calls.clear(); answer(httpx.Response(500, text="boom"))
        with pytest.raises(RuntimeError):
            filmreview.review(video, card)
        assert calls[-1][0] == "DELETE"
        answer({"output_text": '{"findings": [], "summary": "No problems found."}'})
        assert filmreview.review(video, card)["verdict"] == "pass"
        assert "in Korean" in filmreview.question(card, lang="ko") and "in Korean" not in filmreview.question(card)
    finally:
        egress.set_policy({"openai": False})
    import re, test_flows
    assert re.search("[가-힣]", test_flows._korean(["The product changes between shots"])[0])


def test_a_camera_move_never_looks_past_the_edge_of_the_still():
    """A close-up whose product ran to the bottom of the still got a pale band along the bottom of its clip
    (2026-12-13): the product's margin and the still's edge could not both be kept, and the window was put halfway
    between, 41 px outside the picture, where only the filled-in background was drawn."""
    from app.providers import still
    W, H, ow, oh = 768, 1376, 720, 1280
    for box in ([0, 0.14, 1, 1], [0, 0, 1, 0.86], [0.1, 0, 1, 1], [0, 0.3, 0.9, 1], [0, 0, 1, 1], [0.3, 0.4, 0.7, 0.6], None):
        for camera in still.MOVES:
            frames, _ = still.plan(W, H, ow, oh, camera, 40, box)
            for cx, cy, ww in frames:
                wh = ww / ow * oh
                assert cx - ww / 2 >= -1.5 and cx + ww / 2 <= W + 1.5 and cy - wh / 2 >= -1.5 and cy + wh / 2 <= H + 1.5, (box, camera, cx, cy, ww)


def test_hidden_corners_of_a_cut_off_surface_follow_from_the_products_size():
    """A lid cut off by a close-up was worked out by hand from the box's size (2026-12-13). The studio now does it: the
    edges that show are kept, the product's height is the ruler, and the corners nobody can see follow. Proportions
    alone settle nothing through a long lens, so without the ruler the guess is left about where it was."""
    from app import logo
    W, H = 800, 1200
    box = [(-9.5, -6, 7), (9.5, -6, 7), (9.5, 6, 7), (-9.5, 6, 7), (-9.5, -6, 0), (9.5, -6, 0)]
    for cam, f in (((22, -40, 14), 4500), ((30, -45, 12), 5000), ((200, -400, 120), 40000)):
        px = np.array(_project(box, f, cam, (0, -6, 5), W, H))
        fl, fr, br, bl, lo0, lo1 = px
        assert fr[0] > W * 1.3 and br[0] > W * 1.3 and 0 < bl[0] < W, px          # the right-hand corners are far outside
        below = [tuple((lo0 + (lo1 - lo0) * u) / [W, H]) for u in (0.4, 0.6)]
        # through a very long lens two different boxes fit the same edges: the one nearer the marks is taken
        for k in ((0.75, 1.3) if f < 10000 else (0.9, 1.15)):                     # the hidden corners guessed 25-30% out
            rough = [tuple(p / [W, H]) for p in (fl, fl + (fr - fl) * k, bl + (br - bl) * k, bl)]
            got = logo.fit_surface(rough, W, H, 19 / 12, below, 7 / 12)
            err = np.abs(np.array(got["quad"]) * [W, H] - px[:4]).max()
            assert got["ruler"] and err < 0.03 * W, (cam, k, err)
            assert got["off"] < 0.003, got["off"]                                 # and the edges that show are still met
            bare = logo.fit_surface(rough, W, H, 19 / 12)
            if bare:
                assert np.abs(np.array(bare["quad"]) * [W, H] - px[:4]).max() > 0.1 * W
    # a surface wholly in the picture stays where it was marked
    px = np.array(_project(box, 1500, (30, -60, 60), (0, 0, 5), W, H))
    whole = [tuple(p / [W, H]) for p in px[:4]]
    got = logo.fit_surface(whole, W, H, 19 / 12, [tuple((px[4] + (px[5] - px[4]) * u) / [W, H]) for u in (0.3, 0.7)], 7 / 12)
    assert np.abs(np.array(got["quad"]) - np.array(whole)).max() < 0.01
    # nothing of it in the picture: nothing to go on
    assert logo.fit_surface([(1.5, 0.2), (2.5, 0.2), (2.5, 0.1), (1.5, 0.1)], W, H, 19 / 12) is None


def test_laying_a_logo_on_a_large_picture_does_not_stall_the_studio(tmp_path, monkeypatch):
    """A logo on a 4K picture took 3.5 minutes in the running studio and every other request waited (2026-12-13): 63 of
    76 seconds went to one rank filter whose time grows with the square of its size, the rest to blurring the whole
    picture for a few letters. The surface's inside is now found with running sums, and only the letters' own area is
    blurred."""
    from PIL import ImageDraw, ImageFilter, ImageFont
    from app import logo
    import pathlib
    rng = np.random.default_rng(3)
    m = rng.random((120, 160)) > 0.02
    m[:, :7] = True; m[40:90, 30:120] = True
    for k in (3, 9, 21):                                             # the same answer as the filter it replaces
        old = np.asarray(Image.fromarray((m * 255).astype("uint8")).filter(ImageFilter.MinFilter(k))) > 0
        assert (logo._erode(m, k)[k:-k, k:-k] == old[k:-k, k:-k]).all(), k
        grown = np.asarray(Image.fromarray((~m * 255).astype("uint8")).filter(ImageFilter.MaxFilter(k))) > 0
        assert (logo._dilate(~m, k // 2)[k:-k, k:-k] == grown[k:-k, k:-k]).all(), k
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 120)
    mask = Image.new("L", (900, 160), 0)
    ImageDraw.Draw(mask).text((10, 5), "THORNE & VALE", font=font, fill=255)
    mask.save(tmp_path / "mask.png")
    W, H = 2400, 1600
    g = np.clip(150 + rng.normal(0, 14, (H, W)), 0, 255)
    soft = np.asarray(Image.fromarray(g.astype("uint8")).filter(ImageFilter.GaussianBlur(4))).astype(float)
    ramp = np.clip((np.arange(W) - 1000) / 300, 0, 1)[None, :]
    Image.fromarray(np.stack([g * (1 - ramp) + soft * ramp] * 3, -1).astype("uint8")).save(tmp_path / "p.png")
    real, sizes, blurred = ImageFilter.MinFilter, [], []
    monkeypatch.setattr(ImageFilter, "MinFilter", lambda size=3: (sizes.append(size), real(size))[1])
    blur = logo._blur
    monkeypatch.setattr(logo, "_blur", lambda a, r: (blurred.append(a.size), blur(a, r))[1])
    notes = []
    logo.lay(tmp_path / "p.png", [[0.05, 0.9], [0.95, 0.9], [0.95, 0.2], [0.05, 0.2]], {"style": "dark", "ratio": 0.45, "width_mm": 75},
             tmp_path / "mask.png", "19 x 12 x 7 cm", out=tmp_path / "o.png", notes=notes)
    assert any("softened" in n for n in notes), notes                # the focus was read and used
    assert not [k for k in sizes if k > 31], sizes                   # no rank filter the size of the surface
    assert sum(1 for n in blurred if n > W * H * 0.9) == 0, sorted(blurred)[-3:]   # nothing blurs the whole picture


def test_a_logo_on_a_surface_the_picture_cuts_off_goes_where_the_whole_surface_puts_it(tmp_path):
    """A close-up showed a strip of a lid running off both sides of the picture; the logo was laid twice in the middle of
    the strip that showed, where the real lid's middle lay far to the right and the letters, seen edge-on, would not
    read at all (2026-12-13). Corners may now be marked outside the picture, and the laying says when the marked part
    stops at the picture's edge and when the surface is too edge-on for letters."""
    from PIL import ImageDraw, ImageFont
    from app import logo
    import pathlib
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 120)
    mask = Image.new("L", (900, 160), 0)
    ImageDraw.Draw(mask).text((10, 5), "THORNE & VALE", font=font, fill=255)
    mask.save(tmp_path / "mask.png")
    W, H = 800, 1200
    Image.new("RGB", (W, H), (150, 150, 150)).save(tmp_path / "p.png")
    lid = [(-9.5, -6, 7), (9.5, -6, 7), (9.5, 6, 7), (-9.5, 6, 7)]
    EDGE, CUT = "This surface is seen almost edge-on here", "The marked surface touches the picture's edge"

    def lay(cam, f, clip=False):
        px = _project(lid + [(0, 0, 7), (-3.75, 0, 7)], f, cam, (0, -6, 5), W, H)
        quad = [[x / W, y / H] for x, y in px[:4]]
        if clip:                                                     # only the part that shows is marked
            quad = [[min(1, max(0, x)), min(1, max(0, y))] for x, y in quad]
        notes = []
        out = logo.lay(tmp_path / "p.png", quad, {"style": "dark", "ratio": 0.45, "width_mm": 75}, tmp_path / "mask.png",
                       "19 x 12 x 7 cm", out=tmp_path / "o.png", notes=notes)
        ink = 150 - np.asarray(Image.open(out).convert("L").resize((W, H), Image.BOX)).astype(float)
        ys, xs = np.where(ink > 12)
        return px[4], px[5], (xs.min() if len(xs) else None), quad, notes

    # looking down on a lid cut off at both sides: the letters lie around the real lid's middle, not the strip's
    mid, left, ink_left, quad, notes = lay((22, -40, 32), 4500)
    assert min(q[0] for q in quad) < -0.1 and max(q[0] for q in quad) > 1.1, quad      # the lid does run off the picture
    assert abs(mid[0] - W / 2) > 60, mid                                                # and its middle is not the frame's
    assert ink_left is not None and abs(ink_left - left[0]) < 25, (ink_left, left)   # the first letter, where the real lid puts it
    assert not any(n.startswith((EDGE, CUT)) for n in notes), notes
    # the same lid marked only as far as the picture goes: said, since the logo then sits in the wrong place
    *_, notes = lay((22, -40, 32), 4500, clip=True)
    assert any(n.startswith(CUT) for n in notes) and not any("out of proportion" in n for n in notes), notes
    # a camera barely above the lid: the letters would be a smear, and that is said
    *_, notes = lay((30, -45, 10), 5000)
    assert any(n.startswith(EDGE) for n in notes), notes
    # a whole lid well inside the picture, seen from above: nothing to say
    *_, notes = lay((30, -60, 60), 1500)
    assert not any(n.startswith((EDGE, CUT)) for n in notes), notes
    for said in (next(n for n in lay((30, -45, 10), 5000)[-1] if n.startswith(EDGE)), next(n for n in lay((22, -40, 32), 4500, True)[-1] if n.startswith(CUT))):
        import re, test_flows
        assert re.search("[가-힣]", test_flows._korean([said])[0])


def test_letters_laid_on_a_surface_out_of_focus_are_as_soft_as_it_is(tmp_path):
    """A close-up of a lid falling out of focus got its logo laid as sharp as a sticker (2026-12-13). The letters now
    take the picture's own softness where they sit, read from the surface's grain; on a sharp picture nothing changes."""
    from PIL import ImageDraw, ImageFilter, ImageFont
    from app import logo
    import pathlib
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 120)
    mask = Image.new("L", (900, 160), 0)
    ImageDraw.Draw(mask).text((10, 5), "THORNE & VALE", font=font, fill=255)
    mask.save(tmp_path / "mask.png")
    rng = np.random.default_rng(5)
    W, H = 1600, 1200
    grain = np.clip(150 + rng.normal(0, 14, (H, W)), 0, 255)

    def lay(blur_right):
        g = grain.copy()
        if blur_right == "uneven":                                   # sharp all over, but the grain 2.5 times stronger on the left
            g = 150 + (g - 150) * (1 - 0.6 * np.clip((np.arange(W) - 500) / 400, 0, 1))[None, :]
        elif blur_right:                                             # the right half of the picture is out of focus
            soft = np.asarray(Image.fromarray(g.astype("uint8")).filter(ImageFilter.GaussianBlur(5))).astype(float)
            ramp = np.clip((np.arange(W) - 700) / 200, 0, 1)[None, :]
            g = g * (1 - ramp) + soft * ramp
        pic = Image.fromarray(np.stack([g] * 3, -1).astype("uint8")); pic.save(tmp_path / "p.png")
        notes = []
        out = logo.lay(tmp_path / "p.png", [[0.1, 0.8], [0.9, 0.8], [0.9, 0.3], [0.1, 0.3]], {"style": "dark", "ratio": 0.45},
                       tmp_path / "mask.png", "19 x 12 x 7 cm", out=tmp_path / "o.png", notes=notes)
        ink = 1 - np.asarray(Image.open(out).convert("L").resize((W, H), Image.BOX)).astype(float) / np.maximum(g, 1)
        ink = np.asarray(Image.fromarray(np.clip(ink * 255, 0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.5))).astype(float) / 255
        edge = lambda a: float(np.abs(np.diff(a, axis=1)).max())
        return notes, edge(ink[450:750, 420:650]), edge(ink[450:750, 950:1180])
    notes, left, right = lay(True)
    assert any("softened" in n for n in notes), notes
    assert right < left * 0.6, (left, right)                           # soft where the picture is soft
    notes2, l2, r2 = lay(False)
    assert not any("softened" in n for n in notes2) and r2 > l2 * 0.8, (notes2, l2, r2)   # a sharp picture: as before
    assert left > l2 * 0.8                                              # and the in-focus end keeps its edge
    # on real pictures the first version softened letters on sharp lids: grain is uneven on any lit, mottled surface
    notes3, l3, r3 = lay("uneven")
    assert not any("softened" in n for n in notes3) and r3 > l3 * 0.8, (notes3, l3, r3)


def test_what_the_studio_learned_from_a_latch_painted_out_wrongly():
    """A latch's back plate and pin heads were painted out of a picture because a card fact, written off a front-on
    photo, said no fixing shows; the owner's photo of the real box showed the picture had been right (2026-12-13). The
    card now questions a fact that rules a fixing out, the picture check asks about proportions, and the new notes
    read in Korean."""
    import re, test_flows
    from app import lessons, products, promptlint
    card = {"name": "Grey box", "size": "19 x 12 x 7 cm", "photos": [],
            "facts": ["Inside: grey lining", "Fastened, the latch is thin and flat; its two small screws are hidden, so no screw shows"]}
    said = [g for g in products.gaps(card) if "says something is not there" in g]
    assert len(said) == 1 and "photo taken at an angle" in said[0]
    card["facts"][1] = "Latch: two flat halves of polished chrome"
    assert not any("says something is not there" in g for g in products.gaps(card))
    g = lessons.guards(None, text="a ceramic mug")
    assert "keeps the proportions of the reference photo" in g
    s = next(x["guard"] for x in lessons.BUILTIN if x["id"] == "proportions")
    assert promptlint.check(s, "a ceramic mug", product="a ceramic mug") == [] and not promptlint.strays(s, "")
    assert any(x["id"] == "proportions" for x in lessons.checks(None, {"name": "a ceramic mug"}))
    texts = [said[0], "This surface reads about 14% too deep for its width against the card's size: the product may be drawn out of proportion in this picture.",
             "This face reads about 20% too tall for its width against the card's size: the product may be drawn out of proportion in this picture.",
             "The letters were softened to the picture's own focus where they sit."]
    ko = test_flows._korean(texts)
    assert all(re.search("[가-힣]", k) and k != e for k, e in zip(ko, texts)), ko
    assert "높게" in ko[2] and "깊게" in ko[1]


def test_listing_images_are_drawn_to_be_read_on_a_phone_unless_the_brand_asks_for_the_quiet_look(tmp_path):
    """A set in the old look (thin headline, small pale labels) came back from its owner as "too quiet, hard to read
    on a phone". The default is now a semi-bold headline a third bigger with darker, heavier labels; the quiet look
    is a brand choice, and the phone check says so when a headline is small."""
    from PIL import Image, ImageDraw
    from app import listing
    photo = tmp_path / "p.png"
    im = Image.new("RGB", (900, 900), (238, 236, 232)); ImageDraw.Draw(im).rectangle([200, 300, 700, 650], fill=(60, 110, 120)); im.save(photo)
    items = [{"title": "Cold for 12 hours", "body": "Double-walled steel keeps ice frozen."}, {"title": "Leak-proof lid", "body": "A silicone seal."}]

    def dark_rows(img):                                   # how many rows of the headline band hold ink
        band = img.crop((0, 90, listing.S, 300)).convert("L")
        return sum(1 for y in range(band.height) if min(band.crop((0, y, band.width, y + 1)).getdata()) < 90)

    looks = {}
    for name, brand in (("default", {}), ("quiet", {"listing_text": "quiet"})):
        st = listing.Style(brand)
        img = listing.features(photo, st, "Keeps drinks cold", "Tested for twelve hours.", items)
        looks[name] = (st.head, dark_rows(img), st.muted, listing.phone_check(st), st.faces["serif"].name, st.faces["text"].name)
    d, q = looks["default"], looks["quiet"]
    assert d[0] == 150 and q[0] == 112 and d[1] > q[1] * 1.2, (d[:2], q[:2])            # a taller headline on the image
    assert d[4] == "CormorantGaramond-SemiBold.ttf" and d[5] == "Jost-Medium.ttf" and q[4] == "CormorantGaramond-Medium.ttf"
    assert sum(d[2]) < sum(q[2])                                                        # darker secondary text
    assert all(c["level"] == "ok" for c in d[3]), d[3]
    warn = [c["text"] for c in q[3] if c["level"] == "warn"]
    assert len(warn) == 1 and "the headline is about 22 px" in warn[0] and "phone-readable look" in warn[0], q[3]
    # a headline too long for the big size shrinks, and the check then speaks up in the default look too
    st = listing.Style({})
    listing.features(photo, st, "A very long headline that says far too much about this insulated steel bottle to stay large", "", items)
    assert st.head < 120 and any(c["level"] == "warn" and "Shorten it." in c["text"] for c in listing.phone_check(st))
    # the depth label of the size picture is no longer below the phone check's line
    st = listing.Style({}); listing.dimensions(photo, st, "19 cm", "12 cm", "7 cm", "Size")
    assert all(c["level"] == "ok" for c in listing.phone_check(st)), listing.phone_check(st)



def _office(area=72, teams=(("Design", 6), ("Engineering", 12), ("Sales", 4), ("Admin", 2)), rooms=None, lang="en", entrance="center"):
    from app import officeplan as o
    rooms = rooms if rooms is not None else [{"kind": "meeting", "seats": 8}, {"kind": "meeting", "seats": 4, "count": 2},
                                             {"kind": "phone", "count": 2}, {"kind": "kitchen"}, {"kind": "reception"}]
    w, d = o.size_from_area(area, "py")
    return o.layout(w, d, o.teams_from([{"name": n, "headcount": h} for n, h in teams]), o.rooms_from(rooms, lang), "1400", entrance)


def test_an_office_plan_seats_every_team_together_inside_the_walls_and_keeps_the_way_in_clear():
    """A floor plan anyone can draw: from a size in pyeong, teams and rooms, desks in pods fill the floor the rooms
    leave, nothing overlaps or crosses a wall, a corridor runs from the entrance, and each team sits on pods of its own."""
    from app import officeplan as o
    p = _office()
    s = p["summary"]
    assert s["area_py"] == 72 and s["people"] == 24 and s["desks"] >= 24 and not o.overlaps(p), (s, o.overlaps(p))
    boxes = [(r["x"], r["y"], r["w"], r["d"]) for r in p["rooms"]] + [(q["x"], q["y"], q["w"], q["d"]) for q in p["pods"]]
    assert all(x >= 0 and y >= 0 and x + w <= p["width"] + 1e-6 and y + d <= p["depth"] + 1e-6 for x, y, w, d in boxes)
    c0, c1 = p["entrance"] - o.AISLE / 2, p["entrance"] + o.AISLE / 2
    assert all(q["x"] + q["w"] <= c0 + 1e-6 or q["x"] >= c1 - 1e-6 for q in p["pods"]), "the way in from the entrance stays clear"
    roomy = _office(100)                                              # with room to spare, every team has pods of its own
    assert roomy["summary"]["free"] >= 8, roomy["summary"]
    seated = {}
    for q in roomy["pods"]:
        for d in q["desks"]:
            if d["team"] is not None:
                seated.setdefault(d["team"], set()).add(q["id"])
    assert sum(len(v) for v in seated.values()) == len({pid for v in seated.values() for pid in v}), "no two teams share a pod when there is room"
    assert all(t["seated"] == t["headcount"] for t in p["teams"])
    # the space the rooms leave is used: a small office with one meeting room seats more than its team
    small = _office(30, (("Team", 6),), [{"kind": "meeting", "seats": 6}])
    assert small["summary"]["desks"] >= 10 and small["summary"]["free"] >= 4, small["summary"]


def test_an_office_plan_says_plainly_when_people_do_not_fit_and_reads_its_sizes_as_given():
    import pytest
    from app import officeplan as o
    assert o.size_from_area(30, "py")[0] * o.size_from_area(30, "py")[1] / o.PYEONG == pytest.approx(30, abs=0.05)
    tight = _office(20, (("Everyone", 40),), [{"kind": "meeting", "seats": 6}])
    warn = [n["text"] for n in tight["notes"]]
    assert any(t.endswith("or fewer or smaller rooms.") and "desk(s) short" in t for t in warn), warn
    assert tight["teams"][0]["seated"] == tight["summary"]["desks"] < 40
    # rooms take their names in the screen's language, several of one kind are lettered
    names = [r["name"] for r in o.rooms_from([{"kind": "meeting", "seats": 4, "count": 2}, {"kind": "kitchen"}], "ko")]
    assert names == ["회의실 4인 A", "회의실 4인 B", "탕비실"], names
    assert [t["name"] for t in o.teams_from([{"name": "", "headcount": 3}, {"name": "Empty", "headcount": 0}])] == ["Team 1"]
    with pytest.raises(o.PlanError):
        o.layout(2, 2, [], [])
    with pytest.raises(o.PlanError):
        o.layout(4, 4, [], o.rooms_from([{"kind": "meeting", "seats": 20}]))


def test_what_is_changed_on_the_drawing_is_kept_and_an_overlap_is_pointed_out():
    import xml.etree.ElementTree as ET
    from app import officeplan as o
    p = _office()
    desk = p["pods"][0]["desks"][0]["id"]
    room = p["rooms"][0]
    pod = p["pods"][0]
    p = o.adjust(p, moves={room["id"]: [pod["x"], pod["y"]], "nothing": [1, 1]}, names={desk: "Kim"}, labels={room["id"]: "Board room"})
    r0 = next(r for r in p["rooms"] if r["id"] == room["id"])
    assert (r0["x"], r0["y"], r0["name"]) == (round(pod["x"], 1), round(pod["y"], 1), "Board room")
    assert any(n["text"] == '"Board room" and "desks" overlap.' for n in p["notes"]), p["notes"]
    o.move(p, room["id"], -50, 999)                                     # kept inside the walls
    assert r0["x"] == 0 and r0["y"] + r0["d"] <= p["depth"] + 1e-6
    drawn = o.svg(p, "ko", "본사 3층")
    root = ET.fromstring(drawn)                                         # a well-formed drawing
    assert root.get("data-px") and "Kim" in drawn and "Board room" in drawn and f'data-desk="{desk}"' in drawn
    assert "입구" in drawn and "본사 3층" in drawn and "평" in drawn


def test_a_brand_story_background_keeps_the_product_clear_of_amazons_text_card():
    """Amazon lays its white text card over the middle-left of a Brand Story background (about 32-57% across in its
    own preview). A box that began at 47% went out and the card covered its left end: the check says so, with where
    the product has to start, and passes a box that stands clear."""
    from PIL import Image
    from app import aplus
    under = aplus.overlay_checks((1464, 625), (0.47, 0.37, 0.82, 0.77))
    assert under[0]["level"] == "warn" and "covers part of the product" in under[0]["text"], under
    # the story's cards run in a row: with two, the right side (63-92%) is under the second card too
    second = aplus.overlay_checks((1464, 625), (0.63, 0.40, 0.92, 0.75))
    assert second[0]["level"] == "warn", second
    clear = aplus.overlay_checks((1464, 625), (0.06, 0.45, 0.27, 0.77))
    assert [c["level"] for c in clear] == ["ok"], clear
    assert "within the first 28% across" in aplus.overlay_checks((1464, 625), (0.10, 0.4, 0.33, 0.7))[0]["text"]
    assert any("exactly 1464 x 625" in c["text"] for c in aplus.overlay_checks((1584, 672), (0.06, 0.45, 0.27, 0.77)))
    assert "mark it" in aplus.overlay_checks((1464, 625), None)[-1]["text"]
    card = aplus.with_card(Image.new("RGB", (1464, 625), (120, 110, 100)))
    assert card.getpixel((640, 300)) == (250, 250, 250) and card.getpixel((100, 300)) == (120, 110, 100)

