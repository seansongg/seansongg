"""Fast checks of the building blocks, each tied to a real failure in QUALITY.md."""
import base64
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
    assert "Never show" in p and "no visible stitching" in p and "19 x 12 x 7 cm" in p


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
            {"asset": "y", "part": "box open"}], "size": "19 x 12 x 7 cm"}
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
    assert "at most two hands" in lessons.guards(None)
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
