"""Whole flows through the API with the offline mock: what a person does in the app, end to end."""
import asyncio
import threading
import zipfile
import io

import numpy as np
from PIL import Image

from app import assets, recipes, store
from conftest import wait_run, wait_until

LISTING = {
    "product_name": "grey signal-blocking key box", "features": "Double-layer lining: two layers of fabric\nSilver latch: closes tight",
    "feat_headline": "Two layers of shielding.", "life_headline": "A quiet place for your keys.",
    "steps_headline": "Test it in 30 seconds.", "steps": "Put your key inside.\nClose the lid and fasten the latch.\nTry the car door.",
    "make_layers": False, "make_size": False, "project_code": "TEST",
}


def _listing(client, photos):
    f = dict(LISTING, product_photo=photos["product"]["id"], lifestyle_photo=photos["scene"]["id"],
             step1_photo=photos["step0"]["id"], step2_photo=photos["step1"]["id"], step3_photo=photos["step2"]["id"])
    r = client.post("/api/templates/amazon_listing/run", json={"fields": f})
    assert r.status_code == 200, r.text
    return wait_run(client, r.json()["id"])


def test_listing_kit_runs_edits_and_zips(client, photos):
    run = _listing(client, photos)
    assert run["status"] == "done", run.get("error")
    slots = {o["slot"] for o in run["outputs"] if o.get("slot")}
    assert {"main", "benefits", "lifestyle", "steps"} <= slots
    r = client.post(f"/api/runs/{run['id']}/slots/steps", json={"changes": {"steps_headline": "Test it now."}})
    assert r.status_code == 200
    z = client.get(f"/api/runs/{run['id']}/zip")
    assert z.status_code == 200 and len([n for n in zipfile.ZipFile(io.BytesIO(z.content)).namelist() if n != "sign-off.txt"]) == len(slots)


def test_new_pictures_wait_to_be_picked_and_undo_brings_back_the_old_one(client, photos):
    """The assistant once switched the listing to a picture nobody chose (2026-12-08)."""
    run = _listing(client, photos)
    rid, before = run["id"], run["fields"]["_scenes"]["step1"]
    r = client.post(f"/api/runs/{rid}/scenes/step1", json={"count": 2})
    assert r.status_code == 200, r.text
    takes = wait_until(lambda: (client.get(f"/api/runs/{rid}").json().get("scene_takes") or {}).get("step1"))
    assert len(takes) == 2
    assert client.get(f"/api/runs/{rid}").json()["fields"]["_scenes"]["step1"] == before   # nothing switched on its own
    r = client.post(f"/api/runs/{rid}/scenes/step1/pick", json={"asset": takes[0]["asset"]})
    assert r.json()["fields"]["_scenes"]["step1"] == takes[0]["asset"]
    r = client.post(f"/api/runs/{rid}/scenes/step1/undo", json={})
    assert r.json()["fields"]["_scenes"]["step1"] == before


def test_scene_prompts_stay_under_the_providers_limit(client, photos):
    """A long product card plus lessons pushed a prompt past 3000 characters; the request was refused (2026-12-08)."""
    from app import products, lessons
    card = products.save({"name": "Long card", "size": "19 x 12 x 7 cm", "facts": ["A fact that is quite long " * 6] * 20,
                          "avoid": ["Something to avoid that is long " * 4] * 20, "photos": []})
    extra = [lessons.add(f"Lesson {i}", "Check?", guard="A long guard sentence " * 8) for i in range(6)]
    try:
        run = _listing(client, photos)
        f = dict(recipes.get_run(run["id"])["fields"], product_card=card["id"], person_ref=photos["step2"]["id"], look="Premium " * 80)
        for key in ("life", "step0", "step1"):
            p = recipes._scene_prompt(key, f, recipes.ACT["brand"]()[0])
            assert len(p) <= 3000 and "same person" in p
        assert "Put your key inside." in recipes._scene_prompt("step0", f, recipes.ACT["brand"]()[0])
    finally:
        for x in extra:
            lessons.remove(x["id"])
        products.delete(card["id"])


def test_person_reference_goes_with_every_new_scene(client, photos):
    """Two scenes of one set showed different people (watch on one wrist only) (2026-12-08)."""
    run = _listing(client, photos)
    rid = run["id"]
    r = client.post(f"/api/runs/{rid}/scenes/step1/person", json={}).json()
    assert r["fields"]["person_ref"] == r["fields"]["_scenes"]["step1"]
    f = recipes.get_run(rid)["fields"]
    assert any(x["tag"] == "person" and x["asset"] == f["person_ref"] for x in recipes._scene_refs(f))
    assert "same person as in the person reference" in recipes._scene_prompt("step0", f, recipes.ACT["brand"]()[0])


def test_a_picture_that_fails_its_check_never_replaces_the_one_in_use(client, photos, monkeypatch):
    run = _listing(client, photos)
    rid, before = run["id"], run["fields"]["_scenes"]["step1"]
    new = photos["step2"]["id"]
    monkeypatch.setattr(store, "get_job", lambda jid: {"status": "succeeded", "inputs": {"result_asset": {"id": new}}})
    monkeypatch.setattr(recipes, "_auto_review", lambda run, key, a: {"verdict": "fail", "summary": "Latch lip."})
    asyncio.run(recipes._regen(rid, "step1", "job_test"))
    after = recipes.get_run(rid)
    assert after["fields"]["_scenes"]["step1"] == before
    assert new in after["fields"]["_takes"]["step1"]["assets"] and "failed its check" in after["error"]


def test_partial_fix_changes_only_the_painted_part(client, photos):
    import base64
    from PIL import ImageDraw
    run = _listing(client, photos)
    rid, before = run["id"], run["fields"]["_scenes"]["step1"]
    m = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    ImageDraw.Draw(m).rectangle([800, 100, 1000, 300], fill=(255, 0, 0, 255))
    b = io.BytesIO()
    m.save(b, "PNG")
    body = {"instruction": "make this corner blue", "mask": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode(), "is_product": False}
    q = client.post(f"/api/runs/{rid}/scenes/step1/fix", json=dict(body, quote_only=True)).json()
    assert "credits" in q and q["where"] == "top right"
    assert client.post(f"/api/runs/{rid}/scenes/step1/fix", json=body).status_code == 200
    new = wait_until(lambda: (lambda s: s if s != before else None)(client.get(f"/api/runs/{rid}").json()["fields"]["_scenes"]["step1"]))
    a = np.asarray(Image.open(assets.get(before)["path"]).convert("RGB").resize((1024, 1024))).astype(int)
    c = np.asarray(Image.open(assets.get(new)["path"]).convert("RGB").resize((1024, 1024))).astype(int)
    wait_until(lambda: not (client.get(f"/api/runs/{rid}").json()["fields"].get("_busy") or {}).get("step1"))
    assert client.post(f"/api/runs/{rid}/scenes/step1/undo", json={}).status_code == 200      # not stuck "being changed"
    assert client.get(f"/api/runs/{rid}").json()["fields"]["_scenes"]["step1"] == before
    assert np.abs(a[600:, :600] - c[600:, :600]).max() < 3            # far from the paint: unchanged
    assert np.abs(a[180:220, 880:920] - c[180:220, 880:920]).mean() > 20   # inside: changed (mock test card)


def test_report_a_problem_becomes_a_lesson(client, photos):
    run = _listing(client, photos)
    rid, aid = run["id"], run["fields"]["_scenes"]["step0"]
    r = client.post(f"/api/runs/{rid}/scenes/step0/report", json={"asset": aid, "problem": "Chrome lip on the latch",
                                                                   "avoid": "Latch ends flat in its frame", "scope": "all"})
    assert r.status_code == 200
    les = client.get("/api/lessons").json()
    assert any(x["title"] == "Chrome lip on the latch" for x in les["reported"])
    assert recipes.get_run(rid)["scene_reviews"]["step0"]["verdict"] == "fail"
    assert all(s["asset"] != aid for s in client.get("/api/scenes").json())      # never offered again as a background
    client.delete(f"/api/lessons/{r.json()['lesson']['id']}")


def _social(client, photos, **extra):
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "ad_headline": "Your car key, safely offline.",
         "ad_sub": "Two layers of shielding.", "ad_cta": "Shop now", "ad_offer": "Free delivery", "project_code": "TEST", **extra}
    r = client.post("/api/templates/social_ads/run", json={"fields": f})
    assert r.status_code == 200, r.text
    return wait_run(client, r.json()["id"], 180)


def test_social_set_review_words_versions_and_background(client, photos):
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    assert run["status"] == "done", run.get("error")
    rid = run["id"]
    assert [o["slot"] for o in run["outputs"] if o.get("slot")] == ["feed_1x1", "feed_4x5", "story_9x16"]
    r = client.post(f"/api/runs/{rid}/social", json={"version": "b", "changes": {"ad_headline": "Stop relay theft tonight."}}).json()
    assert len([o for o in r["outputs"] if (o.get("slot") or "").endswith("_b")]) == 3
    r = client.post(f"/api/runs/{rid}/social", json={"version": "a", "scene": ""}).json()
    assert r["fields"]["_scene"] is None
    z = client.get(f"/api/runs/{rid}/zip")
    assert len([n for n in zipfile.ZipFile(io.BytesIO(z.content)).namelist() if n != "sign-off.txt"]) == 6


def test_overlapping_edits_to_one_ad_set_do_not_undo_each_other(client, photos):
    """'Product only' was lost when 'Remake reel' ran at the same time (2026-12-08)."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    t1 = threading.Thread(target=lambda: client.post(f"/api/runs/{rid}/social", json={"version": "a", "scene": ""}))
    t2 = threading.Thread(target=lambda: client.post(f"/api/runs/{rid}/social/reel", json={}))
    t1.start(); t2.start(); t1.join(); t2.join()
    final = client.get(f"/api/runs/{rid}").json()
    assert final["fields"]["_scene"] is None
    ad = next(o for o in final["outputs"] if o.get("slot") == "feed_1x1")
    px = np.asarray(Image.open(assets.get(ad["asset"])["path"]).convert("RGB"))
    assert np.abs(px[5:40, 5:40].astype(int) - px[5, 5].astype(int)).max() < 8   # top corner is plain paper, not the room


def test_reel_is_fully_rendered(client, photos):
    """Videos were once sent before rendering finished (2026-12-07)."""
    import subprocess
    run = _social(client, photos, scene_photo=photos["scene"]["id"], make_reel=True)
    reel = next(o for o in run["outputs"] if o["url"].endswith(".mp4"))
    path = assets.get(reel["asset"])["path"] if reel.get("asset") else None
    if path is None:
        from app.config import DATA
        path = str(DATA / reel["url"].removeprefix("/files/"))
    secs = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).decode())
    assert secs > 5


def test_aplus_blocks_rejected_claims_and_ships_images_with_a_copy_sheet(client, photos):
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "aplus_header_photo": photos["scene"]["id"],
         "aplus_header_headline": "A quiet home for your car keys.", "aplus_tile1_title": "Two layers", "aplus_tile1_body": "Lined twice.",
         "aplus_bullets": "Fits keys and cards\nBest-selling key box\nFree shipping\n" + "x" * 120, "aplus_description": "Visit www.example.com"}
    r = client.post("/api/templates/amazon_aplus/run", json={"fields": f})
    run = wait_run(client, r.json()["id"])
    copy = next(o for o in run["outputs"] if o.get("slot") == "copy")
    texts = " ".join(c["text"] for c in copy["checks"])
    assert "Best-selling" in texts and "Free shipping" in texts and "www." in texts and "limit is 100" in texts
    assert "same picture appears in feature 1, feature 2, feature 3, highlights" in texts
    assert run["error"]                                            # a run Amazon would reject says so
    z = [n for n in zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{run['id']}/zip").content)).namelist() if n != "sign-off.txt"]
    assert z[0] == "01_header.jpg" and z[-1].endswith("_copy.txt") and len(z) == 6
    assert any(o.get("preview") for o in run["outputs"])          # page preview is made, but not put in the upload ZIP
    header = next(o for o in run["outputs"] if o.get("slot") == "header")
    assert Image.open(assets.get(header["asset"])["path"]).size == (1940, 1200)   # 970 x 600 at 2x



def test_set_check_marks_the_odd_picture_and_goes_stale_when_it_changes(client, photos, monkeypatch):
    """Key-in and latch scenes showed different people and tables (2026-12-08): the set is compared as a whole."""
    from app import recipes, review
    rid = _listing(client, photos)["id"]
    run = recipes.get_run(rid)
    keys = [k for k, a in run["fields"]["_scenes"].items() if a]
    assert len(keys) >= 2
    seen = {}

    def fake(items, person_ref, card):
        seen["labels"] = [x[0] for x in items]
        return {"pictures": [{"label": x[0], "same": x[0] != "Step 2", "differences": [] if x[0] != "Step 2" else ["grey sleeve; others bare arm"]}
                             for x in items], "summary": "Step 2 has a different sleeve.", "by": "claude"}
    monkeypatch.setattr(review, "available", lambda: True)
    monkeypatch.setattr(review, "compare_set", fake)
    r = client.post(f"/api/runs/{rid}/set-check").json()
    assert set(seen["labels"]) == {recipes._scene_label(k) for k in keys}
    assert r["set_review"]["by_key"]["step1"]["same"] is False and not r["set_review"]["stale"]
    assert any("Step 2 doesn't match" in c["text"] for c in r["set_checks"])
    # the odd picture is replaced: its old verdict no longer counts
    f = recipes.get_run(rid)["fields"]
    f["_scenes"]["step1"] = f["_scenes"][keys[0]] if keys[0] != "step1" else f["_scenes"][keys[1]]
    with recipes._run_lock(rid):
        run = recipes.get_run(rid); run["fields"]["_scenes"] = f["_scenes"]; recipes._save(run)
    r = client.get(f"/api/runs/{rid}").json()
    assert r["set_review"]["stale"] and "step1" in r["set_review"]["changed"]
    assert not any("Step 2 doesn't match" in c["text"] for c in r["set_checks"])


def test_blind_experiment_hides_the_way_until_judged_and_changes_nothing_in_use(client, photos, monkeypatch):
    """Studio vs plain must be judged blind, and test pictures must never slip into the listing."""
    from app import regions as _rg; monkeypatch.setattr(_rg, "looks_drawn", lambda p: False)   # (the test photo is a drawing)
    run = _listing(client, photos)
    rid, before = run["id"], dict(run["fields"]["_scenes"])
    r = client.post("/api/experiments", json={"rid": rid, "keys": ["step0"], "per_arm": 2})
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    e = wait_until(lambda: (lambda x: x if x["ready"] == 4 else None)(client.get(f"/api/experiments/{eid}").json()))
    assert all("arm" not in i for i in e["items"]) and not e["revealed"]
    assert recipes.get_run(rid)["fields"]["_scenes"] == before
    studio = recipes._scene_prompt("step0", recipes.get_run(rid)["fields"], recipes.ACT["brand"]()[0])
    plain = recipes._plain_prompt("step0", recipes.get_run(rid)["fields"], recipes.ACT["brand"]()[0])
    assert "Known mistakes" in studio and "Known mistakes" not in plain
    for i in e["items"]:
        e = client.post(f"/api/experiments/{eid}/judge", json={"n": i["n"], "usable": i["n"] % 2 == 0}).json()
    assert e["revealed"] and {i["arm"] for i in e["items"]} == {"studio", "plain"}
    assert e["result"]["studio"]["pictures"] == 2 and e["result"]["plain"]["pictures"] == 2
    assert e["result"]["studio"]["usable"] + e["result"]["plain"]["usable"] == 2
    assert e["result"]["enough"] is False                     # 2 a side settles nothing; the page says so
    q = client.get("/api/quality").json()
    assert any(x["id"] == eid for x in q["experiments"])
    from app import metrics
    job = next(i["job"] for x in metrics._load_exp() if x["id"] == eid for i in x["items"] if i.get("job"))
    assert metrics.job_info(job)["provider"] == "mock"         # picture events record who made them: demos count apart



def test_a_batch_the_account_cannot_pay_for_is_refused_before_anything_is_sent(client, photos, monkeypatch):
    """An experiment ran out of Runway credits halfway: one picture failed, the rest were paid for (2026-12-08)."""
    from app import regions as _rg; monkeypatch.setattr(_rg, "looks_drawn", lambda p: False)   # (the test photo is a drawing)
    run = _listing(client, photos)
    sent = []
    real = recipes.ACT["images"]
    monkeypatch.setitem(recipes.ACT, "credits", lambda: 20)
    monkeypatch.setitem(recipes.ACT, "images", lambda *a, **k: sent.append(1) or real(*a, **k))
    r = client.post("/api/experiments", json={"rid": run["id"], "keys": ["step0"], "per_arm": 2})   # 28 credits
    assert r.status_code == 400 and "has 20" in r.json()["detail"] and not sent
    r = client.post(f"/api/runs/{run['id']}/scenes/step1", json={"count": 4})
    assert r.status_code == 400 and not sent


def test_a_picture_is_never_sent_as_its_own_person_reference(client, photos):
    """Remaking the step used as the person reference sent that same picture back as a reference; the model
    returned near copies (2026-12-08 experiment, pictures 3 and 4)."""
    run = _listing(client, photos)
    rid = run["id"]
    client.post(f"/api/runs/{rid}/scenes/step1/person", json={})
    f = recipes.get_run(rid)["fields"]
    brand = recipes.ACT["brand"]()[0]
    assert not any(r["tag"] == "person" for r in recipes._scene_refs(f, "step1"))
    assert "person reference" not in recipes._scene_prompt("step1", f, brand)
    assert any(r["tag"] == "person" for r in recipes._scene_refs(f, "step0"))
    assert "person reference" in recipes._scene_prompt("step0", f, brand)


def test_ad_batch_ships_only_ads_that_pass_and_says_why_the_rest_wait(client, photos):
    """Mass ad output must not mean mass mistakes: failed or duplicate scenes, risky claims and unreadable layouts
    stay out of the set, each with its reason."""
    from app import review
    rng = np.random.default_rng(3)

    def up(seed, name):        # fresh synthetic scenes: other tests mark the shared photos
        img = Image.fromarray(np.kron(np.random.default_rng(seed).integers(0, 255, (8, 8, 3)), np.ones((96, 96, 1))).astype("uint8"))
        buf = io.BytesIO(); img.save(buf, "PNG")
        return client.post("/api/assets", files={"file": (name, buf.getvalue(), "image/png")}).json()["id"]
    a, a2, b, bad = up(1, "a.png"), up(1, "a2.png"), up(2, "b.png"), up(3, "bad.png")
    review.mark(bad, False, "Three hands")
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box",
         "scenes": [a, a2, bad, b],
         "include_plain": True, "hooks": "Your car key, safely offline.\nThe best key box, 100% guaranteed.",
         "formats": "Feed 1:1 + Story 9:16", "project_code": "TEST"}
    r = client.post("/api/templates/ad_batch/run", json={"fields": f})
    assert r.status_code == 200, r.text
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    fl = run["fields"]
    whys = sorted(d["why"] for d in fl["_dropped_scenes"])
    assert whys == ["almost the same as another scene", "failed its picture check"]
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
    held = fl["_held"]
    assert len(ads) + len(held) == 3 * 2 * 2                       # 2 scenes + brand colour, 2 headlines, 2 formats
    assert all(h["hook_n"] == 2 for h in held if any("guarantee" in x.lower() or "proof" in x.lower() for x in h["reasons"]))
    assert not any(o["hook_n"] == 2 for o in ads)                  # the risky claim never ships
    assert all(h["reasons"] for h in held)
    rid = run["id"]
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{rid}/zip").content))
    rows = z.read("ads.csv").decode().strip().splitlines()
    assert len(rows) == len(ads) + 1 and len([n for n in z.namelist() if n.endswith(".jpg")]) == len(ads)
    r = client.post(f"/api/runs/{rid}/batch/{held[0]['slot']}/use", json={}).json()
    assert any(o["slot"] == held[0]["slot"] for o in r["outputs"])
    r = client.post(f"/api/runs/{rid}/batch/{ads[0]['slot']}/hold", json={"why": "too dark"}).json()
    assert any(h["slot"] == ads[0]["slot"] and h["reasons"] == ["too dark"] for h in r["fields"]["_held"])


def test_a_marked_product_lets_the_photo_fill_the_frame_without_claude(client, photos):
    """Without Claude every batch ad showed a small photo above the words: a person can mark the product once."""
    r = client.post("/api/assets/{}/box".format(photos["tall"]["id"]), json={"box": [0.1, 0.1, 0.105, 0.105]})
    assert r.status_code == 400                                   # a speck is not a product
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "scenes": [photos["tall"]["id"]],
         "hooks": "Your car key, safely offline.", "formats": "Story 9:16 only", "project_code": "TEST"}

    def layouts():
        run = wait_run(client, client.post("/api/templates/ad_batch/run", json={"fields": f}).json()["id"])
        items = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")] + run["fields"]["_held"]
        texts = " ".join(c["text"] for o in run["outputs"] for c in o.get("checks", []))
        return items, texts
    try:
        _, before = layouts()
        assert "whole photo above the words" in before
        box = [180 / 576, 160 / 1024, 400 / 576, 380 / 1024]
        assert client.post("/api/assets/{}/box".format(photos["tall"]["id"]), json={"box": box}).status_code == 200
        from app import review
        assert review.marked_box(photos["tall"]["id"]) == tuple(round(v, 4) for v in box)
        _, after = layouts()
        assert "photo fills the frame" in after
        f["scenes"] = [photos["scene"]["id"]]                       # product fills most of this square photo
        client.post("/api/assets/{}/box".format(photos["scene"]["id"]), json={"box": [0.05, 0.05, 0.95, 0.95]})
        run = wait_run(client, client.post("/api/templates/ad_batch/run", json={"fields": f}).json()["id"])
        assert run["fields"]["_tight"] == [1] and any("fills too much" in (s.get("note") or "") for s in run["steps"])
    finally:
        client.post("/api/assets/{}/box".format(photos["tall"]["id"]), json={"box": None})
        client.post("/api/assets/{}/box".format(photos["scene"]["id"]), json={"box": None})


def test_ad_versions_join_the_batch_scenes_and_copies_never_do(client, photos, monkeypatch):
    """Listing scenes were too tight for full-frame ads (2026-12-08): tall ad versions are made from a checked
    scene; one that comes back as a stretched copy of it is never offered."""
    run = _listing(client, photos)
    rid = run["id"]
    r = client.post(f"/api/runs/{rid}/scenes/step0/adscene", json={"count": 1})
    assert r.status_code == 200, r.text
    done = wait_until(lambda: (lambda x: x if not (x["fields"].get("_ad_busy") or {}).get("step0") and x.get("ad_scenes") else None)(
        client.get(f"/api/runs/{rid}").json()))
    made = done["ad_scenes"]["step0"]
    assert len(made) == 1
    prompt = recipes._ad_scene_prompt("step0", done["fields"], recipes.ACT["brand"]()[0])
    assert "9:16" in prompt and "lower third" in prompt
    offered = {s["asset"] for s in client.get("/api/scenes").json()}
    assert (made[0]["asset"] in offered) == (not made[0]["copy"])
    # a copy of the original is flagged and left out
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: True)
    client.post(f"/api/runs/{rid}/scenes/step1/adscene", json={"count": 1})
    done = wait_until(lambda: (lambda x: x if (x.get("ad_scenes") or {}).get("step1") else None)(client.get(f"/api/runs/{rid}").json()))
    cp = done["ad_scenes"]["step1"][0]
    assert cp["copy"] and "stretched copy" in done["error"]
    assert cp["asset"] not in {s["asset"] for s in client.get("/api/scenes").json()}


def test_sign_off_goes_maker_ad_client_and_a_later_change_needs_approval_again(client, photos):
    """Agency sign-off: no step can be skipped, changes go back to the maker with a note, the client approves
    through a link, and a picture changed after approval is never shipped as approved."""
    run = _listing(client, photos)
    rid = run["id"]
    ap = client.get(f"/api/runs/{rid}/approval").json()["approval"]
    assert ap["stage"] == "draft" and ap["token"]
    token = ap["token"]
    step = lambda action, role, who="Kim", note="": client.post(f"/api/runs/{rid}/approval", json={"action": action, "who": who, "role": role, "note": note})
    assert step("ad_approve", "ad").status_code == 400                      # can't skip the maker
    assert step("submit", "ad").status_code == 400                          # only the maker submits
    assert step("submit", "maker").json()["approval"]["stage"] == "ad_review"
    assert step("request_changes", "ad").status_code == 400                 # a change request needs a note
    r = step("request_changes", "ad", note="Logo too small").json()["approval"]
    assert r["stage"] == "draft" and any(c["text"] == "Logo too small" for c in r["comments"])
    step("submit", "maker"); step("ad_approve", "ad", who="Lee")
    # the client, through the link, no account
    assert client.get(f"/review/{token}").status_code == 200
    assert client.get("/review/not-a-token").status_code == 404
    c = client.get(f"/api/review/{token}").json()
    assert c["approval"]["stage"] == "client_review" and "token" not in c["approval"] and c["outputs"]
    slot = c["outputs"][0]["slot"]
    c = client.post(f"/api/review/{token}/comments", json={"who": "Client Park", "text": "Love this one", "slot": slot}).json()
    cid = next(x["id"] for x in c["approval"]["comments"] if x["slot"] == slot)
    c = client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Client Park"}).json()
    assert c["approval"]["stage"] == "approved" and c["approval"]["approved"]["by"] == "Client Park"
    assert client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Client Park"}).status_code == 400
    r = client.post(f"/api/runs/{rid}/approval/comments/{cid}/resolve", json={"who": "Kim"}).json()["approval"]
    assert all(x["resolved"] for x in r["comments"] if x["id"] == cid)
    # a picture changes after approval: no longer approved
    client.post(f"/api/runs/{rid}/slots/steps", json={"changes": {"steps_headline": "Test it now."}})
    r = client.get(f"/api/runs/{rid}/approval").json()["approval"]
    assert r["stage"] == "draft" and r["changed_since_approval"] == ["steps"]
    chip = next(x for x in client.get("/api/runs").json() if x["id"] == rid)["approval"]
    assert chip["stage"] == "draft" and chip["changed"]


def test_every_generated_clip_gets_a_motion_check_and_marking_the_product_reruns_it(client, photos):
    r = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"], "duration": 4})
    assert r.status_code == 200, r.text
    jid = (r.json()[0] if isinstance(r.json(), list) else r.json())["id"]
    j = wait_until(lambda: (lambda x: x if x["status"] == "succeeded" else None)(client.get(f"/api/jobs/{jid}").json()), 120)
    v = j["inputs"]["vcheck"]
    assert v["verdict"] in ("ok", "check", "warn") and j["inputs"]["vcheck_sheet"]
    assert any("Mark the product" in c["text"] for c in v["checks"])                 # no box yet
    assert client.post(f"/api/jobs/{jid}/motion-check", json={"box": [0.1, 0.1, 0.11, 0.11]}).status_code == 400
    j = client.post(f"/api/jobs/{jid}/motion-check", json={"box": [0.2, 0.2, 0.8, 0.8]}).json()
    assert j["inputs"]["vcheck_box"] == [0.2, 0.2, 0.8, 0.8]
    assert not any("Mark the product" in c["text"] for c in j["inputs"]["vcheck"]["checks"])
    assert client.post(f"/api/jobs/{jid}/motion-review", json={}).status_code == 400   # no Claude in tests


def test_batch_results_come_back_by_ad_name_and_seed_the_next_batch(client, photos):
    rng = np.random.default_rng(11)
    img = Image.fromarray(np.kron(rng.integers(0, 255, (8, 8, 3)), np.ones((96, 96, 1))).astype("uint8"))
    buf = io.BytesIO(); img.save(buf, "PNG")
    sc = client.post("/api/assets", files={"file": ("s.png", buf.getvalue(), "image/png")}).json()["id"]
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "scenes": [sc],
         "hooks": "Your car key, safely offline.\nStop relay theft tonight.", "formats": "Feed 1:1 only", "project_code": "TEST"}
    run = wait_run(client, client.post("/api/templates/ad_batch/run", json={"fields": f}).json()["id"])
    rid = run["id"]
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
    assert len(ads) == 2 and all(o["ad_name"].startswith(f"TEST-{rid[-6:]}-S1H") for o in ads)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{rid}/zip").content))
    assert {o["ad_name"] + ".jpg" for o in ads} <= set(z.namelist())
    by_hook = {o["hook_n"]: o["ad_name"] for o in ads}
    csv_text = ("Ad name,Impressions,Link clicks,Amount spent (USD)\n"
                f"{by_hook[1]},9000,90,50\n{by_hook[2]},9000,190,50\nSOMETHING-ELSE,100,1,1\n")
    r = client.post(f"/api/runs/{rid}/results", files={"file": ("report.csv", csv_text.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    p = r.json()["perf"]
    assert p["matched"] == 2 and p["unmatched"] == ["SOMETHING-ELSE"]
    assert p["by"]["hook"][0]["label"] == "Stop relay theft tonight." and p["by"]["hook"][0]["call"] == "winner"
    assert p["next"]["hooks"] == "Stop relay theft tonight." and p["next"]["scenes"] == [sc]
    bad = client.post(f"/api/runs/{rid}/results", files={"file": ("x.csv", b"Ad name,Impressions\nOTHER,10\n", "text/csv")})
    assert bad.status_code == 400 and "ads.csv" in bad.json()["detail"]


def test_the_platform_is_aurum_and_the_brand_kit_is_the_client_brand(client):
    """The brand kit held the platform's name too: a kit with Thorne & Vale's logo was named "Aurum", and naming it
    Thorne & Vale would have renamed the app (2026-12-09). The app is always Aurum; the kit is only the client brand."""
    from app import finishing, main
    old = main.BRAND_FILE.read_text() if main.BRAND_FILE.exists() else None
    try:
        main.BRAND_FILE.write_text('{"name": "Studio Desk", "tagline": "AI video studio", "end_card_text": "Studio Desk"}')
        b = client.get("/api/brand").json()
        assert (b["name"], b["end_card_text"]) == ("", "")              # the platform's old name was only a default
        main.BRAND_FILE.write_text('{"name": "Aurum"}')
        assert client.get("/api/brand").json()["name"] == ""
        main.BRAND_FILE.write_text('{"name": "Thorne & Vale"}')
        cfg = client.get("/api/config").json()
        assert cfg["studio"]["name"] == "Aurum" and cfg["brand"]["name"] == "Thorne & Vale"
        assert cfg["brand"]["end_card_text"] == "Thorne & Vale"          # the end card says the client brand
        prov = finishing.provenance({"id": "j", "task_type": "mix", "provider": "local", "params": {}}, cfg["brand"])
        assert prov["generator"] == "Aurum"                               # made with the platform, for the client
    finally:
        if old is None:
            main.BRAND_FILE.unlink(missing_ok=True)
        else:
            main.BRAND_FILE.write_text(old)


def test_storyboard_spends_video_only_on_approved_stills_and_joins_the_picked_clips(client, photos, monkeypatch):
    """Keyframes first: an unapproved or failed still is never animated; every clip gets the motion check."""
    from app import review
    with __import__("pytest").raises(ValueError):
        recipes.parse_shots("A shot // Zoom wildly")
    f = {"product_photo": photos["product"]["id"], "product_name": "A grey key box", "project_code": "TEST",
         "shots": "The closed box on a console // Push in\nA hand drops the key inside // Static", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    assert run["status"] == "done", run.get("error")
    assert run["fields"]["product_name"] == "grey key box"     # typed with its article: "the A grey key box" before
    assert "The grey key box." in recipes._video_prompt(run["fields"]["_shots"][0], {**run["fields"], "product_name": "a grey key box"})
    rid = run["id"]
    shots = run["fields"]["_shots"]
    assert len(shots) == 2 and all(s["key"] for s in shots) and shots[1]["camera"] == "Static"
    assert run["fields"]["person_ref"] == shots[0]["key"]                     # the first still sets person and place
    assert "person reference" not in recipes._keyframe_prompt(0, run["fields"], recipes.ACT["brand"]()[0])
    assert "person reference" in recipes._keyframe_prompt(1, run["fields"], recipes.ACT["brand"]()[0])
    assert client.post(f"/api/runs/{rid}/animate", json={"takes": 1}).status_code == 400   # nothing approved
    assert client.get(f"/api/runs/{rid}/animate/quote").json()["note"] == recipes.QUOTE_NONE_APPROVED
    review.mark(shots[1]["key"], False, "Three hands")
    assert client.post(f"/api/runs/{rid}/shots/1", json={"approve": True}).status_code == 400   # failed still
    client.post(f"/api/runs/{rid}/shots/0", json={"approve": True})
    q = client.get(f"/api/runs/{rid}/animate/quote?takes=2").json()
    assert q["shots"] == [1] and q["seconds"] == 4 and q["takes"] == 2
    r = client.post(f"/api/runs/{rid}/animate", json={"takes": 2}).json()
    assert len(r["fields"]["_shots"][0]["videos"]) == 2 and not r["fields"]["_shots"][1]["videos"]
    vids = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for v in x["fields"]["_shots"][0]["videos"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)["fields"]["_shots"][0]["videos"]
    assert all(v["vcheck"] and v["vcheck"]["verdict"] for v in vids)
    assert client.post(f"/api/runs/{rid}/assemble").status_code == 400          # shot 2 has no clip yet
    q = client.get(f"/api/runs/{rid}/animate/quote").json()
    assert q["shots"] == [] and q["note"] == recipes.QUOTE_ALL_DONE   # shot 1 has clips: not again unless asked, and says so
    assert client.get(f"/api/runs/{rid}/animate/quote?shot=0").json()["shots"] == [1]
    # shot 2: a new still, approve it, animate, pick
    before = len(client.get(f"/api/runs/{rid}").json()["fields"]["_shots"][1]["takes"])
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: limit > 4.0)   # alike, not an echo
    keys = client.post(f"/api/runs/{rid}/shots/1/keyframes", json={"count": 1})
    assert keys.status_code == 200
    takes = wait_until(lambda: (lambda x: x if not (x["fields"].get("_kbusy") or {}).get("1") else None)(client.get(f"/api/runs/{rid}").json()))
    # a paid still is never dropped, even when it looks like the old one: same-room shots differ little
    # (3 of 4 real stills were thrown away as "near copies", 2026-12-08)
    assert len(takes["fields"]["_shots"][1]["takes"]) == before + 1
    new = [t for t in takes["fields"]["_shots"][1]["takes"] if t != shots[1]["key"]]
    client.post(f"/api/runs/{rid}/shots/1", json={"pick": new[-1]})
    assert client.post(f"/api/runs/{rid}/shots/1", json={"approve": True}).status_code == 200
    client.post(f"/api/runs/{rid}/animate", json={"takes": 1})
    run = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for s in x["fields"]["_shots"] for v in s["videos"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    for i, s in enumerate(run["fields"]["_shots"]):
        client.post(f"/api/runs/{rid}/shots/{i}", json={"video": s["videos"][0]["job"]})
    r = client.post(f"/api/runs/{rid}/assemble")
    assert r.status_code == 200, r.text
    film = wait_until(lambda: (lambda x: x if (x.get("film") or {}).get("url") else None)(client.get(f"/api/runs/{rid}").json()), 120)["film"]
    assert film["status"] == "succeeded"


def test_an_ads_light_and_lengths_reach_the_free_clips_and_the_film(client, photos, monkeypatch):
    """Copied from a dark watch ad: shots lit out of black, 1.1-3.8 s long. The free clips were made 5 s with one even
    light and joined with plain cuts, so the film read as a slideshow (2026-12-09)."""
    import cv2
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Close-up: the closed box // Push in\nHero shot: the closed box // Pull back", "shot_seconds": "4",
         "shot_lengths": [1.2, 2.5], "shot_fades": ["both", ""]}
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: False)   # test stills look alike
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    for i in range(2):
        assert client.post(f"/api/runs/{rid}/shots/{i}", json={"approve": True}).status_code == 200
    assert client.post(f"/api/runs/{rid}/animate", json={"takes": 1, "priority": "free"}).status_code == 200
    run = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for s in x["fields"]["_shots"] for v in s["videos"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    jobs = [store.get_job(s["videos"][0]["job"]) for s in run["fields"]["_shots"]]
    assert jobs[0]["params"].get("used") == 1.2 and jobs[0]["params"].get("sweep") is True
    assert jobs[1]["params"].get("used") == 2.5 and not jobs[1]["params"].get("sweep")
    for i, s in enumerate(run["fields"]["_shots"]):
        client.post(f"/api/runs/{rid}/shots/{i}", json={"video": s["videos"][0]["job"]})
    assert client.post(f"/api/runs/{rid}/assemble").status_code == 200
    film = wait_until(lambda: (lambda x: x if (x.get("film") or {}).get("url") else None)(client.get(f"/api/runs/{rid}").json()), 120)["film"]
    path = recipes.OUTPUTS / film["url"].rsplit("/", 1)[-1]
    cap = cv2.VideoCapture(str(path))
    ok, first = cap.read()
    cap.set(cv2.CAP_PROP_POS_FRAMES, 14)
    ok2, mid = cap.read()
    assert ok and ok2 and first.mean() < 0.3 * mid.mean()                # the first shot rises out of black
    # with a logo in the brand kit, the film ends on it (storyboard films had no brand at all, 2026-12-09)
    from app import finishing, media
    logo = np.full((100, 500, 3), 255, np.uint8)
    cv2.putText(logo, "BRAND", (20, 75), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (20, 20, 20), 6)
    lp = path.parent / "test_logo.png"
    cv2.imwrite(str(lp), logo)
    brand0 = recipes.ACT["brand"]
    monkeypatch.setitem(recipes.ACT, "brand", lambda kit=None: (brand0(kit)[0], lp))
    assert client.post(f"/api/runs/{rid}/assemble").status_code == 200
    run = client.get(f"/api/runs/{rid}").json()
    assert run["fields"].get("_end_card")
    film2 = recipes.OUTPUTS / store.get_job(run["fields"]["_film"])["output_path"]
    assert abs(media.probe(film2)["seconds"] - (1.2 + 2.5 + finishing.CARD_SECONDS)) < 0.25


def test_an_agency_keeps_a_brand_kit_per_client_and_each_run_keeps_its_own(client, photos):
    """One brand kit held one client: switching to another client meant overwriting Thorne & Vale (2026-12-09)."""
    from app import main
    saved = {f: f.read_text() if f.exists() else None for f in (main.BRAND_FILE, main.KITS_FILE)}
    try:
        main.KITS_FILE.unlink(missing_ok=True)
        main.BRAND_FILE.write_text('{"name": "Thorne & Vale", "pronunciations": "Thorne & Vale = Thorn and Vale"}')
        first = client.get("/api/brands").json()
        assert [k["name"] for k in first["kits"]] == ["Thorne & Vale"]
        tv = first["active"]
        made = client.post("/api/brands", json={"name": "Acme Coffee"}).json()
        acme = made["active"]
        assert acme != tv and client.get("/api/brand").json()["name"] == "Acme Coffee"
        assert client.get("/api/brand", params={"kit": tv}).json()["name"] == "Thorne & Vale"     # kept, not overwritten
        assert client.delete(f"/api/brands/{acme}").status_code == 400                            # not the one in use
        # a run started for Thorne & Vale while Acme is in use keeps Thorne & Vale for every later step
        f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
             "shots": "The closed box on a console // Push in", "shot_seconds": "5", "brand_kit": tv}
        run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
        assert run["fields"]["brand_kit"] == tv
        assert recipes.ACT["brand"](run["fields"]["brand_kit"])[0]["name"] == "Thorne & Vale"
        # its closing logo comes from its own kit (Thorne & Vale has a logo, Acme in use has none)
        client.post(f"/api/brands/{tv}/use"); client.put("/api/brand", json={"logo": photos["step0"]["id"]})
        client.post(f"/api/brands/{acme}/use")
        assert recipes._end_card(run["fields"], "9:16") and recipes._end_card({**run["fields"], "brand_kit": acme}, "9:16") is None
        said = client.post("/api/audio", json={"kind": "tts", "text": "Thorne & Vale keeps it quiet.", "brand_kit": tv}).json()
        said = said[0] if isinstance(said, list) else said
        assert "Thorn and Vale" in store.get_job(said["id"])["params"]["text"]                    # its own pronunciations
        f.pop("brand_kit")                                                                       # none chosen: the one in use
        run2 = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
        assert run2["fields"]["brand_kit"] == acme
        assert client.post(f"/api/brands/{tv}/use").json()["active"] == tv
        assert [k["name"] for k in client.delete(f"/api/brands/{acme}").json()["kits"]] == ["Thorne & Vale"]
    finally:
        for fp, txt in saved.items():
            if txt is None:
                fp.unlink(missing_ok=True)
            else:
                fp.write_text(txt)


def test_finished_film_gets_voice_said_right_music_level_and_captions(client, photos):
    from app import main
    old = main.BRAND_FILE.read_text() if main.BRAND_FILE.exists() else None
    try:
        main.BRAND_FILE.write_text('{"pronunciations": "Thorne & Vale = Thorn and Vale"}')
        f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
             "shots": "The closed box on a console // Push in", "shot_seconds": "5"}
        rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
        client.post(f"/api/runs/{rid}/shots/0", json={"approve": True})
        client.post(f"/api/runs/{rid}/animate", json={"takes": 1})
        run = wait_until(lambda: (lambda x: x if x["fields"]["_shots"][0]["videos"][0]["status"] == "done" else None)(client.get(f"/api/runs/{rid}").json()), 120)
        client.post(f"/api/runs/{rid}/shots/0", json={"video": run["fields"]["_shots"][0]["videos"][0]["job"]})
        client.post(f"/api/runs/{rid}/assemble")
        wait_until(lambda: (client.get(f"/api/runs/{rid}").json().get("film") or {}).get("url"), 120)
        too_long = "Your car key talks to thieves all night long, and Thorne & Vale keeps it quiet with two layers of shielding, tested with the latch closed every single time."
        assert client.get(f"/api/runs/{rid}/finish/quote", params={"script": too_long}).json()["fit"]["level"] == "warn"
        assert client.post(f"/api/runs/{rid}/finish", json={"script": too_long}).status_code == 400     # refused before paying
        script = "Thorne & Vale keeps your key quiet."
        q = client.get(f"/api/runs/{rid}/finish/quote", params={"script": script}).json()
        assert q["spoken"] == "Thorn and Vale keeps your key quiet."
        r = client.post(f"/api/runs/{rid}/finish", json={"script": script, "voice": "Serene", "music": True, "captions": True,
                                                         "shapes": ["1:1", "16:9"], "delivery": {"stability": 0.3, "style": 0.6}})
        assert r.status_code == 200, r.text
        fin = wait_until(lambda: (lambda x: x["finished"] if x.get("finished", {}).get("status") in ("done", "failed") else None)(
            client.get(f"/api/runs/{rid}").json()), 120)
        assert fin["status"] == "done", fin.get("error")
        tts = store.get_job(recipes.get_run(rid)["fields"]["_finish"]["jobs"]["voice:main"])
        assert tts["params"]["text"] == "Thorn and Vale keeps your key quiet." and tts["params"]["script"] == script
        assert fin["url"] and fin["srt"]
        srt = client.get(fin["srt"]).text
        assert "Thorne & Vale" in srt                                    # captions keep the written name
        assert any("LUFS" in c["text"] for c in fin["checks"])
        assert set(fin["shapes"]) == {"1:1", "16:9"} and all(v["url"] and v["why"] for v in fin["shapes"].values())
        from app import media as _m
        sq = _m.probe(main.OUTPUTS / fin["shapes"]["1:1"]["url"].split("/")[-1])
        assert (sq["width"], sq["height"]) == (1080, 1080)
        assert tts["params"]["stability"] == 0.3 and tts["params"]["style"] == 0.6      # how it's spoken reaches the voice
        # fine-tuning the voice afterwards: a free preview, then a remix with the same voice and music
        jobs_before = dict(recipes.get_run(rid)["fields"]["_finish"]["jobs"])
        pv = client.post(f"/api/runs/{rid}/finish/tune/preview", json={"tone": {"preset": "close", "speed": 0.9}})
        assert pv.status_code == 200 and client.get(pv.json()["url"]).status_code == 200
        assert client.post(f"/api/runs/{rid}/finish/tune", json={"tone": {"preset": "close", "warmth": 9}}).status_code == 200
        fin2 = wait_until(lambda: (lambda x: x["finished"] if x.get("finished", {}).get("status") in ("done", "failed") else None)(
            client.get(f"/api/runs/{rid}").json()), 120)
        assert fin2["status"] == "done" and fin2["tone"]["warmth"] == 4.0 and fin2["tone"]["air"] == 3.0   # clamped, preset kept
        assert recipes.get_run(rid)["fields"]["_finish"]["jobs"] == jobs_before                         # no new voice or music
        assert fin2["url"] != fin["url"]
        # the same film in Korean: its own voice, captions in a font that has Hangul
        r = client.post(f"/api/runs/{rid}/finish", json={"script": script, "music": False, "captions": True,
                                                         "versions": [{"lang": "ko", "script": "차 키를 조용히 지켜요."}]})
        assert r.status_code == 200, r.text
        fin = wait_until(lambda: (lambda x: x["finished"] if x.get("finished", {}).get("status") in ("done", "failed") else None)(
            client.get(f"/api/runs/{rid}").json()), 120)
        assert fin["status"] == "done", fin.get("error")
        ko = fin["versions"][0]
        assert ko["lang"] == "ko" and ko["url"] and "차 키를" in client.get(ko["srt"]).text
        assert store.get_job(recipes.get_run(rid)["fields"]["_finish"]["jobs"]["voice:ko"])["params"]["language"] == "ko"
        assert not any("empty boxes" in c["text"] for c in ko["checks"]) or not any("burned" in c["text"] for c in ko["checks"])
    finally:
        if old is None:
            main.BRAND_FILE.unlink(missing_ok=True)
        else:
            main.BRAND_FILE.write_text(old)


def _clip_job(model, prompt, verdict, morph=False):
    import json as _j
    j = store.create_job(task_type="image_to_video", provider="mock", model=model, params={"prompt": prompt}, inputs={})
    checks = [{"level": "warn", "text": "The product changes shape or detail at 1.0 s. Look closely before using it."}] if morph else []
    store.update_job(j["id"], status="succeeded", output_path="x.mp4", inputs=_j.dumps({"vcheck": {"verdict": verdict, "checks": checks}}))
    return j


def test_the_whole_video_check_is_asked_for_from_a_finished_video_and_kept_with_it(client, monkeypatch):
    """The route for the whole-video check: refused until it is set up, a quote that says the price is not known
    beforehand, and the result kept on the video with what it cost (2026-12-13)."""
    import json as _j
    from app import filmreview
    j = store.create_job(task_type="sequence", provider="local", model="ffmpeg", params={"prompt": "Edit of 2 clips", "lengths": [1.0, 2.0]}, inputs={})
    store.update_job(j["id"], status="succeeded", output_path="film_x.mp4", inputs=_j.dumps({}))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert client.get("/api/config").json()["film_review"]["available"] is False
    r = client.post(f"/api/jobs/{j['id']}/film-review", json={})
    assert r.status_code == 400 and "OpenAI key" in r.json()["detail"]
    q = client.post(f"/api/jobs/{j['id']}/film-review", json={"quote": True}).json()
    assert q["usd"] is None and "isn't known beforehand" in q["note"] and q["available"] is False
    pic = store.create_job(task_type="image_gen", provider="mock", model="m", params={}, inputs={})
    store.update_job(pic["id"], status="succeeded", output_path="p.png")
    assert client.post(f"/api/jobs/{pic['id']}/film-review", json={}).status_code == 400          # a picture is not a video
    seen = {}
    monkeypatch.setattr(filmreview, "available", lambda: (True, ""))
    def fake(video, card, pid, lengths, lang):
        seen.update(video=str(video), card=card, lengths=lengths, lang=lang)
        return {"verdict": "fail", "by": "gpt-6.3-astra", "findings": [{"check": "same", "title": "The product changes between shots", "at": 1.2, "shot": 2, "what": "x"}],
                "summary": "s", "tokens": {"in": 10, "out": 1}, "usd": 0.31}
    monkeypatch.setattr(filmreview, "review", fake)
    card = client.post("/api/products", json={"name": "Watched box", "size": "19 x 12 x 7 cm"}).json()
    out = client.post(f"/api/jobs/{j['id']}/film-review", json={"product": card["id"], "lang": "ko"}).json()
    fr = out["inputs"]["freview"]
    assert fr["verdict"] == "fail" and fr["usd"] == 0.31 and fr["product"] == "Watched box" and fr["at"]
    assert seen["video"].endswith("film_x.mp4") and seen["card"]["name"] == "Watched box" and seen["lengths"] == [1.0, 2.0] and seen["lang"] == "ko"
    assert any(u["provider"] == "openai" and u["cost_usd"] == 0.31 for u in store.usage_rows())      # it shows in Spend


def test_a_film_says_which_clips_were_made_before_the_product_card_changed(client):
    """Four shots of a film were made four days before the product card's facts were corrected and went back into the
    film as they were, under a caption that said every shot was up to date (2026-12-13). A card now keeps when what it
    says last changed, and joining clips names the ones made before that."""
    import re, time
    from app import products
    from app.routes import jobs as jobs_route
    old = [_clip_job("m", "The box on a shelf", "ok")["id"] for _ in range(2)]
    time.sleep(1.1)
    card = client.post("/api/products", json={"name": "Dated box", "size": "19 x 12 x 7 cm", "facts": ["Latch: two flat halves"]}).json()
    assert card["changed_at"]
    time.sleep(1.1)
    new = _clip_job("m", "The box on a shelf", "ok")["id"]
    said = products.made_before_change([jobs_route._picture_time(c) for c in old + [new]])
    mine = [n for n in said if '"Dated box"' in n]
    assert len(mine) == 1 and mine[0].startswith("2 of these 3 clips (clip 1, 2) come from pictures made before"), said
    assert not [n for n in products.made_before_change([jobs_route._picture_time(new)]) if '"Dated box"' in n]
    # saving the card as it is moves nothing; changing a fact does
    again = client.post("/api/products", json={"id": card["id"], "name": "Dated box", "size": "19 x 12 x 7 cm", "facts": ["Latch: two flat halves"]}).json()
    assert again["changed_at"] == card["changed_at"]
    time.sleep(1.1)
    changed = client.post("/api/products", json={"id": card["id"], "name": "Dated box", "size": "19 x 12 x 7 cm", "facts": ["Latch: two flat halves, pin heads at the top"]}).json()
    assert changed["changed_at"] > card["changed_at"]
    assert [n for n in products.made_before_change([jobs_route._picture_time(new)]) if '"Dated box"' in n and n.startswith("1 of these 1 clips")]
    assert re.search("[가-힣]", _korean(mine)[0]) and "Dated box" in _korean(mine)[0]


def test_a_camera_move_that_keeps_breaking_on_a_model_is_flagged_with_a_better_one(client, photos, monkeypatch):
    """Learning from the motion check: a move is only called risky with enough clips, and the storyboard warns
    before video credits are spent."""
    from app import motion_stats as ms
    m = "learn-test-model"
    for i in range(6):
        _clip_job(m, "Smooth orbit around the box", "warn" if i < 5 else "ok", morph=i < 5)
        _clip_job(m, "Slow push-in on the box", "ok")
    for i in range(2):
        _clip_job(m, "Handheld sway near the box", "warn", morph=True)
    rows = {r["camera"]: r for r in ms.stats() if r["model"] == m}
    assert rows["Orbit"]["call"] == "risky" and rows["Push in"]["call"] == "ok" and rows["Handheld"]["call"] == "too few"
    a = ms.advice(m, "Orbit left")
    assert a and a["instead"] == "Push in" and "5 of 6" in a["text"] and "changed shape" in a["text"]
    assert ms.advice(m, "Push in") is None and ms.advice(m, "Handheld") is None
    # the storyboard warns before animating an orbit on that model, and records the move on the clip
    monkeypatch.setitem(recipes.ACT, "video_model", lambda: m)
    monkeypatch.setitem(recipes.ACT, "route", lambda text, cam, secs, ratio, priority="balanced": {
        "pick": {"provider": "mock", "name": m, "model": m, "seconds": secs, "ratio": ratio, "audio": False, "credits": 0},
        "runner_up": None, "why": "", "why_parts": []})
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "The box on a console // Orbit left", "shot_seconds": "4"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    run = client.get(f"/api/runs/{rid}").json()
    assert "Orbit left" in run["camera_advice"] and "Push in" not in run["camera_advice"]
    client.post(f"/api/runs/{rid}/shots/0", json={"approve": True})
    q = client.get(f"/api/runs/{rid}/animate/quote").json()
    assert q["warnings"] and q["warnings"][0]["shot"] == 1 and q["warnings"][0]["instead"] == "Push in"
    r = client.post(f"/api/runs/{rid}/animate", json={"takes": 1}).json()
    jid = r["fields"]["_shots"][0]["videos"][0]["job"]
    assert store.get_job(jid)["params"]["camera"] == "Orbit left"



def test_clips_made_before_the_motion_check_can_be_checked_later(client, photos):
    import json as _j
    r = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"], "duration": 4})
    jid = (r.json()[0] if isinstance(r.json(), list) else r.json())["id"]
    j = wait_until(lambda: (lambda x: x if x["status"] == "succeeded" else None)(client.get(f"/api/jobs/{jid}").json()), 120)
    inputs = {k: v for k, v in j["inputs"].items() if not k.startswith("vcheck")}
    store.update_job(jid, inputs=_j.dumps(inputs))
    assert client.post("/api/quality/backfill").json()["checked"] >= 1
    assert store.get_job(jid)["inputs"]["vcheck"]["verdict"]


def test_delivered_shapes_say_how_each_was_made(client, photos):
    r = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"], "duration": 4})
    jid = (r.json()[0] if isinstance(r.json(), list) else r.json())["id"]
    wait_until(lambda: (lambda x: x if x["status"] == "succeeded" else None)(client.get(f"/api/jobs/{jid}").json()), 120)
    d = client.post(f"/api/jobs/{jid}/deliver", json={"formats": ["9:16", "16:9"], "fit": "follow", "label": True, "end_card": False})
    assert d.status_code == 200, d.text
    files = [f for f in d.json()["files"] if f["format"] != "provenance"]
    assert {f["format"] for f in files} == {"9:16", "16:9"} and all(f.get("how") for f in files)
    assert sum(1 for f in d.json()["files"] if f["format"] == "provenance") == 1



def test_stills_get_the_product_found_by_claude_when_the_local_match_isnt_sure(client, photos, monkeypatch):
    """Generated stills redraw the product, so the local match often can't be sure; with automatic checks on,
    Claude finds it; a person's mark is never replaced."""
    from app import review
    monkeypatch.setattr(review, "available", lambda: True)
    monkeypatch.setattr(review, "locate", lambda scene, product, name: (0.2, 0.3, 0.7, 0.8))
    monkeypatch.setitem(recipes.ACT, "brand", lambda kit=None: ({"auto_review": True}, None))
    monkeypatch.setattr(recipes, "_auto_review", lambda run, key, a: None)
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "The box on a console // Push in", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    sh = client.get(f"/api/runs/{run['id']}").json()["fields"]["_shots"][0]
    assert sh["box_by"] in ("auto-local", "auto-claude") and sh["box"]
    client.post(f"/api/assets/{sh['key']}/box", json={"box": [0.1, 0.1, 0.4, 0.4]})
    recipes.auto_mark(sh["key"], photos["product"]["id"], "grey key box", True)
    assert review.marked_box(sh["key"]) == (0.1, 0.1, 0.4, 0.4) and review.box_source(sh["key"]) == "person"


def test_any_video_can_be_finished_and_two_voices_never_stack(client, photos):
    """Finishing reaches every template's video, not just the storyboard; a video that already speaks gets its
    sound removed under a new voice instead of two voices at once."""
    r = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"], "duration": 5})
    clip = (r.json()[0] if isinstance(r.json(), list) else r.json())["id"]
    wait_until(lambda: (lambda x: x if x["status"] == "succeeded" else None)(client.get(f"/api/jobs/{clip}").json()), 120)
    tts = client.post("/api/audio", json={"kind": "tts", "text": "An old line.", "voice": "Serene"}).json()
    tts = (tts[0] if isinstance(tts, list) else tts)["id"]
    t = wait_until(lambda: (lambda x: x if x["status"] == "succeeded" else None)(client.get(f"/api/jobs/{tts}").json()), 120)
    mix = client.post(f"/api/jobs/{clip}/mix", json={"layers": [{"asset": t["inputs"]["result_asset"]["id"], "kind": "voice"}]}).json()
    mid = mix["id"]
    q = client.post(f"/api/jobs/{mid}/finish/quote", json={"script": "Keep your key quiet."}).json()
    assert q["has_voice"] and "already has a voiceover" in q["sound_note"]
    bad = client.post(f"/api/jobs/{mid}/finish", json={"script": "Keep your key quiet.", "original": 0.3})
    assert bad.status_code == 400 and "already has a voiceover" in bad.json()["detail"]
    ok = client.post(f"/api/jobs/{mid}/finish", json={"script": "Keep your key quiet.", "music": True, "shapes": ["1:1"]})
    assert ok.status_code == 200, ok.text
    fin = wait_until(lambda: (lambda x: x["finished"] if (x.get("finished") or {}).get("status") in ("done", "failed") else None)(
        client.get(f"/api/jobs/{mid}/finish").json()), 120)
    assert fin["status"] == "done", fin.get("error")
    assert store.get_job(mid)["inputs"]["finish"]["original"] == 0.0 and fin["url"] and "1:1" in fin["shapes"]
    # a plain clip: music only, its own sound kept quietly under
    ok = client.post(f"/api/jobs/{clip}/finish", json={"script": "", "music": True, "shapes": []})
    assert ok.status_code == 200, ok.text
    fin = wait_until(lambda: (lambda x: x["finished"] if (x.get("finished") or {}).get("status") in ("done", "failed") else None)(
        client.get(f"/api/jobs/{clip}/finish").json()), 120)
    assert fin["status"] == "done" and store.get_job(clip)["inputs"]["finish"]["original"] == 0.3
    # a music-only film remixes for free too (it was refused for having no voiceover, 2026-12-09)
    assert client.post(f"/api/jobs/{clip}/finish/tune", json={"tone": {}}).status_code == 200



def test_later_stills_take_the_first_one_as_the_place(client, photos):
    """One keyframe came out on a black marble table while the others were on oak: stills were made at the same
    time, so none could follow the first one's room (2026-12-08)."""
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "The box on a console // Push in\nA hand drops the key inside // Static", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    fl = recipes.get_run(run["id"])["fields"]
    refs = recipes._keyframe_refs(1, fl)
    assert any(r["tag"] == "place" and r["asset"] == fl["_shots"][0]["key"] for r in refs) or fl["person_ref"] == fl["_shots"][0]["key"]
    assert "same table surface" in recipes._keyframe_prompt(1, fl, recipes.ACT["brand"]()[0])
    jobs = [j for j in store.list_jobs(50) if j["task_type"] == "image_gen" and fl["_shots"][1]["key"] == (j["inputs"].get("result_asset") or {}).get("id")]
    assert jobs and any(r.get("asset") == fl["_shots"][0]["key"] for r in jobs[0]["params"].get("refs", [])) or fl["person_ref"] == fl["_shots"][0]["key"]


def test_a_closed_shot_is_drawn_from_closed_photos_not_the_open_main_photo(client, photos):
    """The main product photo showed the box open; closed shots copied its raised lining and split latch
    (real stills, 2026-12-08)."""
    from app import products
    assert recipes.shot_state("The lid is fully closed; the hand presses the latch flat") == "closed"
    assert recipes.shot_state("A hand drops the key into the open box") == "open"
    card = products.save({"name": "State card", "facts": ["Lining: soft warm grey"], "colours": ["lining = #89817b"],
                          "photos": [{"asset": photos["product"]["id"], "part": "box open"},
                                     {"asset": photos["step0"]["id"], "part": "latch, closed"}]})
    try:
        assert any("whole product closed" in g for g in products.gaps(card, ["The lid is closed and the latch fastened"]))
        f = {"product_photo": photos["product"]["id"], "product_card": card["id"], "product_name": "key box",
             "_shots": [{"text": "The box on a console", "camera": "Push in", "key": None},
                        {"text": "The lid is fully closed; the hand presses the latch flat", "camera": "Static", "key": None}]}
        refs = recipes._keyframe_refs(1, f)
        assert refs[0]["asset"] == photos["step0"]["id"] and refs[-1]["tag"] == "product_other_state"
        p = recipes._keyframe_prompt(1, f, recipes.ACT["brand"]()[0])
        assert "do not copy its open state" in p and "nothing of the inside" in p
        assert "latch is fastened" not in p and "lid sits flush" not in p   # in words true of any product that closes
        card = products.save({**card, "photos": card["photos"] + [{"asset": photos["step1"]["id"], "part": "box closed, front"}],
                              "colours": ["lining = #89817b"]})
        f["product_card"] = card["id"]
        refs = recipes._keyframe_refs(1, f)
        assert refs[0]["asset"] == photos["step1"]["id"] and photos["product"]["id"] not in [r["asset"] for r in refs]
        assert not any("whole product closed" in g for g in products.gaps(card, ["The lid is closed"]))
    finally:
        products.delete(card["id"])


def test_a_close_up_of_closed_hardware_keeps_the_lessons_that_apply_for_any_product(client, photos):
    """Two close-ups of a fastened latch came back with screws and a square plate (a fact named the base plate's screws,
    seen only open) and with a hinge column on one side (seen at an angle; the only close-up is straight on). The
    lessons that apply were crowded out by a full card, inside-only facts, a hands lesson in a shot with no one and the
    ad's cutting pace in the look; and the prompt named an open photo that wasn't sent (2026-12-09). Any product."""
    from app import lessons, products
    card = products.save({"name": "Bag card", "size": "30 x 20 x 10 cm",
                          "facts": ["Buckle: a flat brass plate with one pin, fastened over the strap",
                                    "Inner lining: soft green cotton with a small pocket inside, " + "seen only when open, " * 6,
                                    "Interior: two compartments divided by a padded wall, " + "seen only when open, " * 6]
                                   + [f"Fact {n}: the leather stays exactly as in the photos, " * 2 for n in range(9)],
                          "colours": [{"part": "inner lining", "hex": "#335533", "name": "green"},
                                      {"part": "outer leather", "hex": "#553322", "name": "brown"}],
                          "avoid": ["A curved buckle"],
                          "photos": [{"asset": photos["step2"]["id"], "part": "bag open, flap up"},
                                     {"asset": photos["step0"]["id"], "part": "buckle, closed"},
                                     {"asset": photos["step1"]["id"], "part": "bag closed, front"}]})
    specific = lessons.add("Buckle pin drawn twice", "Is there one pin?", "The buckle has exactly one pin.", product=card["id"])
    try:
        f = {"product_photo": photos["step1"]["id"], "product_card": card["id"], "product_name": "leather bag",
             "look": "Dark studio, black background; steady cutting, 8 shots, 1.8 s on average",
             "_shots": [{"text": "Wide shot: the bag on a table", "camera": "Push in", "key": photos["step1"]["id"]},
                        {"text": "Close-up: the brass buckle on the flap", "camera": "Static", "key": None}]}
        p = recipes._keyframe_prompt(1, f, {})
        assert len(p) <= recipes.PROMPT_MAX
        assert "hides its fixings" in p and "straight-on angle" in p      # the general lessons for hardware up close
        assert "exactly one pin" in p                                     # the product's own lesson survives first
        assert "five fingers" not in p and "cutting" not in p             # nothing about hands or film pace
        assert "green" not in p and "compartments" not in p               # the inside of a closed product
        assert "bag open, flap up" not in p and "buckle, closed" in p     # only the photos that are sent
        assert "outer leather #553322" in p
        assert "five fingers" not in recipes._keyframe_prompt(1, {**f, "product_card": None}, {})   # room, still no hands
        # chrome drawn dull dark grey beside brightly lit suede in a black studio (2026-12-09)
        assert "Polished metal parts are mirrors" in recipes._keyframe_prompt(1, {**f, "product_card": None}, {})
        assert "five fingers" in recipes._keyframe_prompt(1, {**f, "product_card": None, "_shots": [f["_shots"][0], {
            "text": "Close-up: a hand rests on the buckle", "camera": "Static", "key": None}]}, {})
        warn = recipes.shot_warnings("Close-up of the latch from a low three-quarter angle")
        assert any("straight on" in w for w in warn)
        assert not any("straight on" in w for w in recipes.shot_warnings("Close-up: the latch, lit from the side"))
        assert any("straight on" in w for w in recipes.shot_warnings("Side view: the closed box in profile"))
    finally:
        lessons.remove(specific["id"])
        products.delete(card["id"])


def test_a_clip_prompt_stays_within_the_video_models_limit(client, photos):
    """Longer card facts made the clip prompt 1000+ characters, and animating a whole storyboard was refused
    (2026-12-09)."""
    from app import products
    card = products.save({"name": "Long latch card", "facts": [f"Latch detail {n}: " + "the chrome stays flat and bright, " * 4
                                                                for n in range(8)]})
    try:
        sh = {"text": "Close-up: the latch, seen straight on", "camera": "Push in"}
        p = recipes._video_prompt(sh, {"product_name": "key box", "product_card": card["id"]})
        assert len(p) <= 1000 and p.startswith("Close-up: the latch") and recipes.CAMERA["Push in"] in p
        assert "The real product: Latch detail 0" in p                    # the first facts are kept
    finally:
        products.delete(card["id"])


def test_a_full_prompt_drops_lessons_one_sentence_at_a_time():
    p = recipes._fit_prompt([(0, "H" * 2860), (1, "Known mistakes to avoid: Keep A. Keep B. Drop C."), (2, "People line.")])
    assert "Keep A." in p and "Drop C" not in p and "People" not in p and len(p) <= recipes.PROMPT_MAX


def test_a_black_studio_storyboard_keeps_its_look_and_takes_no_room_from_a_dark_first_still(client, photos, tmp_path):
    """8 black-studio stills (2026-12-09): the look was dropped for length from every prompt, a near-black first still
    was sent as the place so the model invented a wooden table and a wall, and a lid macro that said neither open nor
    closed was sent the open-box photo and drew a second latch on the lid."""
    from PIL import Image
    from app import products
    dark = tmp_path / "dark.png"
    img = np.zeros((400, 300, 3), np.uint8)
    img[60:64, 40:260] = 180                                             # only a thin lit edge on black
    Image.fromarray(img).save(dark)
    dark_id = assets.register(dark)["id"]
    card = products.save({"name": "Long card", "size": "19 x 12 x 7 cm",
                          "facts": [f"Fact {n}: " + "the suede and the chrome stay exactly as in the photos, " * 3 for n in range(20)],
                          "avoid": ["A curved U-shaped latch loop", "Visible stitching"],
                          "photos": [{"asset": photos["step2"]["id"], "part": "box open, lid up"},
                                     {"asset": photos["step0"]["id"], "part": "latch, closed"},
                                     {"asset": photos["step1"]["id"], "part": "box closed, front"}]})
    try:
        look = "Dark low-key studio, pure black background, one hard light"
        f = {"product_photo": photos["step1"]["id"], "product_card": card["id"], "product_name": "key box", "look": look,
             "_shots": [{"text": "Macro detail: the lid's top edge", "camera": "Push in", "key": dark_id},
                        {"text": "Macro detail: the seamless suede on the lid", "camera": "Pull back", "key": None}]}
        p = recipes._keyframe_prompt(1, f, {})
        assert look in p and len(p) <= recipes.PROMPT_MAX                # the look survives a card that fills the budget
        assert "nothing of the inside" in p                              # neither open nor closed said: closed
        refs = [r["asset"] for r in recipes._keyframe_refs(1, f)]
        assert photos["step2"]["id"] not in refs                         # never the open-box photo
        assert dark_id not in refs and "same table surface" not in p     # no room to copy from a black frame
        f["_shots"][0]["key"] = photos["step1"]["id"]                    # a lit first still is the place again
        assert photos["step1"]["id"] in [r["asset"] for r in recipes._keyframe_refs(1, f) if r["tag"] == "place"] \
            or "same table surface" in recipes._keyframe_prompt(1, f, {})
        assert recipes._shot_state("A hand drops the key into the open box", card) == "open"
    finally:
        products.delete(card["id"])


def test_a_storyboard_without_people_has_no_person_reference(client, photos):
    """A near-black product macro became the 'person' reference for a storyboard with no people (2026-12-09)."""
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Wide shot: the closed box on a console // Push in\nMacro detail: the latch // Static", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    assert run["status"] == "done", run.get("error")
    assert not run["fields"].get("person_ref")


def _three_shot_board(client, photos):
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Wide shot: the closed box // Push in\nMacro detail: the latch // Static\nHero shot: the box // Pull back",
         "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    assert run["status"] == "done", run.get("error")
    return run["id"]


def _in_own_loop(coro_fn, timeout=20):
    """Run coroutines on a fresh event loop in a thread; a frozen loop shows as the thread still running."""
    out = {}

    def go():
        try:
            asyncio.run(coro_fn())
        except BaseException as e:  # noqa: BLE001 - shown by the test
            out["error"] = e
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    if "error" in out:
        raise out["error"]
    return not t.is_alive()


def test_remaking_several_shots_at_once_doesnt_freeze_the_studio(client, photos, monkeypatch):
    """Three shots remade at once froze the whole server: each collector awaited its checks while holding the run's
    thread lock, and the next one blocked the event loop on it (2026-12-09)."""
    import time
    rid = _three_shot_board(client, photos)
    new = {f"job_{k}": photos[f"step{k}"]["id"] for k in range(3)}
    real = store.get_job
    monkeypatch.setattr(recipes.store, "get_job", lambda j: {"id": j, "status": "succeeded", "task_type": "image_gen",
                                                            "inputs": {"result_asset": {"id": new[j]}}} if j in new else real(j))
    monkeypatch.setattr(recipes, "auto_mark", lambda *a, **k: time.sleep(0.3) or {})
    monkeypatch.setattr(recipes, "_flag_echo", lambda *a, **k: time.sleep(0.3) or False)
    monkeypatch.setattr(recipes.metrics, "log", lambda *a, **k: None)

    async def three():
        await asyncio.gather(*(recipes._collect_keyframes(rid, k, [f"job_{k}"]) for k in range(3)))
    assert _in_own_loop(three), "the collectors froze the event loop"
    shots = recipes.get_run(rid)["fields"]["_shots"]
    assert all(new[f"job_{k}"] in shots[k]["takes"] for k in range(3))


def test_stills_being_waited_for_are_collected_after_a_restart(client, photos, monkeypatch):
    """A restart lost the waiting for three paid stills: they never joined their shots, which stayed 'being made'."""
    rid = _three_shot_board(client, photos)
    with recipes._run_lock(rid):
        run = recipes.get_run(rid)
        run["fields"]["_kbusy"] = {"1": ["job_r1"]}
        recipes._save(run)
    real = store.get_job
    monkeypatch.setattr(recipes.store, "get_job", lambda j: {"id": j, "status": "succeeded", "task_type": "image_gen",
                                                            "inputs": {"result_asset": {"id": photos["step2"]["id"]}}}
                        if j == "job_r1" else real(j))
    monkeypatch.setattr(recipes, "auto_mark", lambda *a, **k: {})
    monkeypatch.setattr(recipes, "_flag_echo", lambda *a, **k: False)
    monkeypatch.setattr(recipes.metrics, "log", lambda *a, **k: None)

    async def restart():
        assert recipes.resume_collectors() >= 1
        await asyncio.gather(*list(recipes._tasks))
    assert _in_own_loop(restart)
    f = recipes.get_run(rid)["fields"]
    assert photos["step2"]["id"] in f["_shots"][1]["takes"] and not f["_kbusy"].get("1")


def test_a_storyboard_still_can_be_fixed_in_part_and_the_fix_waits_to_be_picked(client, photos):
    """A car key came out with a car maker's logo; only the key is repainted, and the result is a new take."""
    import base64
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "A hand drops the key into the open box // Static", "shot_seconds": "4"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    sh = client.get(f"/api/runs/{rid}").json()["fields"]["_shots"][0]
    a = store and __import__("app.assets", fromlist=["get"]).get(sh["key"])
    m = Image.new("RGBA", (a["width"], a["height"]), (0, 0, 0, 0))
    from PIL import ImageDraw
    ImageDraw.Draw(m).rectangle([a["width"] * 0.4, a["height"] * 0.4, a["width"] * 0.6, a["height"] * 0.6], fill=(255, 0, 0, 255))
    buf = io.BytesIO(); m.save(buf, "PNG")
    mask = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    q = client.post(f"/api/runs/{rid}/shots/0/fix", json={"instruction": "a plain car key with no logo", "mask": mask, "quote_only": True})
    assert q.status_code == 200 and "credits" in q.json()
    r = client.post(f"/api/runs/{rid}/shots/0/fix", json={"instruction": "a plain car key with no logo", "mask": mask})
    assert r.status_code == 200, r.text
    done = wait_until(lambda: (lambda x: x if not (x["fields"].get("_kbusy") or {}).get("0") else None)(client.get(f"/api/runs/{rid}").json()))
    s2 = done["fields"]["_shots"][0]
    assert len(s2["takes"]) == 2 and s2["key"] == sh["key"]                 # offered, not swapped in
    from app import lessons
    assert "no logos or writing" in lessons.guards(None)


def test_auto_picks_a_model_per_shot_says_why_and_can_compare(client, photos, monkeypatch):
    """People don't know the models: Auto reads the shot, picks one, says why in a line, and can make the same
    shot on the runner-up to compare side by side."""
    import app.main as main
    r = client.get("/api/route", params={"prompt": "A man's hand places a key in the box", "duration": 5}).json()
    assert r["pick"]["provider"] == "mock" and r["need"]["hands"] and r["why_parts"]       # offline: the demo model
    j = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"],
                                           "duration": 4}).json()
    assert j["params"]["route"]["why"] and j["provider"] == "mock"
    two = {"pick": r["pick"], "runner_up": {**r["pick"], "name": "Second"}, "why": "w", "why_parts": ["w"]}
    monkeypatch.setattr(main, "_route", lambda req, task: two)
    j = client.post("/api/generate", json={"prompt": "Slow push-in on the box", "image": photos["product"]["id"],
                                           "duration": 4, "compare": True}).json()
    other = store.get_job(j["compare"])
    assert other and other["params"]["route"]["compare_of"] == j["id"]
    # a storyboard quote names the model and reason for each shot, and compare adds the runner-up
    monkeypatch.setitem(recipes.ACT, "route", lambda text, cam, secs, ratio, priority="balanced": two)
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "The box on a console // Static", "shot_seconds": "4"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    client.post(f"/api/runs/{rid}/shots/0", json={"approve": True})
    q = client.get(f"/api/runs/{rid}/animate/quote", params={"compare": True}).json()
    assert q["plan"][0]["why_parts"] == ["w"] and q["plan"][0]["compare"] == "Second"
    run = client.post(f"/api/runs/{rid}/animate", json={"takes": 1, "compare": True, "priority": "best"}).json()
    assert len(run["fields"]["_shots"][0]["videos"]) == 2 and run["fields"]["video_priority"] == "best"


def test_a_persons_word_on_a_clip_beats_the_motion_check_in_what_the_studio_learns(client):
    """Two real clips passed the motion check but were wrong by eye (a key stuck to the fingers, a latch sliding
    as one block, 2026-12-08); model choice must learn from what people reject."""
    from app import motion_stats as ms
    m = "eye-test-model"
    jobs = [_clip_job(m, "A hand rests on the box, static camera", "ok") for _ in range(3)]
    assert next(r for r in ms.stats() if r["model"] == m)["problems"] == 0
    r = client.post(f"/api/jobs/{jobs[0]['id']}/verdict", json={"ok": False, "note": "key sticks to the fingers"})
    assert r.status_code == 200 and r.json()["inputs"]["person_verdict"]["note"] == "key sticks to the fingers"
    row = next(r for r in ms.stats() if r["model"] == m)
    assert row["problems"] == 1 and row["by_eye"] == 1
    from app import router
    assert not router.read_need("Close view of the closed box on the open console").hands
    assert router.read_need("A man's hand places the key in the open box").hands


def test_a_storyboard_can_be_animated_for_free_with_camera_moves_on_the_stills(client, photos):
    """Without paying for AI video: each approved still becomes a clip by moving it like a camera (0 credits)."""
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "The box on a console // Push in", "shot_seconds": "3"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    client.post(f"/api/runs/{rid}/shots/0", json={"approve": True})
    q = client.get(f"/api/runs/{rid}/animate/quote", params={"priority": "free"}).json()
    assert q["credits"] == 0 and q["plan"][0]["model"].startswith("Camera move on the still")
    client.post(f"/api/runs/{rid}/animate", json={"takes": 1, "priority": "free"})
    run = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for v in x["fields"]["_shots"][0]["videos"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    v = run["fields"]["_shots"][0]["videos"][0]
    j = store.get_job(v["job"])
    assert j["provider"] == "still" and j["est_credits"] == 0 and v["vcheck"]["verdict"]


def test_direction_presets_fill_the_form_and_the_storyboard_shows_direction_notes(client, photos):
    p = client.get("/api/direction/presets").json()
    assert {x["id"] for x in p} >= {"premium", "reveal"}
    f = client.post("/api/direction/fill", json={"preset": "premium", "product_name": "grey key box"}).json()
    assert f["shots"].count("\n") == 3 and "light" in f["look"]
    assert client.post("/api/direction/check", json={"shots": f["shots"], "look": f["look"]}).json()["notes"] == []
    q = client.post("/api/templates/storyboard_film/quote", json={"fields": {"shots": f["shots"]}}).json()
    assert q["credits"] == 4 * recipes.SCENE_CREDITS                     # it said $0.00 before
    weak = "The box on a console // Static\nThe box on a console again // Static\nThe box once more // Static"
    notes = client.post("/api/direction/check", json={"shots": weak}).json()["notes"]
    assert any("same distance" in n["text"] for n in notes)
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
        "shots": weak, "shot_seconds": "4"}}).json()["id"])["id"]
    assert any("same distance" in n["text"] for n in client.get(f"/api/runs/{rid}").json()["direction"])


def test_a_still_that_copies_its_place_reference_cannot_be_approved(client, photos, monkeypatch):
    """A medium shot came back as the wide shot it was given as the place reference (1.3 grey levels apart,
    2026-12-08). It is kept, marked failed with the reason, and the direction notes say so."""
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: limit <= 4.0)   # only the echo check fires
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
        "shots": "Wide shot: the box on a console // Push in\nMacro detail: the latch // Static", "shot_seconds": "4"}}).json()["id"])["id"]
    run = client.get(f"/api/runs/{rid}").json()
    key = run["fields"]["_shots"][1]["key"]
    assert run["fields"]["_shots"][1]["takes"] == [key]                               # kept, not thrown away
    assert client.post(f"/api/runs/{rid}/shots/1", json={"approve": True}).status_code == 400
    assert any("same picture" in n["text"] for n in run["direction"])
    assert "own camera distance and angle" in recipes._keyframe_prompt(1, run["fields"], recipes.ACT["brand"]()[0])


def test_a_finished_storyboard_gets_sound_effects_on_its_cuts_and_details(client, photos):
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Wide shot: the box on a console // Handheld\nClose-up: a hand presses the latch shut // Static", "shot_seconds": "3"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    for i, sh in enumerate(client.get(f"/api/runs/{rid}").json()["fields"]["_shots"]):
        recipes.review.mark(sh["key"], True, "ok")        # the mock draws the same picture for every shot
        assert client.post(f"/api/runs/{rid}/shots/{i}", json={"approve": True}).status_code == 200
    client.post(f"/api/runs/{rid}/animate", json={"takes": 1, "priority": "free"})
    run = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for s in x["fields"]["_shots"] for v in s["videos"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    for i, sh in enumerate(run["fields"]["_shots"]):
        client.post(f"/api/runs/{rid}/shots/{i}", json={"video": sh["videos"][0]["job"]})
    client.post(f"/api/runs/{rid}/assemble")
    wait_until(lambda: (lambda x: x if (x.get("film") or {}).get("url") else None)(client.get(f"/api/runs/{rid}").json()), 120)
    q = client.post(f"/api/runs/{rid}/finish/quote", json={"script": "Keep it quiet.", "music": True, "effects": True}).json()
    assert len(q["effects"]) == 2 and any("latch" in e["sound"] for e in q["effects"])          # one whoosh, one click
    r = client.post(f"/api/runs/{rid}/finish", json={"script": "Keep it quiet.", "music": True, "effects": True, "shapes": []})
    assert r.status_code == 200, r.text
    fin = wait_until(lambda: (lambda x: x["finished"] if x.get("finished", {}).get("status") in ("done", "failed") else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    assert fin["status"] == "done", fin.get("error")
    st = recipes.get_run(rid)["fields"]["_finish"]
    assert len([k for k in st["jobs"] if k.startswith("sfx:")]) == 2
    mix = store.get_job(st["mix"])
    assert len([l for l in mix["params"]["layers"] if l["kind"] == "sfx"]) == 2


def test_copying_an_ads_structure_fills_a_storyboard(client, tmp_path):
    from test_units import _three_shot_ad
    a = assets.register(_three_shot_ad(tmp_path / "ad.mp4"))
    r = client.post("/api/structure", json={"video": a["id"], "product_name": "grey key box"})
    assert r.status_code == 200, r.text
    sb = r.json()["storyboard"]
    assert "grey key box" in sb["shots"] and sb["lengths"] == [1.5, 2.0, 2.0] and sb["look"]
    r = client.post("/api/structure", json={"video": a["id"], "start": 1.5, "end": 5.5})   # only the ad's own part
    assert r.status_code == 200 and r.json()["storyboard"]["lengths"] == [2.0, 2.0], r.text
    assert client.post("/api/structure", json={"video": a["id"], "start": 2.0, "end": 2.5}).status_code == 400


KO_RUNNER = """
const { chromium } = require('playwright');
(async () => { const [src, texts] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage();
  await p.setContent('<body></body>'); await p.addScriptTag({ content: src });
  console.log(JSON.stringify(await p.evaluate(ts => { window.studioLang.set('ko'); return ts.map(t => window.studioLang.t(t)); }, texts)));
  await b.close(); })();
"""


def _korean(texts):
    """The page's own Korean switch (static/i18n.js) run in a browser over these English strings."""
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    src = (pathlib.Path(__file__).resolve().parents[1] / "static" / "i18n.js").read_text()
    out = subprocess.run(["node", "-e", KO_RUNNER], input=json.dumps([src, texts]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_library_cards_say_kind_and_status_in_korean():
    """A library card read "Image · Generating" in the Korean page: the pair had no pattern and 3 words no Korean."""
    import pathlib, re
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    kinds = re.findall(r":\s*'([^']+)'", re.search(r"const KIND = \{(.*?)\};", js).group(1)) + ["3 s test"]
    states = re.findall(r":\s*'([^']+)'", re.search(r"const label = s => \(\{(.*?)\}", js).group(1))
    pairs = [f"{k} · {s}" for k in kinds for s in states if s != "Done"]
    left = [(e, k) for e, k in zip(pairs, _korean(pairs)) if re.search(r"[A-Za-z]{3,}", k)]
    assert not left, left


def test_the_still_needed_list_translates_labels_that_hold_a_comma(client):
    """'Shots, one per line: …' stayed English in '아직 필요': the list was joined and split on ', '."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    sep = re.search(r"Still needed: \$\{miss\.map\(esc\)\.join\('(.+?)'\)", (root / "app.js").read_text()).group(1)
    cat = client.get("/api/templates").json()
    labels = sorted({f["label"] for t in cat for f in t.get("fields", []) if f.get("required")})
    short = lambda x: re.sub(r"\s*\(.*\)$", "", x)              # as the form shows a group: "A or B", short labels
    labels += [" or ".join(short({f["id"]: f["label"] for f in t["fields"]}[i]) for i in g) for t in cat for g in t["one_of"]]
    assert any(", " in x for x in labels)
    script = """
const { chromium } = require('playwright');
(async () => { const [src, text] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage();
  await p.addInitScript(() => { try { localStorage.setItem('studio-lang', 'ko'); } catch (e) {} });
  await p.setContent('<body></body>'); await p.addScriptTag({ content: src });
  console.log(await p.evaluate(t => { window.studioLang.set('ko'); return window.studioLang.t(t); }, text)); await b.close(); })();
"""
    out = subprocess.run(["node", "-e", script], input=json.dumps([(root / "i18n.js").read_text(), "Still needed: " + sep.join(labels)]),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    left = [x for x in labels if x in out.stdout]
    assert out.stdout.startswith("아직 필요") and not left, (left, out.stdout)


def test_storyboard_status_lines_read_in_korean():
    """The storyboard's step summary, its copy warning, a card's cost and the product-found notes stayed English."""
    import re
    texts = ["Review the keyframes: pick, remake or approve each one, then animate the approved shots.",
             "Review the keyframes: pick, remake or approve each one, then animate the approved shots. Shot 2, 3 came "
             "back as a copy of the first still: make another still for it.",
             "accepted", "Found it: the photo can fill the frame.", "Not found: the whole photo is shown, never cropped into.",
             "mock / mock-1 · est. $0.00", "mock / mock-1 · est. $0.00 · take 2", "Take 1/2", "Take 3",
             "Demo only: a stand-in made on this computer, no credits.", recipes.QUOTE_ALL_DONE, recipes.QUOTE_NONE_APPROVED,
             # the cost lines' text between their bold prices, as the screens write them
             "· 5 s on Runway Gen-4.5 · 50 credits", "· 4.0 s on Runway Aleph 2 (video edit)", "· 7.0 s on Runway Act-Two",
             "for a 3 s test on Offline demo (no key), then", "for the full 7.0 s.", "for 4 images on Offline demo (no key)",
             # a YouTube cut's summary
             "12.3 s cut (3 silence(s) of 0.7 s or longer; 2 filler word(s)): 1:08 → 0:55.",
             "Nothing to cut: no silences of 0.7 s or longer; no filler words.", "812 words.",
             "Best moment 2 (1:05–1:35)", "0:42: lively voice, a question or exclamation · “Why does this work?”",
             "The video is too short to pick 30 s moments from.",
             "Best moment 1 (0:06–0:19) · Shorts, TikTok, Reels 9:16", "Your clip · Instagram feed 4:5",
             "Best moment 2 (0:24–0:38) · Reels cover", "#coffee #원두 — edit before posting."]
    left = [(e, k) for e, k in zip(texts, _korean(texts)) if k == e or re.search(r"\b(?:the|shot|still|est|take|Take|Demo|credits|test|full|images?|silences?|filler|words|cut|Best|moment|lively|said|Your|clip|feed|cover|posting)\b", k)]
    assert not left, left


def test_an_ad_batch_needs_a_scene_or_the_plain_product_before_it_starts(client, photos):
    """An ad batch with neither started and then failed; now it is refused up front and the form says what's missing."""
    f = {"product_photo": photos["product"]["id"], "product_name": "teal mug", "hooks": "Coffee tastes better slow"}
    r = client.post("/api/templates/ad_batch/run", json={"fields": f})
    assert r.status_code == 400 and "Scenes to use" in r.json()["detail"] and " or " in r.json()["detail"]
    assert recipes.missing("ad_batch", {**f, "include_plain": True}) == []
    cat = {t["id"]: t for t in client.get("/api/templates").json()}
    assert cat["ad_batch"]["one_of"] == [["scenes", "include_plain"]]


def test_template_examples_name_no_client_product(client):
    """A white-label studio's examples must not be one client's copy (they were the key box's)."""
    import re
    words = re.compile(r"signal|car key|suede|latch|faraday|key box|relay", re.I)
    leaks = [(t["id"], f["id"], f["placeholder"]) for t in client.get("/api/templates").json() for f in t["fields"]
             if words.search(f.get("placeholder") or "")]
    assert not leaks, leaks


def test_every_cost_popup_asks_in_korean():
    """The credit confirmations (voice and music, another clip, another still, Claude checks) were English popups in
    the Korean page: only two of them went through the translator."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    msgs = ["Make the voice and music for about 8 credits, then mix, level and caption the film?",
            "Make the voice for about 2 credits, then mix, level and caption the film?",
            "Make another clip of shot 3 for about 12 credits?", "Make another still for this shot for about 7 credits?",
            "Make 4 new pictures for about 28 credits?", "Make 6 pictures for about 42 credits?",
            "Make a tall 9:16 ad version of this picture for about 7 credits?",
            "Check the whole set with Claude for about $0.12?", "Have Claude check the frames for about $0.08?",
            "Find the product in this still with Claude for about $0.02?", "Delete this product card?",
            "Translate the script into Spanish, German with Claude for about $0.02?", "What is wrong? (optional)",
            "Shot 1 → gen4_turbo (~25 cr)\n\nAnimate shot 1, 2 (1 clip(s) each) for about 50 credits?"]
    run = """
const { chromium } = require('playwright');
(async () => { const [src, msgs] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage(); const seen = [];
  p.on('dialog', d => { seen.push(d.message()); d.accept(); });
  await p.setContent('<body></body>'); await p.addScriptTag({ content: src });
  await p.evaluate(ms => { window.studioLang.set('ko'); for (const m of ms) confirm(m); }, msgs);
  console.log(JSON.stringify(seen)); await b.close(); })();
"""
    src = (pathlib.Path(__file__).resolve().parents[1] / "static" / "i18n.js").read_text()
    out = subprocess.run(["node", "-e", run], input=json.dumps([src, msgs]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout)
    assert len(seen) == len(msgs)
    left = [s for s in seen if re.search(r"\b(?:Make|about|credits|Claude for|Delete|Translate|Animate)\b", s)]
    assert not left, left


def test_a_listing_with_only_the_product_says_which_sections_it_didnt_make(client, photos):
    """With only a photo and a name, the benefits image said "Fix: Add at least one benefit." while the lifestyle,
    steps, size and inside-view images were skipped without a word."""
    r = client.post("/api/templates/amazon_listing/run",
                    json={"fields": {"product_photo": photos["product"]["id"], "product_name": "teal mug"}})
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    notes = [s.get("summary") or s.get("note") or "" for s in run["steps"]]
    assert not [n for n in notes if n.startswith("Fix:")], notes
    last = run["steps"][-1]
    assert "Not made" in last.get("title", last.get("name", "")) and "Benefits image" in str(last)
    assert {o["slot"] for o in run["outputs"] if o.get("slot")} == {"main"}


def test_the_screens_name_no_client_and_no_client_product():
    """The product card's example name was "Thorne & Vale key box, grey" and seven other examples were the key box's
    latch, suede and signal fabric: one client's product in a white-label studio's screens."""
    import pathlib, re
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    words = re.compile(r"thorne|vale\b|signal|car key|suede|latch|faraday|key box|relay", re.I)
    text = (root / "index.html").read_text() + (root / "app.js").read_text()
    examples = re.findall(r'(?:placeholder|title|aria-label)="([^"]*)"', text) + re.findall(r"e\.g\. [^<'\"`]{0,80}", text)
    leaks = [x for x in examples if words.search(x)]
    assert not leaks, leaks


def _talk_video(path, seconds=40):
    """A synthetic recording: a moving picture, a tone for speech for 6 s of every 10 s, silence for the rest."""
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=25:duration={seconds}",
                    "-f", "lavfi", "-i", f"aevalsrc='if(lt(mod(t,10),6),0.4*sin(2*PI*220*t),0)':d={seconds}:s=44100",
                    "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True, timeout=120)
    return path


def test_a_youtube_edit_cuts_silences_and_packages_the_video_locally(client, tmp_path, monkeypatch):
    """YouTube editing in the studio, free: silences cut, sound levelled, captions, chapters, thumbnails, a Short."""
    from app import youtube
    # speech where the synthetic recording has sound (0-6 s of every 10 s); one filler word, "um", to be cut
    w = lambda t0, text: [(t0 + i * 0.6, t0 + i * 0.6 + 0.5, " " + x) for i, x in enumerate(text.split())]
    said = [{"start": 0.5, "end": 5.5, "text": "Welcome back, today we make coffee slowly.", "words": w(0.5, "Welcome back, today we make coffee slowly.")},
            {"start": 10.5, "end": 15.5, "text": "First um grind the beans.", "words": w(10.5, "First um grind the beans.")},
            {"start": 20.5, "end": 25.5, "text": "Then pour the coffee in slow circles.", "words": w(20.5, "Then pour the coffee in slow circles.")},
            {"start": 30.5, "end": 35.5, "text": "Wait four minutes and press down.", "words": w(30.5, "Wait four minutes and press down.")}]
    monkeypatch.setattr(youtube, "can_transcribe", lambda: True)
    monkeypatch.setattr(youtube, "transcribe", lambda video, lang=None, model=None, hotwords=None: said)
    a = assets.register(_talk_video(tmp_path / "talk.mp4", 60))
    f = {"video": a["id"], "cut_silence": True, "gap": "Natural (0.7 s)", "level": True, "captions": True,
         "chapters": True, "thumbnails": True, "thumb_title": "Slow coffee", "short_start": "0:02", "short_length": "15",
         "short_fit": "Crop to the middle (a person talking)", "suggest_shorts": True,
         "caption_style": "Word by word: the word being said lights up"}
    assert client.post("/api/templates/youtube_edit/quote", json={"fields": f}).json()["usd"] == 0
    run = wait_run(client, client.post("/api/templates/youtube_edit/run", json={"fields": f}).json()["id"], 300)
    assert run["status"] == "done", run.get("error")
    labels = [o["label"] for o in run["outputs"]]
    out = {o["label"].split(" (")[0]: o["url"] for o in run["outputs"]}
    out.update({o["label"]: o["url"] for o in run["outputs"]})
    assert {"Edited video", "Captions", "Chapters", "Thumbnail 1", "Thumbnail 2", "Thumbnail 3", "Post text"} <= set(out), labels
    assert "Your clip · Shorts, TikTok, Reels 9:16" in out and "Your clip · Instagram feed 4:5" in out, labels
    assert "Your clip · Reels cover" in out, labels
    assert any(k.startswith("Best moment 1") and k.endswith("9:16") for k in labels), labels   # picked from the liveliest moments
    from app.config import DATA
    path = lambda u: DATA / u.removeprefix("/files/")
    assert youtube.seconds(path(out["Edited video"])) < 45                  # 24 s of the 60 were silence
    srt = path(out["Captions"]).read_text()
    assert "First grind the beans" in srt and " um" not in srt            # the filler is cut and not captioned
    cut = next(x for x in run["steps"] if x["title"].startswith("Cut the silences"))
    assert "1 filler word" in str(cut)
    ch = path(out["Chapters"]).read_text().splitlines()
    assert ch[0].startswith("0:00 ") and len(ch) >= 3
    from app import media
    size = lambda k: (media.probe(path(out[k]))["width"], media.probe(path(out[k]))["height"])
    assert size("Your clip · Shorts, TikTok, Reels 9:16") == (1080, 1920) and size("Your clip · Instagram feed 4:5") == (1080, 1350)
    assert "#coffee" in path(out["Post text"]).read_text() and "Caption:" in path(out["Post text"]).read_text()
    ass = [p.read_text() for p in path(out["Edited video"]).parent.glob("*.ass")]
    assert ass and all("\\1c" in t for t in ass)                       # word-by-word captions in every vertical clip
    from PIL import Image
    assert Image.open(path(out["Thumbnail 1"])).size == (1280, 720)


def test_youtube_chapters_follow_youtubes_rules():
    """First at 0:00, at least three, each at least ten seconds; none for a video too short to have three."""
    from app import youtube
    ch = youtube.chapters(600, [33.0, 34.0, 290.0, 291.0, 595.0], None)
    times = [t for t, _ in ch]
    assert times[0] == 0 and len(ch) >= 3 and all(b - a >= 10 for a, b in zip(times, times[1:])) and 600 - times[-1] >= 10
    assert youtube.chapters(25, [10.0], None) == []
    said = [{"start": a, "end": b, "text": t} for a, b, t in ((0.2, 5.6, "a"), (6.4, 11.8, "b"), (12.6, 17.9, "c"), (18.7, 23.9, "d"))]
    assert len(youtube.chapters(36.7, [], said)) == 3          # the strongest pause first blocked the rest: none
    assert youtube.chapter_text([(0, "Intro"), (75, "Part 2"), (3725, "Part 3")]) == "0:00 Intro\n1:15 Part 2\n1:02:05 Part 3"
    assert youtube.keep(30.0, [(6.0, 10.0), (26.0, 30.0)]) == [(0.0, 6.12), (9.88, 26.12)]


def test_every_template_reads_in_korean():
    """Each template's title, description, labels, options and section notes have Korean: 13 had none, and a new
    template (YouTube edit) would otherwise slip through the same way."""
    texts = []
    for t in recipes.catalogue():
        texts += [t["title"], t["length"], t["what"]]
        for f in t["fields"]:
            texts += [f["label"]] + [o for o in f.get("options") or [] if isinstance(o, str) and not f.get("names")]
        for sec in t.get("sections") or []:
            texts += [sec.get("title") or "", sec.get("hint") or ""]
    texts = sorted({x for x in texts if x and any(c.isalpha() for c in x)})
    left = [e for e, k in zip(texts, _korean(texts)) if k == e]
    assert not left, left


def test_youtube_chapter_titles_start_a_sentence_and_a_quiet_level_is_described_truly(tmp_path):
    """A chapter was titled "this method Finally pour the water…" (a sentence's tail after a cut), and a voice
    recording left at -15.8 LUFS by its peaks was said to be one "platforms will turn up", which YouTube never does."""
    import re
    import subprocess
    from app import voice, youtube
    words = [(0, .5, " Welcome"), (.5, 1, " back."), (14, 15, " this"), (15, 16, " method."), (16, 17, " Finally"),
             (17, 18, " pour"), (18, 19, " the"), (19, 20, " water.")]
    segs = [{"start": 0, "end": 1, "text": "Welcome back.", "words": words[:2]},
            {"start": 14, "end": 20, "text": "this method. Finally pour the water.", "words": words[2:]}]
    assert youtube._title_at(13.5, 30, segs) == "Finally pour the water"
    quiet = voice.loudness_check({"after": -15.8, "peak": -0.8})["text"]     # said "platforms will turn it up"
    assert "turn it up" not in quiet and "never turn quiet ones up" in quiet
    assert "turn it down" in voice.loudness_check({"after": -11.0, "peak": -1.0})["text"]
    assert all(re.search("[가-힣]", k) for k in _korean([quiet, voice.loudness_check({"after": -11.0, "peak": -1.0})["text"]]))


def test_several_youtube_edits_wait_their_turn(client, tmp_path):
    """Several videos dropped in at once: each its own run with the same settings, made one after another (two at
    once would slow both on a laptop), the later one saying it is waiting."""
    a = assets.register(_talk_video(tmp_path / "a.mp4", 20))
    b = assets.register(_talk_video(tmp_path / "b.mp4", 20))
    f = {"cut_silence": True, "fillers": False, "level": False, "captions": False, "chapters": False, "thumbnails": True,
         "suggest_shorts": False}
    cat = {t["id"]: t for t in client.get("/api/templates").json()}
    assert cat["youtube_edit"]["batch"] == "video"
    r1 = client.post("/api/templates/youtube_edit/run", json={"fields": {**f, "video": a["id"]}}).json()["id"]
    r2 = client.post("/api/templates/youtube_edit/run", json={"fields": {**f, "video": b["id"]}}).json()["id"]
    one, two = wait_run(client, r1, 300), wait_run(client, r2, 300)
    assert one["status"] == two["status"] == "done", (one.get("error"), two.get("error"))
    assert two["steps"][0]["title"].startswith("Waiting")
    work = [s for s in two["steps"] if not s["title"].startswith("Waiting")]
    assert work[0]["started"] >= max(s["ended"] for s in one["steps"])        # began after the first had finished



def test_captions_are_corrected_and_the_clips_made_again_without_recognising_again(client, tmp_path, monkeypatch):
    """Recognition gets some words wrong; correcting a line remakes the SRT and the vertical clips from the corrected
    words (no second recognition, no second cut), and the brand kit learns the new word for next time."""
    from app import youtube
    calls = []
    w = lambda t0, text: [(t0 + i * 0.6, t0 + i * 0.6 + 0.5, " " + x) for i, x in enumerate(text.split())]
    said = [{"start": 0.5, "end": 5.5, "text": "Welcome to Aurom today.", "words": w(0.5, "Welcome to Aurom today.")},
            {"start": 10.5, "end": 15.5, "text": "First grind the beans.", "words": w(10.5, "First grind the beans.")}]
    monkeypatch.setattr(youtube, "can_transcribe", lambda: True)
    monkeypatch.setattr(youtube, "transcribe", lambda *a, **k: calls.append(1) or said)
    a = assets.register(_talk_video(tmp_path / "talk.mp4", 40))
    f = {"video": a["id"], "level": False, "chapters": False, "thumbnails": False, "suggest_shorts": False,
         "short_start": "0:00", "short_length": "15", "insta": False, "post_text": False}
    run = wait_run(client, client.post("/api/templates/youtube_edit/run", json={"fields": f}).json()["id"], 300)
    assert run["status"] == "done", run.get("error")
    assert client.get("/api/runs").json()[0]["fields"]["_yt"] == {"captions": 2}        # the transcript stays server-side
    lines = client.get(f"/api/runs/{run['id']}/captions").json()["lines"]
    first = next(l for l in lines if "Aurom" in l["text"])
    from app.config import DATA
    clip = DATA / "outputs" / "yt" / run["id"] / "short.mp4"
    before = clip.stat().st_mtime
    r = client.put(f"/api/runs/{run['id']}/captions", json={"lines": [{**first, "text": "Welcome to Aurum today."}]}).json()
    assert r["changed"] == 1 and r["learned"] == ["Aurum"]
    srt = (DATA / "outputs" / "yt" / run["id"] / "captions.srt").read_text()
    assert "Welcome to Aurum today." in srt and "Aurom" not in srt
    assert clip.stat().st_mtime > before and len(calls) == 1                          # remade, not recognised again
    assert "Aurum" in (recipes.ACT["brand"](run["fields"]["brand_kit"])[0].get("words") or [])


def test_ui_checkboxes_sit_by_their_labels_and_run_files_group_by_clip():
    """The delivery options' radios and checkboxes were stretched to 180 px, far from their labels; a YouTube edit's
    run showed 14 long buttons repeating each clip's name. Checked in a browser with the studio's own CSS and code."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    css = (root / "app.css").read_text()
    js = (root / "app.js").read_text()
    fn = js[js.index("const SHORT_KIND"):js.index("\n}\n", js.index("function outputsHtml")) + 2]
    outs = [{"label": "Edited video", "url": "/a.mp4"}, {"label": "Captions (SRT: upload in YouTube Studio > Subtitles)", "url": "/c.srt"},
            {"label": "Best moment 1 (0:06–0:19) · Shorts, TikTok, Reels 9:16", "url": "/s.mp4"},
            {"label": "Best moment 1 (0:06–0:19) · Instagram feed 4:5", "url": "/f.mp4"},
            {"label": "Best moment 1 (0:06–0:19) · Reels cover", "url": "/c.jpg"}]
    run = """
const { chromium } = require('playwright');
(async () => { const [css, fn, outs] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1200, height: 800 } });
  await p.setContent(`<style>${css}</style><div class="subpanel"><div class="inline gap"><label class="switch"><input type="radio" name="fit" checked><span>Follow the product</span></label><label class="switch"><input type="checkbox" checked><span>AI label</span></label></div></div><div id="o"></div>`);
  const gap = await p.evaluate(() => [...document.querySelectorAll('.switch')].map(l => l.querySelector('span').getBoundingClientRect().left - l.querySelector('input').getBoundingClientRect().right));
  const html = await p.evaluate(([fn, outs]) => { const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]); eval(fn + '; window.oh = outputsHtml;'); return window.oh(outs); }, [fn, outs]);
  console.log(JSON.stringify({ gap, html })); await b.close(); })();
"""
    out = subprocess.run(["node", "-e", run], input=json.dumps([css, fn, outs]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert all(0 <= g < 20 for g in r["gap"]), r["gap"]
    html = r["html"]
    assert html.count('class="og-name">Best moment 1 (0:06–0:19)<') == 1 and ">9:16<" in html and ">4:5<" in html   # one row per clip
    assert ">Captions<" in html and "Captions (SRT" in html                       # short name, the whole in the tooltip


def test_logo_corners_can_be_marked_outside_the_picture_and_dragged():
    """A close-up cut a lid off at both sides and the logo could only be marked on the strip that showed (2026-12-13).
    With "the surface runs off the picture" on, the marking area has room around the picture, a corner can be put
    there, and any corner can be dragged; without it corners stay inside the picture."""
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    css, js, html = (root / "app.css").read_text(), (root / "app.js").read_text(), (root / "index.html").read_text()
    code = js[js.index("const LG = {"):js.index("$('imgLogo').onclick")]
    dlg = html[html.index('<dialog id="lgDlg"'):]
    dlg = dlg[:dlg.index("</dialog>") + 9].replace('<dialog id="lgDlg"', '<dialog open id="lgDlg"')
    run = """
const { chromium } = require('playwright');
(async () => { const [css, code, dlg] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1200, height: 900 } });
  await p.setContent(`<style>${css}</style>${dlg}`);
  await p.evaluate(code => { const cv = document.createElement('canvas'); cv.width = 400; cv.height = 300; cv.getContext('2d').fillRect(0, 0, 400, 300);
    window.$ = id => document.getElementById(id); $('lgProd').innerHTML = '<option value="pc_1">Box</option>';
    window.tr = s => s; window.sent = []; window.post = async (u, body) => { sent.push([u, body]); return { quad: [[-0.6, 0.8], [2.6, 0.9], [1.4, 0.3], [-0.2, 0.1]], size: '19 x 12 x 7 cm', off: 0.02 }; };
    return new Promise(done => { $('lgImg').onload = () => { (0, eval)(code + '; window.LG = LG; window.lgDraw = lgDraw;'); lgDraw(); done(); }; $('lgImg').src = cv.toDataURL(); }); }, code);
  const img = () => p.evaluate(() => { const r = $('lgImg').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
  const pts = () => p.evaluate(() => JSON.parse(JSON.stringify(LG.pts)));
  const press = async (x, y) => { await p.mouse.move(x, y); await p.mouse.down(); await p.mouse.up(); };
  const out = {};
  let [l, t, w, h] = await img();
  await press(l + 2, t + h / 2); out.inside = await pts();                       // at the picture's own edge
  await p.evaluate(() => { LG.pts = []; $('lgWide').click(); });
  [l, t, w, h] = await img(); out.size = [w, h];
  const stage = await p.evaluate(() => { const r = $('lgStage').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
  out.room = [l - stage[0], stage[0] + stage[2] - (l + w)];
  await press(l - 0.5 * w, t + 0.8 * h); await press(l + 1.5 * w, t + 0.9 * h); await press(l + 1.2 * w, t + 0.3 * h); await press(l + 0.2 * w, t + 0.2 * h);
  out.wide = await pts(); out.ready = await p.evaluate(() => !$('lgGo').disabled);
  await p.mouse.move(l + 0.2 * w, t + 0.2 * h); await p.mouse.down(); await p.mouse.move(l - 0.3 * w, t + 0.1 * h, { steps: 4 }); await p.mouse.up();
  out.dragged = await pts(); out.frame = await p.evaluate(() => !!document.querySelector('.lg-frame'));
  out.fitRow = await p.evaluate(() => !$('lgFitRow').hidden);
  await p.click('#lgFit'); await press(l + 0.3 * w, t + 0.95 * h); await press(l + 0.7 * w, t + 0.95 * h); await p.waitForTimeout(100);
  out.sent = await p.evaluate(() => sent); out.fitted = await pts(); out.msg = await p.evaluate(() => $('lgFitMsg').textContent);
  out.held = await p.evaluate(() => { const s = $('lgStage').getBoundingClientRect(), d = $('lgDlg').getBoundingClientRect(); return s.right <= d.right + 1 && [...document.querySelectorAll('#lgMarks circle')].every(c => { const r = c.getBoundingClientRect(); return r.left >= s.left - 1 && r.right <= s.right + 1 && r.top >= s.top - 1 && r.bottom <= s.bottom + 1; }); });
  await p.evaluate(() => $('lgWide').click()); out.back = await pts();
  await p.evaluate(() => { LG.pts = [[-0.6, 0.8], [1.4, 0.9], [1.4, 0.3], [-0.2, 0.1]]; $('lgWide').click(); $('lgFit').textContent = 'Calcular las esquinas ocultas con el tamaño del producto'; });
  await p.setViewportSize({ width: 390, height: 844 }); await p.evaluate(() => lgDraw());
  out.narrow = await p.evaluate(() => { const d = $('lgDlg').getBoundingClientRect(); return [$('lgFit').scrollWidth <= $('lgFit').clientWidth + 1, $('lgStage').getBoundingClientRect().right <= d.right]; });
  console.log(JSON.stringify(out)); await b.close(); })();
"""
    res = subprocess.run(["node", "-e", run], input=json.dumps([css, code, dlg]), capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    r = json.loads(res.stdout)
    assert len(r["inside"]) == 1 and 0 <= r["inside"][0][0] <= 0.05
    assert min(r["room"]) >= r["size"][0] * 0.95, r                                # a picture's width of room on each side
    near = lambda got, want: all(abs(a - b) < 0.03 for a, b in zip(got, want))
    assert len(r["wide"]) == 4 and r["ready"] and r["frame"]
    assert near(r["wide"][0], (-0.5, 0.8)) and near(r["wide"][1], (1.5, 0.9)) and near(r["wide"][2], (1.2, 0.3)), r["wide"]
    assert len(r["dragged"]) == 4 and near(r["dragged"][3], (-0.3, 0.1)) and r["dragged"][:3] == r["wide"][:3], r["dragged"]
    # the hidden corners from the product's size: two marks on the front's lower edge go with the corners, the answer replaces them
    assert r["fitRow"] and len(r["sent"]) == 1 and r["sent"][0][0] == "/api/logo-fit", r["sent"]
    assert len(r["sent"][0][1]["quad"]) == 4 and near(r["sent"][0][1]["below"][0], (0.3, 0.95)) and near(r["sent"][0][1]["below"][1], (0.7, 0.95))
    assert near(r["fitted"][0], (-0.6, 0.8)) and len(r["fitted"]) == 4 and "19 x 12 x 7 cm" in r["msg"] and "nearest fit" in r["msg"], r
    assert r["held"], "a corner worked out far outside must still be on the screen, inside the dialog, to be moved"
    assert r["narrow"] == [True, True], "on a phone the longest button label (Spanish) and the marking area stay inside the dialog"
    assert all(0 <= v <= 1 for pt in r["back"] for v in pt), r["back"]             # room switched off: back inside the picture
    assert _korean(["The surface runs off the picture: give me room around it"])[0] != "The surface runs off the picture: give me room around it"
    import re
    for said in ("Fitted to the card's size (19 x 12 x 7 cm).", "Work out the hidden corners from the product's size"):
        assert re.search("[가-힣]", _korean([said])[0])


def test_on_a_phone_a_long_button_label_wraps_and_never_pushes_the_page_sideways():
    """The Spanish storyboard form scrolled sideways on a phone: one button's label was longer than the screen and
    buttons never wrapped. Any button, whatever its label, stays inside its row on a phone; on a desk it stays one line."""
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    css = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.css").read_text()
    run = """
const { chromium } = require('playwright');
(async () => { const css = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const out = {};
  for (const w of [390, 1200]) { const p = await b.newPage({ viewport: { width: w, height: 800 } });
    await p.setContent(`<style>${css}</style><main class="wrap"><section class="panel"><span class="inline gap"><label class="btn ghost" id="x">Copiar la estructura de un anuncio que te guste, plano por plano · gratis</label></span><button class="btn" id="s">Crear</button><div class="seg" id="g"><button>Locución con voz</button><button>Música de fondo</button><button>Efecto de sonido</button></div><div class="seg wide-seg" id="g2"><button>Locución</button><button>Música</button><button>Efecto de sonido</button></div></section></main>`);
    out[w] = await p.evaluate(() => { const x = document.getElementById('x'), r = x.getBoundingClientRect(), s = document.getElementById('s').getBoundingClientRect();
      return { page: document.documentElement.scrollWidth <= innerWidth + 1, inside: x.scrollWidth <= x.clientWidth + 1 && r.right <= innerWidth, high: r.height, seg: [...document.querySelectorAll('#g button,#g2 button')].every(q => { const g = q.parentElement.getBoundingClientRect(), c = q.getBoundingClientRect(); return c.right <= g.right + 1 && g.right <= innerWidth && q.scrollWidth <= q.clientWidth + 1; }) }; });
    await p.close(); }
  console.log(JSON.stringify(out)); await b.close(); })();
"""
    res = subprocess.run(["node", "-e", run], input=json.dumps(css), capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    r = json.loads(res.stdout)
    assert r["390"]["page"] and r["390"]["inside"], r                             # nothing sideways
    assert r["390"]["seg"], "a row of choices too long for a phone wraps; its last choice is not cut off"
    assert r["390"]["high"] > r["1200"]["high"] * 1.3, r                           # wrapped on the phone, one line on a desk


def test_on_a_phone_every_create_page_uses_the_full_width():
    """On a phone six create pages kept the desk's second column, empty, beside the form: every panel lost 22px on the
    right. The page is one column there, with the same margin on both sides, whichever task is open."""
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    css = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.css").read_text()
    run = """
const { chromium } = require('playwright');
(async () => { const css = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 390, height: 800 } });
  await p.setContent(`<style>${css}</style><main class="wrap"><section class="compose panel">a</section><section class="monitor panel">b</section><section class="runs panel">c</section></main>`);
  const out = {};
  for (const m of ['templates', 'image_gen', 'audio', 'text_to_video', 'performance']) out[m] = await p.evaluate(m => { document.body.dataset.mode = m;
    const r = document.querySelector('.compose').getBoundingClientRect(); return [Math.round(r.left), Math.round(innerWidth - r.right), getComputedStyle(document.querySelector('.wrap')).gridTemplateColumns.split(' ').length]; }, m);
  console.log(JSON.stringify(out)); await b.close(); })();
"""
    res = subprocess.run(["node", "-e", run], input=json.dumps(css), capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    for mode, (left, right, cols) in json.loads(res.stdout).items():
        assert cols == 1 and left == right, (mode, left, right, cols)


def test_the_brand_kit_keeps_how_bold_listing_text_is(client):
    """Phone-readable is the default; a brand can ask for the quiet look, and nothing else is accepted."""
    from app import main
    old = main.BRAND_FILE.read_text() if main.BRAND_FILE.exists() else None
    try:
        assert client.get("/api/brand").json().get("listing_text") in (None, "phone")
        assert client.put("/api/brand", json={"listing_text": "quiet"}).status_code == 200
        assert client.get("/api/brand").json()["listing_text"] == "quiet"
        assert client.put("/api/brand", json={"listing_text": "loud"}).status_code == 422
        assert client.put("/api/brand", json={"listing_text": "phone"}).status_code == 200
        assert client.get("/api/brand").json()["listing_text"] == "phone"
    finally:
        main.BRAND_FILE.write_text(old) if old is not None else main.BRAND_FILE.unlink(missing_ok=True)


def test_the_office_plan_route_draws_from_a_size_and_keeps_hand_changes(client):
    r = client.post("/api/office-plan", json={"area": 40, "unit": "py", "teams": [{"name": "", "headcount": 5, "people": ["Kim"]}],
                                              "rooms": [{"kind": "meeting", "seats": 6, "count": 1}, {"kind": "kitchen"}], "lang": "ko"})
    assert r.status_code == 200, r.text
    j = r.json()
    plan, svg = j["plan"], j["svg"]
    assert plan["summary"]["area_py"] == 40 and plan["summary"]["people"] == 5 and "<svg" in svg and "Kim" in svg and "탕비실" in svg
    desk = plan["pods"][0]["desks"][1]["id"]
    again = client.post("/api/office-plan", json={"area": 40, "unit": "py", "teams": [{"name": "Ops", "headcount": 5}],
                                                  "rooms": [{"kind": "meeting", "seats": 6, "count": 1}, {"kind": "kitchen"}], "names": {desk: "Lee"},
                                                  "labels": {"r0": "Big room"}, "moves": {"r0": [5, 5]}}).json()
    assert "Lee" in again["svg"] and "Big room" in again["svg"] and next(x for x in again["plan"]["rooms"] if x["id"] == "r0")["x"] == 5
    assert client.post("/api/office-plan", json={"teams": []}).status_code == 400                      # no size
    assert client.post("/api/office-plan", json={"area": 30, "entrance": "roof"}).status_code == 422
    assert client.post("/api/office-plan", json={"width": 2, "depth": 2}).status_code == 400


def test_anyone_can_draw_an_office_plan_with_big_buttons_and_by_touching_the_drawing():
    """The office plan is made for anyone: − / + and "add" buttons, the plan redrawn as things change, a tap on a desk
    to write a name and a drag to move a room, all remembered for the next redraw. Checked on a phone-sized page."""
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    from app import officeplan as o
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    css, js, html = (root / "app.css").read_text(), (root / "office.js").read_text(), (root / "index.html").read_text()
    panel = html[html.index('<div id="opForm"'):html.index('<div id="tlForm"')].replace('<div id="opForm" class="op" hidden>', '<div id="opForm" class="op">')
    w, d = o.size_from_area(30, "py")
    plan = o.layout(w, d, o.teams_from([{"name": "Team 1", "headcount": 6}]), o.rooms_from([{"kind": "meeting", "seats": 6}]))
    drawn = o.svg(plan)
    run = """
const { chromium, devices } = require('playwright');
(async () => { const [css, js, panel, plan, svg] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await (await b.newContext({ ...devices['iPhone 13'] })).newPage();
  await p.route('http://studio.test/', r => r.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset=utf-8><style>${css}</style><main class="wrap"><section class="compose panel">${panel}</section></main>` }));
  await p.goto('http://studio.test/');                    // a real address, so the page keeps what was typed (localStorage)
  await p.evaluate(([plan, svg]) => { window.sent = []; window.studio = { $: id => document.getElementById(id), esc: s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])),
    post: async (u, body) => { sent.push(JSON.parse(JSON.stringify(body))); return { plan, svg }; } }; }, [plan, svg]);
  await p.addScriptTag({ content: js });
  await p.evaluate(() => window.opOpen()); await p.waitForTimeout(500);
  const last = () => p.evaluate(() => window.sent.at(-1)); const count = () => p.evaluate(() => window.sent.length);
  const out = { first: await last() };
  await p.click('[data-op-area="1"]'); await p.click('[data-op-area="1"]');
  await p.click('#opAddTeam'); await p.click('#opAddRoom [data-kind=kitchen]'); await p.click('#opAddRoom [data-kind=kitchen]');
  await p.click('#opDoor [data-v=right]'); await p.waitForTimeout(500);
  out.changed = await last(); out.calls = await count();
  p.once('dialog', d => d.accept('Kim'));
  const desk = await p.$('#opPlan [data-desk]'); const db = await desk.boundingBox();
  await p.mouse.click(db.x + db.width / 2, db.y + db.height / 2); await p.waitForTimeout(150);
  out.named = (await last()).names;
  const room = await p.$('#opPlan .op-item[data-id="r0"] rect'); const rb = await room.boundingBox();
  await p.mouse.move(rb.x + 8, rb.y + 8); await p.mouse.down(); await p.mouse.move(rb.x + 70, rb.y + 50, { steps: 5 }); await p.mouse.up(); await p.waitForTimeout(150);
  out.moved = (await last()).moves;
  out.tap = await p.evaluate(() => [...document.querySelectorAll('.op-btn')].every(x => { const r = x.getBoundingClientRect(); return r.width >= 44 && r.height >= 44; }));
  out.page = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
  out.kept = await p.evaluate(() => JSON.parse(localStorage.getItem('aurum-office-plan')).area);
  console.log(JSON.stringify(out)); await b.close(); })();
"""
    res = subprocess.run(["node", "-e", run], input=json.dumps([css, js, panel, plan, drawn]), capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    r = json.loads(res.stdout)
    assert r["first"]["area"] == 30 and r["first"]["unit"] == "py" and r["first"]["teams"][0]["headcount"] == 6, r["first"]
    c = r["changed"]
    assert c["area"] == 32 and len(c["teams"]) == 2 and c["entrance"] == "right", c
    assert [x for x in c["rooms"] if x["kind"] == "kitchen"] == [{"kind": "kitchen", "seats": 6, "count": 2}], c["rooms"]
    assert c["teams"][1]["name"] == "Team 2", "an unnamed team is called by its number, never left blank"
    assert r["calls"] < 8, "changes made in quick succession are drawn once, not once per press"
    assert list(r["named"].values()) == ["Kim"], r["named"]
    assert "r0" in r["moved"] and r["moved"]["r0"][0] > plan["rooms"][0]["x"], r["moved"]
    assert r["tap"] and r["page"] and r["kept"] == 32, r


LANG_CYCLE = """
const { chromium } = require('playwright');
(async () => { const [srcs, html] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage();
  await p.setContent('<body>' + html + '</body>');
  for (const s of srcs) await p.addScriptTag({ content: s });
  const snap = () => p.evaluate(() => ({ text: document.querySelector('main').innerText, names: document.querySelector('.langsw').innerText, ph: document.querySelector('input').placeholder,
    chip: document.querySelector('.chip').dataset.en, opt: document.querySelector('option').value,
    buttons: [...document.querySelectorAll('[data-lang-set]')].map(x => x.dataset.langSet) }));
  const out = { en: await snap(), seq: [] };
  for (const l of ['ko', 'es', 'ko', 'en']) { await p.evaluate(l => window.studioLang.set(l), l); out.seq.push(await snap()); }
  out.missing = await p.evaluate(() => window.studioLang.missing('es'));
  console.log(JSON.stringify(out)); await b.close(); })();
"""


def _lang_cycle(html):
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    srcs = [(root / "i18n.js").read_text(), (root / "i18n-es.js").read_text()]
    out = subprocess.run(["node", "-e", LANG_CYCLE], input=json.dumps([srcs, html]), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_switching_between_three_languages_never_leaves_the_last_one_on_screen():
    """With a third language, text was judged 'new from the app' by comparing it with the NEW language's translation:
    Korean left on screen when switching to Spanish was taken for English and stayed Korean."""
    html = ('<div class="langsw"></div><main><h2>Templates</h2><p>Brand kit</p><span>12 credits</span>'
            '<input placeholder="Choose a file"><button class="chip">Packshot</button><select><option>Lifestyle</option></select></main>')
    r = _lang_cycle(html)
    en, seq = r["en"], r["seq"]
    ko, es, ko2, en2 = seq
    assert "템플릿" in ko["text"] and "브랜드 키트" in ko["text"]
    assert "Plantillas" in es["text"] and not any("가" <= c <= "힣" for c in es["text"]), es["text"]
    assert "créditos" in es["text"] and es["ph"] != "Choose a file"
    assert ko2["text"] == ko["text"] and en2["text"] == en["text"] and en2["ph"] == "Choose a file"
    for s in seq:                                    # what the app reads stays English in every language
        assert s["chip"] == "Packshot" and s["opt"] == "Lifestyle"
    assert en["buttons"] == ["en", "ko", "es"]       # adding a language file adds its button
    assert all(x["names"] == en["names"] for x in seq) and "Español" in en["names"]   # each name in its own language


def test_spanish_has_every_line_korean_has():
    """A language is only offered when it is complete: anything missing would show up as English in the middle."""
    assert _lang_cycle("<div class=langsw></div><main><input><b class=chip>x</b><select><option>y</option></select></main>")["missing"] == []


def test_an_ad_arranged_by_hand_is_kept_on_one_or_all_sizes_and_can_go_back(client, photos):
    from app import social
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    before = {o["slot"]: o["asset"] for o in run["outputs"] if o.get("slot")}
    adj = {"words": {"x": 0.5, "y": 0.55}, "scale": 1.2}
    p = client.post(f"/api/runs/{rid}/social/preview", json={"fmt": "story_9x16", "adj": adj})
    assert p.status_code == 200 and p.json()["image"].startswith("data:image/jpeg") and abs(p.json()["info"]["block"][1] - 0.55 * 1920) <= 2
    assert client.get(f"/api/runs/{rid}").json()["outputs"] == run["outputs"]          # a preview saves nothing
    r = client.post(f"/api/runs/{rid}/social/layout", json={"fmt": "story_9x16", "adj": adj}).json()
    assert list(r["fields"]["_layout"]["a"]) == ["story_9x16"]
    after = {o["slot"]: o["asset"] for o in r["outputs"] if o.get("slot")}
    assert after["story_9x16"] != before["story_9x16"]
    r = client.post(f"/api/runs/{rid}/social/layout", json={"fmt": "story_9x16", "adj": adj, "all_sizes": True}).json()
    assert set(r["fields"]["_layout"]["a"]) == set(social.SET_FORMATS)
    r = client.post(f"/api/runs/{rid}/social", json={"version": "a", "changes": {"ad_headline": "Slow mornings"}}).json()
    assert set(r["fields"]["_layout"]["a"]) == set(social.SET_FORMATS)                     # new words keep the hand layout
    r = client.post(f"/api/runs/{rid}/social/layout", json={"fmt": "feed_1x1", "adj": None}).json()
    assert "feed_1x1" not in r["fields"]["_layout"]["a"]
    assert client.post(f"/api/runs/{rid}/social/layout", json={"fmt": "billboard", "adj": adj}).status_code == 400


def _board(client, nodes, edges):
    c = client.post("/api/canvases", json={"name": "Test board"}).json()
    r = client.put(f"/api/canvases/{c['id']}", json={"rev": c["rev"], "doc": {"nodes": nodes, "edges": edges}})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_canvas_joins_words_and_pictures_into_a_generation_and_asks_the_cost_first(client, photos):
    nodes = [{"id": "t1", "type": "text", "x": 0, "y": 0, "data": {"text": "a teal mug on linen"}},
             {"id": "p1", "type": "image", "x": 0, "y": 200, "data": {"asset": photos["product"]["id"]}},
             {"id": "g1", "type": "gen_image", "x": 400, "y": 0, "data": {"prompt": "soft morning light", "count": 2, "aspect": "4:5"}},
             {"id": "v1", "type": "gen_video", "x": 800, "y": 0, "data": {"prompt": "slow push in", "duration": 5}}]
    edges = [{"from": "t1", "to": "g1"}, {"from": "p1", "to": "g1"}, {"from": "g1", "to": "v1"},
             {"from": "p1", "to": "t1"}, {"from": "g1", "to": "g1"}, {"from": "zz", "to": "g1"}]   # not allowed / unknown
    c = _board(client, nodes, edges)
    assert [(e["from"], e["to"]) for e in c["edges"]] == [("t1", "g1"), ("p1", "g1"), ("g1", "v1")]
    before = len(store.list_jobs())
    q = client.post(f"/api/canvases/{c['id']}/nodes/g1/run", json={"quote": True})
    assert q.status_code == 200 and "credits" in q.json() and len(store.list_jobs()) == before   # a quote starts nothing
    r = client.post(f"/api/canvases/{c['id']}/nodes/v1/run", json={})
    assert r.status_code == 400 and "Nothing made yet in" in r.json()["detail"]                # nothing made upstream yet
    r = client.post(f"/api/canvases/{c['id']}/nodes/g1/run", json={})
    assert r.status_code == 200, r.text
    g = next(n for n in r.json()["nodes"] if n["id"] == "g1")
    assert len(g["data"]["jobs"]) == 2
    j = store.get_job(g["data"]["jobs"][0])
    assert j["params"]["prompt"].startswith("a teal mug on linen soft morning light") and j["params"]["aspect"] == "4:5"
    assert [x["asset"] for x in j["inputs"]["refs"]] == [photos["product"]["id"]]
    done = wait_until(lambda: (lambda n: n if all(x["status"] == "succeeded" for x in n["results"]) else None)(
        next(n for n in client.get(f"/api/canvases/{c['id']}").json()["nodes"] if n["id"] == "g1")), 120)
    pick = done["results"][-1]["asset"]
    cur = client.get(f"/api/canvases/{c['id']}").json()
    for n in cur["nodes"]:
        if n["id"] == "g1":
            n["data"]["pick"] = pick
    r = client.put(f"/api/canvases/{c['id']}", json={"rev": cur["rev"], "doc": cur})
    assert r.status_code == 200
    r = client.post(f"/api/canvases/{c['id']}/nodes/v1/run", json={})
    assert r.status_code == 200, r.text
    vj = store.get_job(next(n for n in r.json()["nodes"] if n["id"] == "v1")["data"]["jobs"][0])
    assert vj["inputs"]["asset"] == pick                     # the picked result is the video's first frame


def test_a_canvas_save_from_an_old_copy_is_refused_and_cannot_claim_jobs(client):
    c = _board(client, [{"id": "g1", "type": "gen_image", "x": 0, "y": 0, "data": {"prompt": "x", "jobs": ["job_someone_elses"]}}], [])
    assert "jobs" not in c["nodes"][0]["data"]               # a card's jobs come from runs, never from the page
    stale = c["rev"] - 1
    r = client.put(f"/api/canvases/{c['id']}", json={"rev": stale, "doc": c})
    assert r.status_code == 409
    assert client.get("/api/canvases/cv_nothere1").status_code == 404
    assert client.get("/api/canvases/..%2Fsecrets").status_code == 404


def test_canvas_cards_edit_upscale_voice_music_and_mix_through_the_studio(client, photos):
    """Every studio step as a card: a picture edited and upscaled, a clip from it, a voiceover and music, and the
    clip with its sound mixed here (free, never asked). Lines only go where the card can use them."""
    P = photos["product"]["id"]
    nodes = [{"id": "p1", "type": "image", "x": 0, "y": 0, "data": {"asset": P}},
             {"id": "r1", "type": "image", "x": 0, "y": 300, "data": {"asset": photos["scene"]["id"]}},
             {"id": "e1", "type": "edit_image", "x": 300, "y": 0, "data": {"prompt": "make the background warm linen"}},
             {"id": "u1", "type": "upscale", "x": 600, "y": 0, "data": {"scale": 2}},
             {"id": "v1", "type": "gen_video", "x": 900, "y": 0, "data": {"prompt": "slow push in", "duration": 5}},
             {"id": "t1", "type": "text", "x": 0, "y": 600, "data": {"text": "Slow mornings, made warm."}},
             {"id": "s1", "type": "voice", "x": 300, "y": 600, "data": {}},
             {"id": "m1", "type": "music", "x": 300, "y": 900, "data": {"prompt": "warm acoustic guitar", "duration": 15}},
             {"id": "x1", "type": "sound_mix", "x": 1200, "y": 300, "data": {}}]
    edges = [{"from": "p1", "to": "e1"}, {"from": "r1", "to": "e1"}, {"from": "e1", "to": "u1"}, {"from": "u1", "to": "v1"},
             {"from": "t1", "to": "s1"}, {"from": "v1", "to": "x1"}, {"from": "s1", "to": "x1"}, {"from": "m1", "to": "x1"},
             {"from": "s1", "to": "u1"}, {"from": "p1", "to": "x1"}, {"from": "t1", "to": "x1"}]          # wrong kinds: dropped
    c = _board(client, nodes, edges)
    assert len(c["edges"]) == 8
    cid = c["id"]
    run = lambda nid: client.post(f"/api/canvases/{cid}/nodes/{nid}/run", json={})
    card = lambda nid: next(n for n in client.get(f"/api/canvases/{cid}").json()["nodes"] if n["id"] == nid)
    finished = lambda nid: wait_until(lambda: (lambda n: n if n["results"] and all(r["status"] == "succeeded" for r in n["results"]) else None)(card(nid)), 120)
    assert run("u1").status_code == 400                                              # nothing to upscale yet
    assert "Edit image" in run("u1").json()["detail"]
    assert run("e1").status_code == 200
    ej = store.get_job(card("e1")["data"]["jobs"][0])
    assert ej["task_type"] == "photo_edit" and ej["inputs"]["asset"] == P and [r["asset"] for r in ej["inputs"]["refs"]] == [photos["scene"]["id"]]
    edited = finished("e1")["results"][0]["asset"]
    assert run("u1").status_code == 200
    uj = store.get_job(card("u1")["data"]["jobs"][0])
    assert uj["task_type"] == "image_upscale" and uj["inputs"]["image"] == assets.get(edited)["path"]
    finished("u1")
    assert run("v1").status_code == 200 and run("s1").status_code == 200 and run("m1").status_code == 200
    sj = store.get_job(card("s1")["data"]["jobs"][0])
    assert sj["task_type"] == "tts" and sj["params"]["script"] == "Slow mornings, made warm."
    for nid in ("v1", "s1", "m1"):
        finished(nid)
    assert client.post(f"/api/canvases/{cid}/nodes/x1/run", json={"quote": True}).json()["credits"] == 0
    assert run("x1").status_code == 200, run
    mix = finished("x1")["results"][0]
    assert mix["kind"] == "video" and store.get_job(mix["job"])["task_type"] == "mix"
    kinds = {r["kind"] for r in card("s1")["results"] + card("m1")["results"]}
    assert kinds == {"audio"}


CARD_ERR = """
const { chromium } = require('playwright');
(async () => { const [html, src] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage();
  p.on('dialog', d => d.accept());
  await p.setContent(html);
  await p.evaluate(() => {
    const doc = { id: 'cv_t1', rev: 1, name: 'T', view: { x: 0, y: 0, z: 1 }, edges: [],
      nodes: [{ id: 'a', type: 'gen_video', x: 0, y: 0, data: { prompt: 'slow push' } }, { id: 'b', type: 'voice', x: 400, y: 0, data: { prompt: 'hello there' } }] };
    const api = async (path, o) => { if (path === '/api/canvases') return [{ id: 'cv_t1', name: 'T' }]; if (o && o.method === 'PUT') return { ...doc, rev: 2 }; return doc; };
    const post = async (path, body) => {
      if (path.includes('/nodes/a/')) throw new Error('Still generating: Upscale. Run this card when it has finished.');
      if (body.quote) return { credits: 0 };
      return { ...doc, rev: 3, nodes: doc.nodes.map(n => ({ ...n, results: n.id === 'b' ? [{ job: 'j', status: 'running' }] : [] })) };
    };
    window.studio = { $: id => document.getElementById(id), esc: s => String(s ?? ''), api, post, uploadFile: async () => ({}), S: { cfg: {} } };
    document.body.dataset.mode = 'canvas';
  });
  await p.addScriptTag({ content: src });
  await p.evaluate(() => window.cvOpen()); await p.waitForTimeout(300);
  await p.click('.cv-node[data-id=a] .cv-run'); await p.click('.cv-node[data-id=b] .cv-run'); await p.waitForTimeout(500);
  console.log(JSON.stringify(await p.evaluate(() => [...document.querySelectorAll('.cv-node')].map(n => [n.dataset.id, n.querySelector('.cv-cerr')?.textContent || '']))));
  await b.close(); })();
"""


def test_a_canvas_cards_failure_stays_on_that_card_when_another_card_runs():
    """Running the video card while its picture was still upscaling failed, but the message was wiped by the
    voiceover card's run a moment later: nothing said why the video never came (2026-12-10)."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    page = (root / "index.html").read_text()
    cv = re.search(r'<div id="cvForm".*?\n    </div>\n', page, re.S).group(0).replace(" hidden>", ">", 1)
    out = subprocess.run(["node", "-e", CARD_ERR], input=json.dumps(["<body>" + cv + "</body>", (root / "canvas.js").read_text()]),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    got = dict(json.loads(out.stdout.strip().splitlines()[-1]))
    assert "Still generating" in got["a"] and got["b"] == "", got


def test_a_canvas_ad_set_card_lays_out_three_checked_ads_from_the_picked_picture(client, photos):
    """Canvas to ads: the real photo stays the product reference, the generated picture becomes the scene, and the
    run is the same social ad set the layout editor opens."""
    nodes = [{"id": "p1", "type": "image", "x": 0, "y": 0, "data": {"asset": photos["product"]["id"]}},
             {"id": "g1", "type": "gen_image", "x": 300, "y": 0, "data": {"prompt": "the mug on a sunlit counter", "count": 1}},
             {"id": "t1", "type": "text", "x": 0, "y": 300, "data": {"text": "Slow mornings"}},
             {"id": "a1", "type": "ad_set", "x": 600, "y": 0, "data": {"product_name": "teal mug"}}]
    c = _board(client, nodes, [{"from": "p1", "to": "g1"}, {"from": "p1", "to": "a1"}, {"from": "g1", "to": "a1"}, {"from": "t1", "to": "a1"}])
    cid = c["id"]
    card = lambda nid: next(n for n in client.get(f"/api/canvases/{cid}").json()["nodes"] if n["id"] == nid)
    assert client.post(f"/api/canvases/{cid}/nodes/g1/run", json={}).status_code == 200
    scene = wait_until(lambda: (lambda n: n["results"][0]["asset"] if n["results"][0]["status"] == "succeeded" else None)(card("g1")), 120)
    r = client.post(f"/api/canvases/{cid}/nodes/a1/run", json={})
    assert r.status_code == 200, r.text
    rid = card("a1")["data"]["jobs"][0]
    run = wait_run(client, rid, 180)
    assert run["recipe"] == "social_ads" and run["status"] == "done", run.get("error")
    f = run["fields"]
    assert f["product_photo"] == photos["product"]["id"] and f["scene_photo"] == scene and f["ad_headline"] == "Slow mornings"
    res = card("a1")["results"][0]
    assert res["kind"] == "ads" and [a["slot"] for a in res["ads"]] == ["feed_1x1", "feed_4x5", "story_9x16"]


def test_a_person_in_a_photo_says_the_script_on_the_canvas_and_in_the_presenter_template(client, photos):
    """Talking person: from the API, from a canvas card (words or a joined voiceover), and the presenter template's
    master, captions, three shapes and a language version, all with the same person."""
    import subprocess
    P = photos["scene"]["id"]
    q = client.post("/api/talking", json={"photo": P, "text": "Slow mornings, made warm.", "quote": True}).json()
    assert "credits" in q and q["seconds"] > 0
    assert client.post("/api/talking", json={"photo": P, "text": "", "voice": "clara"}).status_code == 400
    assert client.post("/api/talking", json={"photo": P, "text": "Hi there", "voice": "nobody"}).status_code == 400
    nodes = [{"id": "p1", "type": "image", "x": 0, "y": 0, "data": {"asset": P}},
             {"id": "t1", "type": "text", "x": 0, "y": 300, "data": {"text": "Hello, I'm here to show you our mug."}},
             {"id": "k1", "type": "talking", "x": 300, "y": 0, "data": {"voice": "clara"}},
             {"id": "s1", "type": "voice", "x": 0, "y": 600, "data": {"prompt": "A recorded line."}},
             {"id": "k2", "type": "talking", "x": 300, "y": 400, "data": {}},
             {"id": "x1", "type": "sound_mix", "x": 600, "y": 0, "data": {}},
             {"id": "m1", "type": "music", "x": 300, "y": 800, "data": {"prompt": "soft piano", "duration": 15}}]
    edges = [{"from": "p1", "to": "k1"}, {"from": "t1", "to": "k1"}, {"from": "p1", "to": "k2"}, {"from": "s1", "to": "k2"},
             {"from": "k1", "to": "x1"}, {"from": "m1", "to": "x1"}]
    c = _board(client, nodes, edges)
    cid = c["id"]
    card = lambda nid: next(n for n in client.get(f"/api/canvases/{cid}").json()["nodes"] if n["id"] == nid)
    finished = lambda nid: wait_until(lambda: (lambda n: n if n["results"] and all(r["status"] == "succeeded" for r in n["results"]) else None)(card(nid)), 120)
    assert client.post(f"/api/canvases/{cid}/nodes/k1/run", json={}).status_code == 200
    kj = store.get_job(card("k1")["data"]["jobs"][0])
    assert kj["task_type"] == "talking_video" and kj["params"]["text"] == "Hello, I'm here to show you our mug." and kj["params"]["voice"] == "clara"
    assert client.post(f"/api/canvases/{cid}/nodes/s1/run", json={}).status_code == 200
    finished("s1")
    assert client.post(f"/api/canvases/{cid}/nodes/k2/run", json={}).status_code == 200
    k2 = store.get_job(card("k2")["data"]["jobs"][0])
    assert k2["inputs"]["audio"] and not k2["params"]["text"]                         # the joined voiceover is what they say
    finished("k1")
    clip = card("k1")["results"][0]
    assert clip["kind"] == "video"
    has_audio = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                                str(OUTPUTS_DIR() / store.get_job(clip["job"])["output_path"])], capture_output=True, text=True).stdout.strip()
    assert has_audio                                                                   # the clip speaks
    assert client.post(f"/api/canvases/{cid}/nodes/m1/run", json={}).status_code == 200
    finished("m1")
    assert client.post(f"/api/canvases/{cid}/nodes/x1/run", json={}).status_code == 200   # music under the speaking clip
    assert finished("x1")["results"][0]["kind"] == "video"

    f = {"person_photo": P, "script": "Hi. This mug keeps coffee warm. Try it.", "avatar_voice": "clara", "mood": "Luxury",
         "captions": True, "languages": {"es": "Hola. Esta taza mantiene el café caliente."}}
    qt = client.post("/api/templates/presenter/quote", json={"fields": f}).json()
    assert [l["label"] for l in qt["lines"]] == ["Person speaking", "ES version", "Music"] and qt["unknown"] == []
    r = client.post("/api/templates/presenter/run", json={"fields": f})
    assert r.status_code == 200, r.text
    run = wait_run(client, r.json()["id"], 240)
    assert run["status"] == "done", run.get("error")
    labels = [o["label"] for o in run["outputs"]]
    assert "Master (with sound)" in labels and "Captions (SRT)" in labels and "Spanish version" in labels and "Spanish captions (SRT)" in labels
    assert {"Presenter video 9:16", "Presenter video 1:1", "Presenter video 16:9"} <= set(labels)
    srt = next(o for o in run["outputs"] if o["label"] == "Captions (SRT)")
    body = client.get(srt["url"]).text
    assert "-->" in body and "keeps coffee warm" in body.replace("\n", " ")
    talks = [j for j in store.list_jobs(400) if j["task_type"] == "talking_video" and j["inputs"].get("asset") == P]
    assert len({j["inputs"]["asset"] for j in talks}) == 1                              # the same person in every version


def OUTPUTS_DIR():
    from app.config import OUTPUTS
    return OUTPUTS


def test_a_talking_clip_is_delivered_cut_around_the_face(client, photos, monkeypatch):
    from app import faces
    j = client.post("/api/talking", json={"photo": photos["scene"]["id"], "text": "Hello there, a short line."}).json()
    wait_until(lambda: store.get_job(j["id"])["status"] == "succeeded", 120)
    monkeypatch.setattr(faces, "in_video", lambda v, a, b, n=8: (0.4, 0.2, 0.2, 0.3))
    r = client.post(f"/api/jobs/{j['id']}/deliver", json={"formats": ["9:16", "1:1"]})
    assert r.status_code == 200, r.text
    how = [f.get("how") or "" for f in r.json()["files"] if f["format"] in ("9:16", "1:1")]
    assert len(how) == 2 and all(h.startswith("Cut around the speaker's face") for h in how), how


def test_a_batch_ad_arranged_by_hand_joins_the_set_when_it_passes_and_waits_when_it_does_not(client, photos):
    """The layout editor on a batch ad: one moved clear is in the set; one moved onto the product waits under Held
    back with the reason; the same layout goes to every size of that scene and headline."""
    def up(seed, name):
        img = Image.fromarray(np.kron(np.random.default_rng(seed).integers(0, 255, (8, 8, 3)), np.ones((96, 96, 1))).astype("uint8"))
        buf = io.BytesIO(); img.save(buf, "PNG")
        return client.post("/api/assets", files={"file": (name, buf.getvalue(), "image/png")}).json()["id"]
    f = {"product_photo": photos["product"]["id"], "product_name": "teal mug", "scenes": [up(11, "s.png")], "include_plain": True,
         "hooks": "Slow mornings", "formats": "Feed 1:1 + Story 9:16", "project_code": "TEST"}
    run = wait_run(client, client.post("/api/templates/ad_batch/run", json={"fields": f}).json()["id"])
    assert run["status"] == "done", run.get("error")
    ad = next(o for o in run["outputs"] if o.get("format") == "story_9x16" and o.get("scene") is None)
    slot = ad["slot"]
    p = client.post(f"/api/runs/{run['id']}/batch/{slot}/preview", json={"adj": {"words": {"x": 0.5, "y": 0.55}}})
    assert p.status_code == 200 and p.json()["image"].startswith("data:image/jpeg")
    r = client.post(f"/api/runs/{run['id']}/batch/{slot}/layout", json={"adj": {"words": {"x": 0.5, "y": 0.6}}, "all_sizes": True}).json()
    sizes = {o["format"] for o in r["outputs"] + r["fields"]["_held"] if o.get("scene") is None}
    assert set(r["fields"]["_layout_batch"]) == {o["slot"] for o in r["outputs"] + r["fields"]["_held"] if o.get("scene") is None} and len(sizes) == 2
    info = client.post(f"/api/runs/{run['id']}/batch/{slot}/preview", json={"adj": None}).json()["info"]
    prod = info.get("product_bottom") or 1000
    r = client.post(f"/api/runs/{run['id']}/batch/{slot}/layout", json={"adj": {"words": {"x": 0.5, "y": 0.3}}}).json()
    held = next((h for h in r["fields"]["_held"] if h["slot"] == slot), None)
    assert held and any("product" in x for x in held["reasons"]) and not any(o.get("slot") == slot for o in r["outputs"])
    r = client.post(f"/api/runs/{run['id']}/batch/{slot}/layout", json={"adj": None}).json()
    assert any(o.get("slot") == slot for o in r["outputs"]) and slot not in r["fields"]["_layout_batch"]   # back to automatic: in the set


def test_a_timeline_edit_is_made_with_its_trims_order_sound_and_captions(client, tmp_path):
    """Editing by hand: clips trimmed and reordered, music and a voice line, captions; the video comes out at the
    edit's length and shape, with sound and an SRT, for free."""
    import subprocess
    def make(name, colour, secs, tone=None):
        p = tmp_path / name
        args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:d={secs}:r=24"]
        if tone:
            args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:duration={secs}", "-c:a", "aac"]
        subprocess.run(args + ["-pix_fmt", "yuv420p", str(p)], check=True)
        with open(p, "rb") as fh:
            return client.post("/api/assets", files={"file": (name, fh, "video/mp4")}).json()
    red, blue = make("red.mp4", "red", 4, 300), make("blue.mp4", "blue", 3)            # the blue one has no sound
    music = tmp_path / "m.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=500:duration=10", str(music)], check=True)
    with open(music, "rb") as fh:
        m = client.post("/api/assets", files={"file": ("m.wav", fh, "audio/wav")}).json()
    t = client.post("/api/timelines", json={"name": "Test edit"}).json()
    doc = {"format": "9:16", "crossfade": 0, "keep_sound": True,
           "clips": [{"source": blue["id"], "in": 0.5, "out": 2.5, "label": "blue"}, {"source": red["id"], "in": 1, "out": 3, "label": "red"},
                     {"source": "zz_bad", "in": 0, "out": 2}, {"source": red["id"], "in": 2, "out": 2.1}],      # unknown and too short: dropped
           "music": {"asset": m["id"], "volume": 0.4, "label": "bed"}, "voices": [{"asset": m["id"], "start": 1, "volume": 1}],
           "captions": [{"start": 0.2, "end": 1.8, "text": "Slow mornings"}, {"start": 2, "end": 3.8, "text": "Warm to the last sip"}, {"start": 1, "end": 1.05, "text": "x"}]}
    r = client.put(f"/api/timelines/{t['id']}", json={"rev": t["rev"], "doc": doc})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert [c["label"] for c in saved["doc"]["clips"]] == ["blue", "red"] and len(saved["doc"]["captions"]) == 2
    assert client.put(f"/api/timelines/{t['id']}", json={"rev": t["rev"], "doc": doc}).status_code == 409   # an old copy
    j = client.post(f"/api/timelines/{t['id']}/render").json()
    assert j["status"] == "succeeded" and j["est_credits"] == 0, j
    from app.config import OUTPUTS
    from app import media
    meta = media.probe(OUTPUTS / j["output_path"])
    assert abs(meta["seconds"] - 4.0) < 0.3 and (meta["width"], meta["height"]) == (1080, 1920) and meta.get("has_audio")
    srt = client.get(j["inputs"]["srt"]).text
    assert "Slow mornings" in srt and "00:00:02,000 --> " in srt
    frame = lambda s: subprocess.run(["ffmpeg", "-v", "error", "-ss", str(s), "-i", str(OUTPUTS / j["output_path"]), "-frames:v", "1",
                                      "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    first, second = frame(1.0), frame(3.0)
    assert first[2] > first[0] and second[0] > second[2]                                # blue first, then red: the order kept
    assert any(v["source"] == j["id"] for v in client.get("/api/timeline-media").json()["videos"])  # in the library too


def test_a_finished_video_is_sent_to_the_end_of_an_edit_whole(client, tmp_path):
    """Canvas and template results go to the timeline in one click: appended whole, the edit's rev bumped;
    a sound, an unknown id or a missing edit is refused instead of making a broken clip."""
    import subprocess
    p = tmp_path / "g.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=green:s=320x240:d=3:r=24",
                    "-pix_fmt", "yuv420p", str(p)], check=True)
    with open(p, "rb") as fh:
        v = client.post("/api/assets", files={"file": ("g.mp4", fh, "video/mp4")}).json()
    snd = tmp_path / "s.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=400:duration=2", str(snd)], check=True)
    with open(snd, "rb") as fh:
        s = client.post("/api/assets", files={"file": ("s.wav", fh, "audio/wav")}).json()
    t = client.post("/api/timelines", json={"name": "Send test"}).json()
    r = client.post(f"/api/timelines/{t['id']}/clips", json={"source": v["id"], "label": "green"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["rev"] == t["rev"] + 1 and len(d["doc"]["clips"]) == 1
    c = d["doc"]["clips"][0]
    assert c["in"] == 0 and abs(c["out"] - 3.0) < 0.2 and c["label"] == "green"
    d2 = client.post(f"/api/timelines/{t['id']}/clips", json={"source": v["id"]}).json()
    assert len(d2["doc"]["clips"]) == 2                                             # appended, not replaced
    assert client.post(f"/api/timelines/{t['id']}/clips", json={"source": s["id"]}).status_code == 400
    assert client.post(f"/api/timelines/{t['id']}/clips", json={"source": "job_nope"}).status_code == 400
    assert client.post(f"/api/timelines/{t['id']}/clips", json={"source": "zz"}).status_code == 400
    assert client.post("/api/timelines/tl_nope/clips", json={"source": v["id"]}).status_code == 404
    assert client.put(f"/api/timelines/{t['id']}", json={"rev": t["rev"], "doc": d["doc"]}).status_code == 409  # stale page copy


def test_timeline_and_canvas_scripts_parse_and_carry_phase_two_controls():
    """Trim grips, undo, preview sound and the canvas send button are wired (a syntax slip would blank the page)."""
    import shutil, subprocess
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    if shutil.which("node"):
        for f in ("timeline.js", "canvas.js"):
            assert subprocess.run(["node", "--check", str(st / f)]).returncode == 0, f
    tl, cv, html = (st / "timeline.js").read_text(), (st / "canvas.js").read_text(), (st / "index.html").read_text()
    assert 'data-edge="in"' in tl and "syncSound" in tl and "function undo" in tl and "/clips`" in tl
    assert "cv-tl" in cv and "tlAdd" in cv and 'id="tlUndo"' in html
    # a trim must not turn into a reorder drag (the browser cancels the trim), and where clips overlap by the
    # crossfade the earlier clip's end grip must sit above the next clip's start grip
    assert "if (TL.trim" in tl and 'draggable="${!TL.trim}"' in tl and "pointercancel" in tl
    import re
    css = (st / "app.css").read_text()
    zl = int(re.search(r"\.tl-grip\.l\{[^}]*z-index:(\d+)", css).group(1))
    zr = int(re.search(r"\.tl-grip\.r\{[^}]*z-index:(\d+)", css).group(1))
    assert zr > zl


def test_timeline_transition_caption_look_and_waveform(client, tmp_path):
    """Phase 3: the chosen transition is the one made (a wipe splits the frame, a mix blends it), captions sit where
    and how they were asked, and a sound's waveform is measured (loud then quiet reads loud then quiet)."""
    import subprocess
    from app import timeline, voice
    def make(name, colour, secs):
        p = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=320x320:d={secs}:r=24",
                        "-pix_fmt", "yuv420p", str(p)], check=True)
        with open(p, "rb") as fh:
            return client.post("/api/assets", files={"file": (name, fh, "video/mp4")}).json()
    red, blue = make("r.mp4", "red", 3), make("b.mp4", "blue", 3)
    base = {"format": "1:1", "crossfade": 1.2, "keep_sound": False, "captions": [],
            "clips": [{"source": red["id"], "in": 0, "out": 3}, {"source": blue["id"], "in": 0, "out": 3}]}
    def mid_row(transition):
        work = tmp_path / transition
        work.mkdir()
        out, total, _ = timeline.render({**base, "transition": transition}, work)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2.4", "-i", str(out), "-frames:v", "1", "-vf", "scale=8:1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        return [tuple(raw[i:i + 3]) for i in range(0, 24, 3)]
    wipe, mix = mid_row("wipeleft"), mid_row("fade")
    assert abs(wipe[0][0] - wipe[-1][0]) > 120          # one side still red, the other already blue
    assert abs(mix[0][0] - mix[-1][0]) < 30             # a mix is the same across the frame
    assert timeline.clean({**base, "transition": "bogus", "cap_style": "x", "cap_place": "y"})["transition"] == "fade"
    # where captions sit: ASS alignment 2 bottom, 5 middle, 8 top; a box is border style 3
    def style(**kw):
        voice.caption_filter([(0, 1, "Hi")], tmp_path / "c.ass", (1080, 1920), None, **kw)
        return (tmp_path / "c.ass").read_text().split("Style: Caption,")[1].split("\n")[0].split(",")
    assert style()[6] == "2" and style(place="middle")[6] == "5" and style(place="top")[6] == "8"
    assert style(style="box")[10] == "3" and style()[10] == "1"
    # the waveform
    snd = tmp_path / "s.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
                    "-af", "volume=enable='gte(t,1)':volume=0", str(snd)], check=True)
    with open(snd, "rb") as fh:
        s = client.post("/api/assets", files={"file": ("s.wav", fh, "audio/wav")}).json()
    w = client.get(f"/api/timeline-peaks/{s['id']}").json()
    half = len(w["peaks"]) // 2
    assert abs(w["seconds"] - 2) < 0.1 and min(w["peaks"][2:half - 2]) > 0.8 and max(w["peaks"][half + 2:]) < 0.05
    assert client.get(f"/api/timeline-peaks/{red['id']}").status_code in (200, 400)   # a silent video: no crash


def test_a_clip_cannot_be_trimmed_past_its_real_end(client):
    """The library listed a clip at the length asked of the model (5 s) though 4.7 s was made, so a trim ran past
    its end (2026-12-10). The timeline now gets each clip's measured length, also for clips sent from the canvas."""
    import subprocess
    from app import store
    from app.config import OUTPUTS
    j = store.create_job(task_type="image_to_video", provider="mock", model="m", params={"prompt": "asked 5 s"},
                         inputs={}, est_seconds=5, est_credits=0, est_usd=0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x160:d=3:r=24",
                    "-pix_fmt", "yuv420p", str(OUTPUTS / f"{j['id']}.mp4")], check=True)
    store.update_job(j["id"], status="succeeded", output_path=f"{j['id']}.mp4")
    v = next(x for x in client.get("/api/timeline-media").json()["videos"] if x["source"] == j["id"])
    assert abs(v["seconds"] - 3.0) < 0.15                                        # measured, not the 5 s asked
    t = client.post("/api/timelines", json={"name": "Lengths"}).json()
    r = client.post(f"/api/timelines/{t['id']}/clips", json={"source": j["id"]}).json()
    assert abs(r["lengths"][j["id"]] - 3.0) < 0.15 and abs(r["doc"]["clips"][0]["out"] - 3.0) < 0.15
    g = client.get(f"/api/timelines/{t['id']}").json()
    assert abs(g["lengths"][j["id"]] - 3.0) < 0.15
    # where each clip plays from comes with the edit: the preview opened black before the library list arrived
    assert g["urls"][j["id"]] == f"/files/outputs/{j['id']}.mp4" and client.get(g["urls"][j["id"]]).status_code == 200
    import pathlib
    assert "TL.urls[c.source]" in (pathlib.Path(__file__).resolve().parent.parent / "static" / "timeline.js").read_text()


def test_a_video_goes_through_sign_off_with_timed_comments_and_a_new_cut_is_its_next_version(client):
    """Videos are signed off like pictures: a timeline edit is sent for review, comments keep their moment, the
    client approves through the link; a newer cut of the same edit becomes the next version of that review (not a
    second review), the approval no longer stands, and the earlier cut is there to compare."""
    import subprocess
    from app import store
    from app.config import OUTPUTS
    def cut(colour):
        j = store.create_job(task_type="timeline", provider="local", model="ffmpeg", params={"prompt": "Spring edit", "timeline": "tl_review1"},
                             inputs={}, est_seconds=2, est_credits=0, est_usd=0)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=160x160:d=2:r=24",
                        "-pix_fmt", "yuv420p", str(OUTPUTS / f"{j['id']}.mp4")], check=True)
        store.update_job(j["id"], status="succeeded", output_path=f"{j['id']}.mp4")
        return j["id"]
    j1 = cut("red")
    d = client.post(f"/api/jobs/{j1}/review", json={"title": "Spring edit"}).json()
    rid = d["run"]
    assert d["outputs"][0]["video"] and d["outputs"][0]["slot"] == "video" and d["title"] == "Spring edit"
    run = next(r for r in client.get("/api/runs").json() if r["id"] == rid)
    assert run["recipe"] == "review" and run["approval"]["stage"] == "draft"
    base = f"/api/runs/{rid}/approval"
    assert client.post(base, json={"action": "submit", "who": "Min", "role": "maker"}).status_code == 200
    c = client.post(f"{base}/comments", json={"who": "Ari", "role": "ad", "text": "Logo too small here", "slot": "video", "at": 1.25}).json()
    assert c["approval"]["comments"][-1]["at"] == 1.25
    assert client.post(f"{base}/comments", json={"who": "Ari", "role": "ad", "text": "x", "at": 1}).status_code == 400   # a time needs its video
    client.post(base, json={"action": "ad_approve", "who": "Ari", "role": "ad"})
    tok = client.get(base).json()["approval"]["token"]
    cc = client.post(f"/api/review/{tok}/comments", json={"who": "Client", "text": "Pin here", "slot": "video", "pin": {"x": 0.25, "y": 0.75}}).json()
    assert cc["approval"]["comments"][-1]["pin"] == {"x": 0.25, "y": 0.75} and "token" not in cc["approval"]
    assert client.post(f"/api/review/{tok}", json={"action": "client_approve", "who": "Client"}).json()["approval"]["stage"] == "approved"
    # a new cut of the same edit
    j2 = cut("blue")
    d2 = client.post(f"/api/jobs/{j2}/review", json={}).json()
    assert d2["run"] == rid                                                      # the same review, next version
    assert d2["approval"]["stage"] == "draft" and d2["approval"]["changed_since_approval"] == ["video"]
    assert d2["outputs"][0]["before"] == f"/files/outputs/{j1}.mp4" and d2["outputs"][0]["url"] == f"/files/outputs/{j2}.mp4"
    assert sum(1 for r in client.get("/api/runs").json() if r["recipe"] == "review") == 1
    assert client.post("/api/jobs/job_nope/review", json={}).status_code == 400


def test_an_approval_from_before_videos_were_signed_off_still_stands(client):
    """Approvals saved before reels joined the set have no "v": their run must not read as changed because a reel
    is now part of what is handed over."""
    from app import approvals, recipes, store
    run = {"id": "run_oldappr01", "created_at": store.now(), "updated_at": store.now(), "recipe": "social_ads", "status": "done",
           "fields": {"product_name": "Mug"}, "steps": [], "error": None, "project_code": None,
           "outputs": [{"slot": "feed_1x1", "asset": "as_a1", "url": "/f/a.jpg", "label": "Feed"},
                       {"label": "Reel", "url": "/f/r.mp4", "reel": True, "asset": "as_r1", "job": None}]}
    recipes._save(run)
    d = approvals._load()
    d[run["id"]] = {**approvals._blank(run["id"]), "stage": "approved", "approved": {"t": 1, "by": "C", "outputs": {"feed_1x1": "as_a1"}}}
    approvals._save(d)
    v = approvals.view(recipes.get_run(run["id"]))
    assert v["stage"] == "approved" and v["changed_since_approval"] == []
    assert set(approvals.deliverables(run)) == {"feed_1x1", "reel"}              # the reel is signed off from now on


def test_a_pin_is_placed_on_the_whole_picture_in_the_studio_as_on_the_client_link():
    """The studio's sign-off grid cropped pictures to squares, so a pin measured there landed elsewhere on the client
    page, which shows the whole picture (2026-12-10). Pinnable pictures are shown whole in both."""
    import pathlib, re
    st = pathlib.Path(__file__).resolve().parents[1] / "static"
    css = (st / "app.css").read_text()
    rule = re.search(r"#apGrid \.ap-pic img\{([^}]*)\}", css)
    assert rule and "object-fit:contain" in rule.group(1) and "aspect-ratio:auto" in rule.group(1)
    style = (st / "review.html").read_text().split("</style>")[0]
    assert "figure img{width:100%" in style and "object-fit:cover" not in style      # the client sees it whole


def test_korean_and_japanese_ad_copy_is_drawn_with_letters_not_boxes(tmp_path, monkeypatch):
    """The bundled ad fonts are Latin only: Korean copy drew as "NO GLYPH" boxes while every check passed
    (2026-12-10). A face missing letters gives way to a system font for the script, Japanese and Chinese break
    between characters, and with no such font at all the ad is flagged instead of passing."""
    from PIL import Image, ImageDraw
    from app import listing, social, voice
    if voice.caption_font("아침", None, "ko")[0] is None or voice.caption_font("朝", None, "ja")[0] is None:
        pytest.skip("no Korean or Japanese font on this computer")
    prod = tmp_path / "p.png"
    im = Image.new("RGB", (600, 600), (246, 246, 244))
    ImageDraw.Draw(im).rectangle((220, 180, 380, 420), fill=(30, 110, 110))
    im.save(prod)
    st = listing.Style({}, None, {})
    for text, sub in (("아침을 천천히", "따뜻함이 오래 가요"), ("朝をゆっくり、温かさが長く続くマグカップ", "手作りの釉薬")):
        img, checks = social.compose("feed_4x5", None, prod, st, text, sub, "", "")
        assert all(voice.covers(st.faces[k], text + sub) for k in ("serif", "text")), st.faces
        assert any("letters; the words use" in c["text"] for c in checks)
        assert not any(c["level"] == "warn" and "boxes" in c["text"] for c in checks)
    # Japanese without spaces still breaks into lines that fit
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    st.start("朝をゆっくり、温かさが長く続くマグカップ")
    f = st.font("serif", 80)
    lines = listing._wrap(d, "朝をゆっくり、温かさが長く続くマグカップ", f, 600)
    assert len(lines) > 1 and all(d.textlength(l, font=f) <= 600 for l in lines)
    assert not any(l.startswith(("、", "。")) for l in lines)                    # no line starts with a comma
    assert st.faces["serif"] != listing.FACES["serif"]
    st.start("Slow mornings")                                                    # back to the brand font for Latin
    assert st.faces == listing.Style({}, None, {}).faces
    # a Korean ad with no button text gets a Korean button, not "Shop now"
    from app import recipes
    assert recipes._ad_words({"ad_headline": "아침을 천천히", "ad_sub": "따뜻함이 오래 가요"}, "a")["ad_cta"] == "지금 구매"
    assert recipes._ad_words({"ad_headline": "Slow mornings"}, "a")["ad_cta"] == "Shop now"
    # no font with the letters: flagged, never a silent pass
    monkeypatch.setattr(voice, "caption_font", lambda *a, **k: (None, "No font with Korean letters on this computer: captions would show empty boxes, so only the SRT file is made."))
    _, checks = social.compose("feed_4x5", None, prod, listing.Style({}, None, {}), "아침을 천천히", "", "", "")
    assert any(c["level"] == "warn" and "empty boxes" in c["text"] for c in checks)


def test_an_ad_set_in_other_languages_and_the_brand_guide(client, photos, monkeypatch):
    """One ad set in several markets: a language version is its own words (typed, or a translation someone has
    read), laid out free in all three sizes with the right button text, signed off with the rest. Every ad is
    checked against the brand's guide: do-not-use words, a required line, the palette, the logo's size."""
    from app import recipes, translate
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    # translation: Claude is asked only through the page's confirm; here it is replaced
    calls = []
    def fake(words, langs, brand_name="", product_name="", avoid=None):
        calls.append((langs, avoid))
        return {l: {"ad_headline": {"ja": "車の鍵を安全に", "es": "Tu llave, a salvo"}[l], "ad_sub": "x", "ad_cta": "", "ad_offer": ""} for l in langs}
    monkeypatch.setattr(translate, "translate", fake)
    monkeypatch.setattr(recipes.translate, "translate", fake)
    t = client.post(f"/api/runs/{rid}/social/translate", json={"langs": ["ja", "es"]}).json()
    assert set(t["words"]) == {"ja", "es"} and t["usd"] > 0
    assert recipes.get_run(rid)["outputs"] == run["outputs"] or len([o for o in recipes.get_run(rid)["outputs"] if o.get("slot")]) == 3  # nothing saved yet
    r = client.put(f"/api/runs/{rid}/social/lang/ja", json={"ad_headline": "車の鍵を安全に", "ad_sub": "二重のシールド"})
    assert r.status_code == 200, r.text
    outs = [o for o in r.json()["outputs"] if (o.get("slot") or "").endswith("_ja")]
    assert [o["slot"] for o in outs] == ["feed_1x1_ja", "feed_4x5_ja", "story_9x16_ja"]
    assert all(o["label"].endswith("· Japanese") for o in outs)
    assert any("Japanese letters" in c["text"] or "reads English" in c["text"] for c in outs[0]["checks"])
    assert recipes._ad_words(r.json()["fields"], "ja")["ad_cta"] == "今すぐ購入"       # not "Shop now" on a Japanese ad
    assert client.put(f"/api/runs/{rid}/social/lang/xx", json={"ad_headline": "x"}).status_code == 400
    assert client.put(f"/api/runs/{rid}/social/lang/es", json={"ad_headline": ""}).status_code == 400
    # the layout editor works on a language version too
    p = client.post(f"/api/runs/{rid}/social/preview", json={"version": "ja", "fmt": "feed_4x5", "adj": {}})
    assert p.status_code == 200, p.text
    # signed off with the rest
    a = client.get(f"/api/runs/{rid}/approval").json()
    assert {"feed_1x1_ja", "story_9x16_ja"} <= {o["slot"] for o in a["outputs"]}
    d = client.delete(f"/api/runs/{rid}/social/lang/ja").json()
    assert not any((o.get("slot") or "").endswith("_ja") for o in d["outputs"])
    # the brand guide
    kit = client.get("/api/brand").json()
    client.put("/api/brand", json={"guide_banned": "cheapest\nsafely", "guide_required": "Free returns",
                                   "guide_colors": "#000000, #ffffff", "guide_logo_min": 20})
    r = client.post(f"/api/runs/{rid}/social/preview", json={"version": "a", "fmt": "feed_4x5", "adj": {}}).json()
    texts = [c["text"] for c in r["checks"] if c["level"] == "warn"]
    assert any("“safely” is on the brand's do-not-use list" in x for x in texts)
    assert any("must say “Free returns”" in x for x in texts)
    assert any("isn't in the brand palette" in x for x in texts)
    from app import social, listing
    g = social.guide({"guide_logo_min": 20, "guide_logo_clear": 5})
    st = listing.Style({}, None, {})
    info = {"size": [1000, 1000], "parts": {"logo": [450, 100, 550, 140], "text": [300, 150, 700, 300]}}
    got = [c["text"] for c in social.guide_checks(g, ["Hello"], st, info)]
    assert any("logo is 10% of the width" in x for x in got) and any("clear space" in x for x in got)
    assert social.guide_checks(social.guide({}), ["cheapest"], st, info) == []          # no guide, no checks
    client.put("/api/brand", json={"guide_banned": "", "guide_required": "", "guide_colors": "", "guide_logo_min": 0})
    assert kit is not None


def test_a_product_photo_is_cut_out_once_not_once_per_ad_size(tmp_path, monkeypatch):
    """An ad set cut the same product photo out three times (once per size), and a busy backdrop failed three
    times: one change to the words took 9 s (2026-12-10). A photo is cut out once, a failure remembered too,
    and a changed file is cut out again."""
    from PIL import Image
    from app import listing
    calls = []
    real = listing.cut_out_backdrop
    monkeypatch.setattr(listing, "cut_out_backdrop", lambda p: (calls.append(p), real(p))[1])
    p = tmp_path / "prod.png"
    im = Image.new("RGB", (400, 400), (246, 246, 244))
    im.paste((30, 110, 110), (140, 100, 260, 320))
    im.save(p)
    a = listing.cutout(p)
    b = listing.cutout(p)
    assert len(calls) == 1 and a[1].shape == b[1].shape
    b[1][:] = 0                                                              # a caller's copy, not the kept one
    assert listing.cutout(p)[1].any()
    busy = tmp_path / "busy.png"
    Image.effect_noise((400, 400), 120).convert("RGB").save(busy)
    for _ in range(2):
        try:
            listing.cutout(busy)
        except ValueError:
            pass
    assert sum(1 for c in calls if c.name == "busy.png") <= 1
    import os, time
    im.paste((200, 60, 60), (140, 100, 260, 320))
    im.save(p)
    os.utime(p, (time.time() + 5, time.time() + 5))
    listing.cutout(p)
    assert sum(1 for c in calls if c.name == "prod.png") == 2


def test_a_changed_brand_guide_rechecks_ads_already_made(client, photos):
    """A do-not-use word set after the ads were made left them saying "All checks passed" (2026-12-10). Shown
    ads are checked against the guide as it is now, without remaking them."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    warn = lambda r: [c["text"] for o in r["outputs"] if o.get("slot") for c in o["checks"] if c["text"].startswith("Brand guide:")]
    assert warn(client.get(f"/api/runs/{rid}").json()) == []
    client.put("/api/brand", json={"guide_banned": "offline"})                 # the headline says "safely offline"
    try:
        got = warn(client.get(f"/api/runs/{rid}").json())
        assert len(got) == 3 and "offline" in got[0]
    finally:
        client.put("/api/brand", json={"guide_banned": ""})
    assert warn(client.get(f"/api/runs/{rid}").json()) == []


def test_the_database_and_settings_are_not_downloadable(client, photos):
    """/files served the whole data folder: the database and approvals.json (every client review link's token)
    could be downloaded by anyone who could reach the studio (2026-12-10). Only uploads and results are served."""
    for name in ("studio.db", "approvals.json", "brand.json", "policy.json"):
        assert client.get(f"/files/{name}").status_code == 404, name
    assert client.get(photos["product"]["url"]).status_code == 200                # an upload still loads


def test_server_health_check_reports_what_the_machine_needs(client):
    h = client.get("/api/health")
    d = h.json()
    assert h.status_code in (200, 503) and {"ok", "ffmpeg", "data_writable", "cjk_fonts", "disk_free_gb", "sign_in"} <= set(d)
    assert d["data_writable"] is True and d["sign_in"] == "off"
    import pathlib, subprocess
    dep = pathlib.Path(__file__).resolve().parents[1] / "deploy"
    for sh in ("backup.sh", "check-server.sh"):
        assert subprocess.run(["bash", "-n", str(dep / sh)]).returncode == 0, sh
    unit = (dep / "aurum.service").read_text()
    assert "--host 127.0.0.1" in unit and "--workers 1" in unit                  # the trusted header needs a private port


def test_what_leaves_for_outside_ai_is_logged_and_the_rules_hold(client, tmp_path, monkeypatch):
    """Every request to an outside AI service is logged with its files; an admin's rules stop generation, Claude,
    or files showing a face before anything is sent."""
    import asyncio
    from PIL import Image
    from app import egress, faces, review, store, worker
    from app.providers import PROVIDERS
    from app.providers.runway import RunwayProvider
    pic = tmp_path / "shot.png"
    Image.new("RGB", (64, 64), (200, 120, 90)).save(pic)

    class Stub(RunwayProvider):          # Runway's path without the network: the upload check, then a task id
        async def submit(self, job):
            self._client()
            egress.check_file(pic, "runway")
            return "task_1"
    monkeypatch.setitem(PROVIDERS, "stub_rw", Stub())
    def job():
        return store.create_job(task_type="text_to_image", provider="stub_rw", model="gen4_image", params={"prompt": "a mug"},
                                inputs={}, est_seconds=0, est_credits=7, est_usd=0.07, project_code="P1")
    j = job()
    asyncio.run(worker.submit(j))
    row = client.get("/api/egress").json()["log"][0]
    assert row["service"] == "runway" and row["job"] == j["id"] and row["project"] == "P1" and row["chars"] == len("a mug")
    assert row["files"][0]["name"] == "shot.png" and row["files"][0]["face"] is False and not row["blocked"]
    # faces kept in-house: the file is stopped, the job fails with the reason, the log says so
    monkeypatch.setattr(faces, "detect", lambda im: [(0.3, 0.3, 0.2, 0.2, 0.9)])
    assert client.put("/api/policy", json={"faces_external": False}).status_code == 200
    j2 = job()
    asyncio.run(worker.submit(j2))
    assert store.get_job(j2["id"])["status"] == "failed" and "face" in store.get_job(j2["id"])["error"]
    log = client.get("/api/egress").json()["log"]
    assert any(r["blocked"] and r["job"] == j2["id"] for r in log)
    # generation off: nothing is sent at all
    client.put("/api/policy", json={"faces_external": True, "external_generation": False})
    j3 = job()
    asyncio.run(worker.submit(j3))
    assert "generation turned off" in store.get_job(j3["id"])["error"]
    # Claude off: its features act as if it isn't set up
    monkeypatch.delenv("STUDIO_REVIEW", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    client.put("/api/policy", json={"external_generation": True, "claude": False})
    assert review.available() is False
    try:
        egress.claude("picture check")
        raise AssertionError("Claude should be stopped")
    except egress.Blocked:
        pass
    client.put("/api/policy", json={"claude": True})
    assert client.get("/api/egress").json()["policy"]["claude"] is True


def test_with_sign_in_on_only_the_signed_in_and_review_links_get_in(client, photos, monkeypatch):
    """A company install behind SSO: the proxy names the person; without it nothing but a client's review link (and
    its pictures) opens. Sign-off steps need the role, are recorded under the signed-in name, and only admins set
    the rules."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    monkeypatch.setenv("STUDIO_AUTH", "header")
    monkeypatch.setenv("STUDIO_ADS", "ad@co.test")
    monkeypatch.setenv("STUDIO_ADMINS", "boss@co.test")
    H = lambda e, n="": {"X-Forwarded-Email": e, "X-Forwarded-User": n}
    client.cookies.clear()                     # a review link opened by an earlier test would let pictures through
    try:
        assert client.get("/api/runs").status_code == 401
        assert client.get(photos["product"]["url"]).status_code == 401
        assert client.get("/api/runs", headers=H("min@co.test")).status_code == 200
        assert client.get("/api/me", headers=H("min@co.test", "Min")).json()["user"]["roles"] == ["maker"]
        # a client's link works without signing in, and then its pictures load: only that run's, not every file in
        # the studio (any valid link used to open all of them, the product photos too, 2026-12-11)
        shown = client.get(f"/api/review/{tok}").json()["outputs"]
        client.cookies.clear()
        assert client.get(f"/review/{tok}").status_code == 200
        assert client.get(shown[0]["url"]).status_code == 200
        assert client.get(photos["product"]["url"]).status_code == 401
        assert client.get("/files/outputs/../studio.db").status_code in (401, 404)
        client.cookies.clear()
        # sign-off: a maker can't act as art director; the step is recorded under the signed-in name
        base = f"/api/runs/{rid}/approval"
        assert client.post(base, json={"action": "submit", "who": "Someone else", "role": "maker"}, headers=H("min@co.test", "Min")).status_code == 200
        assert client.post(base, json={"action": "ad_approve", "who": "Min", "role": "ad"}, headers=H("min@co.test", "Min")).status_code == 403
        r = client.post(base, json={"action": "ad_approve", "who": "x", "role": "ad"}, headers=H("ad@co.test", "Ari"))
        assert r.status_code == 200
        hist = r.json()["approval"]["history"]
        assert [h["who"] for h in hist[-2:]] == ["Min", "Ari"]
        # the rules: admins only
        assert client.put("/api/policy", json={"claude": False}, headers=H("ad@co.test")).status_code == 403
        assert client.put("/api/policy", json={"claude": True}, headers=H("boss@co.test")).status_code == 200
    finally:
        client.cookies.clear()


def test_a_paid_job_over_a_monthly_budget_is_stopped_before_anything_is_sent(client, tmp_path, monkeypatch):
    """Budgets for the studio, each project and each person: a paid job that would go past one this month is stopped
    before it is sent (and logged nowhere outside), the panel warns near a limit, and only admins set them."""
    import asyncio
    from app import budget, egress, store, worker
    from app.providers import PROVIDERS
    from app.providers.runway import RunwayProvider
    sent = []

    class Stub(RunwayProvider):
        async def submit(self, job):
            sent.append(job["id"])
            return "task_1"
    monkeypatch.setitem(PROVIDERS, "stub_rw", Stub())
    def job(usd, project="BUD-1", who="Min"):
        return store.create_job(task_type="image_to_video", provider="stub_rw", model="gen4_turbo", params={"prompt": "x"},
                                inputs={}, est_seconds=5, est_credits=usd * 100, est_usd=usd, project_code=project, user_name=who)
    try:
        assert client.put("/api/budget", json={"projects": {"BUD-1": 1.0}, "person_usd": 0}).status_code == 200
        store.add_usage({"id": "j_old", "provider": "runway", "model": "gen4", "task_type": "image_to_video",
                         "project_code": "BUD-1", "user_name": "Min", "est_seconds": 5}, 60, 0.6, "succeeded")
        line = next(l for l in client.get("/api/budget").json()["lines"] if l["name"] == "Project BUD-1")
        assert line["used"] == 0.6 and line["state"] == "ok"
        j = job(0.75)                                           # 0.6 + 0.75 > 1.0
        asyncio.run(worker.submit(j))
        got = store.get_job(j["id"])
        assert got["status"] == "failed" and "monthly budget" in got["error"] and j["id"] not in sent
        ok = job(0.3)                                           # 0.6 + 0.3 fits
        asyncio.run(worker.submit(ok))
        assert ok["id"] in sent
        other = job(5.0, project="OTHER")                       # another project has no limit
        asyncio.run(worker.submit(other))
        assert other["id"] in sent
        # near the limit: the running 0.3 job counts, so 0.9 of 1.0 is used
        line = next(l for l in client.get("/api/budget").json()["lines"] if l["name"] == "Project BUD-1")
        assert line["state"] == "near" and client.get("/api/budget").json()["warnings"]
        # a person's limit
        client.put("/api/budget", json={"person_usd": 0.5, "projects": {}})
        p = job(0.6, project="X2", who="Ari")
        asyncio.run(worker.submit(p))
        assert "Ari has" in store.get_job(p["id"])["error"]
        # admins only, with sign-in on
        monkeypatch.setenv("STUDIO_AUTH", "header")
        monkeypatch.setenv("STUDIO_ADMINS", "boss@co.test")
        assert client.put("/api/budget", json={"monthly_usd": 1}, headers={"X-Forwarded-Email": "min@co.test"}).status_code == 403
        assert client.put("/api/budget", json={"monthly_usd": 0}, headers={"X-Forwarded-Email": "boss@co.test"}).status_code == 200
    finally:
        monkeypatch.delenv("STUDIO_AUTH", raising=False)
        client.put("/api/budget", json={"monthly_usd": 0, "project_usd": 0, "person_usd": 0, "projects": {}})
        for jid in [x for x in sent]:
            store.update_job(jid, status="failed")


def _face_video(path, frames=48):
    """Two checkered squares standing in for faces (a big one, the main person, and a small one), moving a little."""
    import cv2
    w, h = 320, 240
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (w, h))
    for i in range(frames):
        fr = np.full((h, w, 3), 90, np.uint8)
        chk = (np.indices((60, 60)).sum(0) // 6 % 2 * 255).astype(np.uint8)
        x = 40 + i // 4
        fr[60:120, x:x + 60] = np.dstack([chk, chk // 2, 255 - chk])          # big face
        small = chk[:30, :30]
        fr[150:180, 230:260] = np.dstack([255 - small, small, small // 2])     # small face
        vw.write(fr)
    vw.release()
    return w, h


class _FakeFinder:
    """Finds the two squares by where they are drawn; misses every fifth frame, as a real finder does now and then."""
    def __init__(self, w, h):
        self.w, self.h, self.n = w, h, 0

    def detect(self, img):
        self.n += 1
        if self.n % 5 == 0:
            return 1, None
        sx, sy = img.shape[1] / 320, img.shape[0] / 240
        x = 40 + (self.n - 1) // 4
        rows = [[x * sx, 60 * sy, 60 * sx, 60 * sy] + [0] * 10 + [0.9], [230 * sx, 150 * sy, 30 * sx, 30 * sy] + [0] * 10 + [0.9]]
        return 1, np.array(rows, np.float32)


def test_faces_are_hidden_in_every_frame_or_all_but_the_main_person(tmp_path, monkeypatch, client):
    """Hiding faces on this computer: every face, or all but the main person (seen largest for longest); a frame
    the finder misses keeps its cover; stronger hides more; the result is a new video in the library."""
    import cv2
    from app import mosaic
    src = tmp_path / "faces.mp4"
    w, h = _face_video(src)
    monkeypatch.setattr(mosaic, "_detector", lambda W, H: _FakeFinder(W, H))
    def frames(p):
        cap, out = cv2.VideoCapture(str(p)), []
        while True:
            ok, fr = cap.read()
            if not ok:
                return out
            out.append(fr.astype(np.float32))
    orig = frames(src)
    big = lambda fr, i: fr[64:116, 44 + i // 4:96 + i // 4]
    small = lambda fr: fr[153:177, 233:257]
    texture = lambda a: float(a.std())
    out_all = tmp_path / "all.mp4"
    info = mosaic.hide(src, out_all, "all", "blur", "strong")
    assert info["people"] == 2 and info["hidden"] == 2 and "watch the whole video" in info["note"]
    got = frames(out_all)
    for i in range(len(got)):                                    # every frame covered, the missed ones too
        assert texture(big(got[i], i)) < texture(big(orig[i], i)) * 0.35, i
        assert texture(small(got[i])) < texture(small(orig[i])) * 0.35, i
    out_others = tmp_path / "others.mp4"
    assert mosaic.hide(src, out_others, "others", "mosaic", "strong")["hidden"] == 1
    got = frames(out_others)
    i = 20
    assert abs(texture(big(got[i], i)) - texture(big(orig[i], i))) < 12        # the main person as they were
    assert texture(small(got[i])) < texture(small(orig[i])) * 0.5
    # a lighter cover hides less
    light, strong = tmp_path / "light.mp4", tmp_path / "strong.mp4"
    mosaic.hide(src, light, "all", "blur", "light")
    mosaic.hide(src, strong, "all", "blur", "strong")
    assert texture(big(frames(strong)[20], 20)) < texture(big(frames(light)[20], 20))
    assert "recognisable" in mosaic.hide(src, tmp_path / "l2.mp4", "all", "mosaic", "light")["note"]
    # no faces: said, not a copy passed off as hidden
    monkeypatch.setattr(mosaic, "_detector", lambda W, H: type("N", (), {"detect": lambda self, img: (1, None)})())
    try:
        mosaic.hide(src, tmp_path / "none.mp4")
        raise AssertionError("expected no faces")
    except ValueError as e:
        assert "No faces" in str(e)
    # from the library: a new video, nothing uploaded, no credits
    monkeypatch.setattr(mosaic, "_detector", lambda W, H: _FakeFinder(W, H))
    from app import store
    from app.config import OUTPUTS
    j = store.create_job(task_type="image_to_video", provider="mock", model="m", params={"prompt": "two people"},
                         inputs={}, est_seconds=2, est_credits=0, est_usd=0)
    import shutil
    shutil.copyfile(src, OUTPUTS / f"{j['id']}.mp4")
    store.update_job(j["id"], status="succeeded", output_path=f"{j['id']}.mp4")
    r = client.post(f"/api/jobs/{j['id']}/hide-faces", json={"mode": "others", "style": "blur", "strength": "normal"})
    assert r.status_code == 200, r.text
    n = r.json()
    assert n["status"] == "succeeded" and n["task_type"] == "face_blur" and n["est_credits"] == 0
    assert n["inputs"]["faces"]["hidden"] == 1 and n["inputs"]["source"] == j["id"]
    assert client.post("/api/jobs/job_nope/hide-faces", json={}).status_code == 400
    tpl = next(t for t in client.get("/api/templates").json() if t["id"] == "youtube_edit")
    assert any(f["id"] == "faces" for f in tpl["fields"])


def test_a_video_that_says_words_not_in_its_script_is_flagged(client, monkeypatch):
    """Veo 3.1 Fast, asked to say "안녕하세요, 오늘의 날씨입니다.", said syllables that are not words in the middle
    (2026-12-10). A video made with a script is listened to on this computer and compared with it; words that are
    not in the script are flagged on the video, while a small mishearing of a name is not."""
    import asyncio
    from app import speechcheck as sc, store, worker
    bad = sc.compare("안녕하세요, 오늘의 날씨입니다.", "안녕하세요 온치컨의 오토허교 오늘의 날씨입니다.")
    assert bad["verdict"] == "warn" and bad["extra"] == ["온치컨의", "오토허교"]
    assert sc.compare("안녕하세요, 아우름 날씨입니다.", "안녕하세요 아우룸 날씨입니다")["verdict"] == "ok"
    assert sc.compare("Good morning, here is the weather.", "Good morning here is the weather")["verdict"] == "ok"
    assert sc.compare("내일은 맑겠습니다. 아침은 쌀쌀하겠습니다.", "내일은 맑겠습니다")["missing"]          # a line left out
    j = {"task_type": "image_to_video", "params": {"audio": True, "prompt": 'She says in Korean: "안녕하세요, 오늘의 날씨입니다." Calm.'}}
    assert sc.script_of(j) == "안녕하세요, 오늘의 날씨입니다."
    assert sc.script_of({**j, "params": {**j["params"], "audio": False}}) is None                # no sound, nothing to hear
    assert sc.script_of({"task_type": "talking_video", "params": {"prompt": "대본입니다."}}) == "대본입니다."
    # after a video is made, the result is kept on it for the screen
    job = store.create_job(task_type="image_to_video", provider="mock", model="m", params=j["params"], inputs={},
                           est_seconds=4, est_credits=0, est_usd=0)
    monkeypatch.setattr(sc, "check", lambda video, script: sc.compare(script, "안녕하세요 온치컨의 오토허교 오늘의 날씨입니다."))
    asyncio.run(worker._speech_check(job["id"], "x.mp4", "안녕하세요, 오늘의 날씨입니다."))
    got = store.get_job(job["id"])["inputs"]["speech_check"]
    assert got["verdict"] == "warn" and "오토허교" in got["extra"]


def test_a_script_word_said_wrongly_is_flagged_but_a_misheard_name_is_not():
    """The 8-second Veo take said "쌀쌀하겠습니다" as "싼슴하겠습니다" and the speech check passed it, because a word
    loosely like a script word counted as said (2026-12-10). Two syllables off is now flagged; one is not."""
    from app import speechcheck as sc
    r = sc.compare("안녕하세요, 오늘의 날씨입니다. 내일은 전국이 맑고, 아침에는 쌀쌀하겠습니다.",
                   "안녕하세요 오늘의 날씨입니다. 내일은 전국이 맑고 아침에는 싼슴하겠습니다.")
    assert r["verdict"] == "warn" and r["unclear"] == ["싼슴하겠습니다 ≠ 쌀쌀하겠습니다"]
    assert sc.compare("안녕하세요, 아우름 날씨입니다.", "안녕하세요 아우룸 날씨입니다")["verdict"] == "ok"
    assert sc.compare("Good morning, here is the weather.", "Good morning here is the whether")["verdict"] == "ok"


def test_a_risky_line_is_flagged_before_the_take_is_paid_for(client):
    """Two Veo takes (180 credits) came out wrong before anything could check them: invented syllables mid-line, then
    "맑고" said haltingly and "쌀쌀" as "싼슴" (2026-12-10). Before paying, the price line now names the risky words;
    the prompt sent always says "only these words"; and a stalled word is flagged after the take."""
    from app import speechcheck as sc
    from app.providers import PROVIDERS
    take2 = 'She says: "안녕하세요, 오늘의 날씨입니다. 내일은 전국이 맑고, 아침에는 쌀쌀하겠습니다."'
    w = sc.preflight(take2, 8)
    assert any("맑고" in x for x in w) and any("쌀쌀하겠습니다" in x for x in w)
    assert sc.preflight('She says: "안녕하세요, 오늘의 날씨입니다."', 4) == []          # take 1's plain line is fine
    assert sc.preflight(take2, 8, audio=False) == []
    assert any("syllables" in x for x in sc.preflight('She says: "' + "가나다라마바사아자차" * 5 + '"', 4))
    assert any("Hangul" in x for x in sc.preflight('He says: "오늘 3시에 AI 수업이 있어요."', 8))
    r = client.get("/api/speech/preflight", params={"prompt": take2, "seconds": 8}).json()
    assert len(r["warnings"]) == 2
    # the prompt sent to the model says "only these words" when it quotes speech with sound, and fits the limit
    job = {"params": {"prompt": take2, "duration": 8, "ratio": "1280:720", "audio": True}}
    sent = PROVIDERS["veo_fast"].body(job, None)["promptText"]
    assert sent.endswith(sc.GUARD) and "맑고" in sent
    long = {"params": {**job["params"], "prompt": take2 + " Calm studio." * 90}}
    assert len(PROVIDERS["veo_fast"].body(long, None)["promptText"]) <= 1000
    assert sc.GUARD not in PROVIDERS["veo_fast"].body({"params": {**job["params"], "audio": False}}, None)["promptText"]
    # after the take: 맑고 at 0.32 s a syllable with a silence inside is a stall; a comma's pause at a word's edge isn't
    words = [[(0.0, 0.5, "안녕하세요"), (0.5, 1.1, "오늘의"), (1.1, 1.76, "날씨입니다.")],
             [(2.34, 2.86, "내일은"), (2.86, 3.42, "전국이"), (3.42, 4.06, "맑고"), (4.06, 4.88, "아침에는"), (4.88, 5.8, "끝.")]]
    loud = [-20.0] * 300
    for i in range(int(3.70 / .02), int(3.84 / .02)):
        loud[i] = -55.0
    assert sc.halting(words, loud) == ["맑고"]
    loud = [-20.0] * 300
    for i in range(int(3.44 / .02), int(3.80 / .02)):                                  # the pause sits at the edge
        loud[i] = -55.0
    assert sc.halting(words, loud) == []
    assert sc.compare("내일은 맑고", "내일은 맑고", ["맑고"])["verdict"] == "warn"


def test_a_talking_person_keeps_the_photos_own_background(tmp_path, monkeypatch):
    """Runway's avatar clip came back as a re-centred close-up with the set redrawn: the weather map beside the
    presenter was gone (2026-12-10). With "keep the photo's background", only the head is taken from the clip and put
    back on the photo, at the photo's size, with the clip's sound."""
    import subprocess

    import cv2
    import numpy as np

    from app import keepset
    # photo: a grey set with a blue "map" on the right and a skin-coloured face on the left
    P = np.full((360, 640, 3), 90, np.uint8)
    P[40:320, 380:620] = (200, 120, 40)
    cv2.ellipse(P, (160, 150), (40, 55), 0, 0, 360, (150, 170, 210), -1)
    photo = tmp_path / "p.png"
    cv2.imwrite(str(photo), P)
    # clip: a close-up, face twice as big at the centre, on a plain green backdrop the avatar "redrew"
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00a000:s=320x240:d=1:r=12",
                    "-f", "lavfi", "-i", "sine=f=440:d=1", "-vf", "drawbox=x=120:y=60:w=80:h=110:color=0xd2aa96:t=fill",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)], check=True)

    def fake(img):                                          # x, y, w, h, then eyes, nose, mouth corners
        if img.shape[1] == 640:
            x, y, w, h = 120, 95, 80, 110
        else:
            x, y, w, h = 120, 60, 80, 110
        cx = x + w / 2
        return np.array([x, y, w, h, cx - 18, y + 40, cx + 18, y + 40, cx, y + 60, cx - 14, y + 80, cx + 14, y + 80, .9],
                        np.float32)
    out = tmp_path / "o.mp4"
    r = keepset.onto_photo(photo, clip, out, detect=fake)
    assert r["size"] == [640, 360]
    cap = cv2.VideoCapture(str(out))
    ok, fr = cap.read()
    assert ok and fr.shape[:2] == (360, 640)
    assert abs(int(fr[180, 500, 0]) - 200) < 25                # the map on the right is still the photo's
    assert fr[150, 160, 1] < 200                               # the face area is the clip's, not the green backdrop
    assert not (fr[30, 30, 1] > 140 and fr[30, 30, 0] < 60)     # the corner is the photo's set, not the clip's green
    from app import media
    assert media.probe(out).get("has_audio")
    import pytest
    with pytest.raises(ValueError):
        keepset.onto_photo(photo, clip, tmp_path / "x.mp4", detect=lambda img: None)


def test_the_backdrop_beside_a_presenters_hair_is_not_taken_for_the_person():
    """With "keep the photo's background", the avatar's redrawn set showed as a soft halo beside the presenter's hair
    at shoulder height: GrabCut started from a plain rectangle took the backdrop there for the person, because the
    lit panel behind her appeared nowhere outside that rectangle (2026-12-10). Drawn here: a dark studio, a lit panel
    only behind the person, a suit, hair, a face."""
    import cv2

    from app import keepset
    P = np.full((360, 640, 3), (60, 60, 60), np.uint8)
    cv2.rectangle(P, (40, 60), (300, 330), (170, 60, 150), -1)
    cv2.rectangle(P, (50, 270), (270, 360), (190, 150, 120), -1)
    cv2.ellipse(P, (160, 150), (62, 100), 0, 0, 360, (30, 45, 70), -1)
    cv2.ellipse(P, (160, 145), (40, 55), 0, 0, 360, (150, 170, 210), -1)
    cv2.rectangle(P, (145, 195), (175, 275), (150, 170, 210), -1)
    x, y, w, h = 120, 90, 80, 110
    per = keepset._person(P, (x, y, w, h))
    assert per[145, 160] > 0.9                                 # the face is the person
    assert per[int(y + h * 1.3), int(x - w * 0.62)] < 0.1     # the lit panel left of her hair is not
    assert per[int(y + h * 1.3), int(x + w * 1.62)] < 0.1     # nor right of it

def test_a_marked_number_plate_is_followed_and_hidden(tmp_path):
    """Hiding faces only covered faces; a number plate or a logo couldn't be hidden at all (2026-12-10). An area marked
    once on a frame is now followed through the video (it moves) and hidden there, on this computer."""
    import cv2

    from app import mosaic
    W, H, n = 320, 180, 24
    rng = np.random.default_rng(5)
    plate = rng.integers(0, 255, (16, 48, 3), dtype=np.uint8)          # a busy patch, like characters on a plate
    src = tmp_path / "car.mp4"
    vw = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 12, (W, H))
    for i in range(n):
        fr = np.full((H, W, 3), 70, np.uint8)
        x = 40 + i * 6                                                   # drives to the right
        fr[100:116, x:x + 48] = plate
        vw.write(fr)
    vw.release()
    got = mosaic.follow_area(src, 1.0, [(40 + 12 * 6) / W, 100 / H, 48 / W, 16 / H])
    assert len(got) >= n - 2                                            # followed both ways from the marked frame
    first, last = got[min(got)], got[max(got)]
    assert abs(first[0] * W - (40 + min(got) * 6)) < 4 and abs(last[0] * W - (40 + max(got) * 6)) < 4
    out = tmp_path / "o.mp4"
    info = mosaic.hide(src, out, "pick", "mosaic", "strong", [], [{"t": 1.0, "box": [(40 + 72) / W, 100 / H, 48 / W, 16 / H]}],
                       None)
    assert info["areas"] == 1
    cap = cv2.VideoCapture(str(out))
    for i in range(n):
        ok, fr = cap.read()
        if i in (2, 20):
            x = 40 + i * 6
            patch = fr[102:114, x + 4:x + 44].astype(float)
            orig = plate[2:14, 4:44].astype(float)
            assert np.abs(patch - orig).mean() > 25                       # covered, not the plate as it was


def test_faces_can_be_picked_one_by_one(tmp_path, monkeypatch):
    """Every face or everyone but the main person wasn't enough: a passer-by or two needed hiding while others stayed
    (2026-12-10). The faces found are listed with thumbnails, and only those picked are hidden."""
    import cv2

    from app import mosaic
    W, H = 320, 180
    src = tmp_path / "v.mp4"
    vw = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 12, (W, H))
    for i in range(12):
        fr = np.full((H, W, 3), 60, np.uint8)
        fr[40:100, 40:90] = (40, 200, 40)                                # person 0: green
        fr[40:100, 200:250] = (40, 40, 200)                              # person 1: red
        vw.write(fr)
    vw.release()
    fake = [{"frames": {i: (40 / W, 40 / H, 50 / W, 60 / H) for i in range(12)}},
            {"frames": {i: (200 / W, 40 / H, 50 / W, 60 / H) for i in range(12)}}]
    monkeypatch.setattr(mosaic, "find", lambda s, step=None: (fake, {"fps": 12.0, "frames": 12, "w": W, "h": H, "step": 1}))
    ppl = mosaic.people(src, tmp_path, "v", tmp_path / "v_faces.json")
    assert [p["id"] for p in ppl] == [0, 1] and all((tmp_path / p["thumb"]).exists() for p in ppl)
    out = tmp_path / "o.mp4"
    mosaic.hide(src, out, "pick", "mosaic", "strong", [1], [], tmp_path / "v_faces.json")
    ok, fr = cv2.VideoCapture(str(out)).read()
    assert abs(int(fr[70, 65, 1]) - 200) < 30                            # person 0 not picked: as it was
    import pytest
    with pytest.raises(ValueError):
        mosaic.hide(src, tmp_path / "x.mp4", "pick", "blur", "strong", [], [], None)


def test_scrolling_lists_scroll_instead_of_squeezing_their_tiles():
    """With many clips, the timeline's video list squeezed its tiles into thin strips to fit its height: tiles with
    overflow:hidden have no minimum size in a grid (2026-12-11). Every grid that scrolls sizes its rows by content."""
    import re
    from pathlib import Path
    css = re.sub(r"/\*.*?\*/", "", (Path(__file__).parent.parent / "static" / "app.css").read_text(), flags=re.S)
    rules = re.findall(r"([^{}]+)\{([^}]*)\}", css)
    scrolling = [sel.strip() for sel, body in rules if "display:grid" in body and re.search(r"overflow(-y)?:auto", body)]
    assert scrolling, "no scrolling grids found"
    sized = " ".join(sel for sel, body in rules if "grid-auto-rows:max-content" in body)
    for sel in scrolling:
        name = sel.split(",")[0].split()[-1]
        assert name in sized, f"{sel} can squeeze its tiles"


def test_an_unknown_price_job_is_stopped_once_a_limit_is_used_up_and_jobs_carry_the_signed_in_person(client, monkeypatch):
    """A paid job whose price isn't published (est_usd None, like a first avatar set-up) passed every budget limit,
    and almost every job was created without a person, so the per-person limit counted nothing (2026-12-11)."""
    from app import budget, egress, store
    try:
        assert client.put("/api/budget", json={"monthly_usd": 1.0}).status_code == 200
        egress.set_user("min@co.test")
        j = store.create_job(task_type="image_to_video", provider="stub", model="m", params={}, inputs={},
                             est_seconds=5, est_credits=100, est_usd=1.0)
        assert j["user_name"] == "min@co.test"                     # recorded under the signed-in person
        unknown = {"id": "x", "est_usd": None, "project_code": "", "user_name": "min@co.test"}
        import pytest
        with pytest.raises(budget.OverBudget, match="doesn't publish"):
            budget.check_job(unknown)                              # the studio's $1 is already taken by the queued job
        store.update_job(j["id"], status="failed")
        budget.check_job(unknown)                                  # with room left, an unknown price may go
    finally:
        egress.set_user("")
        client.put("/api/budget", json={"monthly_usd": 0})


def test_a_job_whose_result_cant_be_saved_fails_instead_of_running_forever(client, monkeypatch):
    """When saving a finished result failed (an expired download link, a failed remux), the job stayed "running" for
    good: downloaded again every poll, its charge never logged (2026-12-11). It now fails, and the charge is logged."""
    import asyncio
    from app import store, worker
    from app.providers import PROVIDERS
    from app.providers.base import PollResult

    class Done:
        async def poll(self, tid):
            return PollResult(status="succeeded", output="https://example.invalid/gone.mp4", credits=40)
    monkeypatch.setitem(PROVIDERS, "stub_done", Done())
    async def boom(job, src):
        raise RuntimeError("link expired")
    monkeypatch.setattr(worker, "_finish", boom)
    j = store.create_job(task_type="image_to_video", provider="stub_done", model="m", params={}, inputs={},
                         est_seconds=5, est_credits=40, est_usd=0.4)
    store.update_job(j["id"], status="running", provider_task_id="t1")
    asyncio.run(worker.poll(store.get_job(j["id"])))
    got = store.get_job(j["id"])
    assert got["status"] == "failed" and "link expired" in got["error"]
    assert any(r["job_id"] == j["id"] for r in store.usage_rows())


def test_the_keep_faces_in_rule_looks_at_the_whole_video_and_doubts_what_it_cant_read(tmp_path, monkeypatch):
    """With faces kept in-house, a video was only looked at in its first 10 seconds (and needed a face in half the
    frames looked at), and a file it couldn't read or an unknown kind of picture counted as no face: a person
    appearing at 12 s, or a .gif, would have gone out (2026-12-11)."""
    import cv2
    from app import egress, faces
    src = tmp_path / "late.mp4"
    vw = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 90))
    for i in range(150):                                         # 15 s; "a person" (a bright frame) from 12 s
        vw.write(np.full((90, 160, 3), 220 if i >= 120 else 30, np.uint8))
    vw.release()
    monkeypatch.setattr(faces, "detect", lambda fr: [(0.4, 0.3, 0.2, 0.3, 0.9)] if fr.mean() > 128 else [])
    assert egress.has_face(src)
    (tmp_path / "x.gif").write_bytes(b"GIF89a")
    assert egress.has_face(tmp_path / "x.gif")                   # can't look: counts as a face
    (tmp_path / "v.mp3").write_bytes(b"ID3")
    assert not egress.has_face(tmp_path / "v.mp3")                # sound has no face


def test_hiding_faces_ends_the_job_on_any_failure_and_refuses_impossible_areas(client, monkeypatch):
    """Hiding faces only caught two kinds of error, so a broken pipe or an OpenCV error left the new job "running"
    for good; an area at Infinity was accepted and crashed it (2026-12-11)."""
    import subprocess
    from app import mosaic, store
    from app.config import OUTPUTS
    v = store.create_job(task_type="image_to_video", provider="mock", model="m", params={}, inputs={},
                         est_seconds=1, est_credits=0, est_usd=0)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=1:r=10",
                    "-pix_fmt", "yuv420p", str(OUTPUTS / f"{v['id']}.mp4")], check=True)
    store.update_job(v["id"], status="succeeded", output_path=f"{v['id']}.mp4")
    jid = v["id"]
    r = client.post(f"/api/jobs/{jid}/hide-faces", json={"mode": "pick", "areas": [{"t": 0, "box": [2, 0, 0.1, 0.1]}]})
    assert r.status_code == 422                                   # outside the picture: refused up front
    def boom(*a, **k):
        raise BrokenPipeError("encoder went away")
    monkeypatch.setattr(mosaic, "hide", boom)
    r = client.post(f"/api/jobs/{jid}/hide-faces", json={"mode": "all"})
    assert r.status_code == 400
    face_jobs = [j for j in store.list_jobs(50) if j["task_type"] == "face_blur"]
    assert face_jobs and face_jobs[0]["status"] == "failed"


def test_a_damaged_settings_file_fails_closed_and_saves_are_whole(client):
    """The rules, budgets and sign-offs were written in place, and a file that couldn't be read counted as empty:
    a reader caught mid-write saw "no rules", "no limits" or "no sign-offs", and the next save kept the loss
    (2026-12-11). Saves now replace the file in one step; a damaged file stops things instead."""
    import pytest
    from app import approvals, budget, egress, safefile
    saved = {p: (p.read_text() if p.exists() else None) for p in (egress.POLICY_PATH, budget.PATH, approvals.PATH)}
    try:
        egress.POLICY_PATH.write_text('{"external_generation": tr')
        pol = egress.policy()
        assert pol["damaged"] and not pol["external_generation"] and not pol["faces_external"]
        budget.PATH.write_text("{")
        with pytest.raises(budget.OverBudget, match="damaged"):
            budget.check(0.5)
        approvals.PATH.write_text('{"run_1": {"tok')
        with pytest.raises(safefile.Unreadable):
            approvals.run_for_token("anything")
        safefile.write(budget.PATH, {"monthly_usd": 3})
        assert budget.settings()["monthly_usd"] == 3
        assert not [f for f in budget.PATH.parent.iterdir() if f.name.endswith(".tmp")]
    finally:
        for p, text in saved.items():
            if text is None:
                p.unlink(missing_ok=True)
            else:
                p.write_text(text)


def test_a_picture_swapped_during_review_goes_back_to_the_maker_and_a_stale_page_cant_approve(client, photos, monkeypatch):
    """A picture changed while the set was with the art director or the client stayed in review, and the client's
    approval was recorded against pictures nobody had seen; a signed-in maker could also approve in the client's
    name through the link (2026-12-11)."""
    run = _listing(client, photos)
    rid = run["id"]
    token = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda action, role, who="Kim": client.post(f"/api/runs/{rid}/approval", json={"action": action, "who": who, "role": role})
    step("submit", "maker"); step("ad_approve", "ad", who="Lee")
    page = client.get(f"/api/review/{token}").json()
    assert page["approval"]["stage"] == "client_review" and page["fingerprint"]
    client.post(f"/api/runs/{rid}/slots/steps", json={"changes": {"steps_headline": "Swapped while in review."}})
    assert client.get(f"/api/runs/{rid}/approval").json()["approval"]["stage"] == "draft"   # back to the maker
    r = client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Park", "seen": page["fingerprint"]})
    assert r.status_code in (400, 409)
    # sent again, the client sees the new version; an approval from the old page is refused
    step("submit", "maker"); step("ad_approve", "ad", who="Lee")
    r = client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Park", "seen": page["fingerprint"]})
    assert r.status_code == 409
    fresh = client.get(f"/api/review/{token}").json()["fingerprint"]
    # staff signed in can't approve as the client
    monkeypatch.setenv("STUDIO_AUTH", "header")
    try:
        r = client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Park", "seen": fresh},
                        headers={"X-Forwarded-Email": "min@co.test"})
        assert r.status_code == 403
    finally:
        monkeypatch.delenv("STUDIO_AUTH", raising=False)
        client.cookies.clear()
    r = client.post(f"/api/review/{token}", json={"action": "client_approve", "who": "Park", "seen": fresh})
    assert r.status_code == 200 and r.json()["approval"]["stage"] == "approved"


def test_a_job_stopped_by_the_budget_is_logged_as_blocked_not_sent(client, monkeypatch):
    """A paid job stopped by a monthly limit appeared in "Data sent out" as a normal request to Runway, though
    nothing had left (2026-12-11)."""
    import asyncio
    from app import egress, store, worker
    from app.providers import PROVIDERS
    from app.providers.runway import RunwayProvider

    class Stub(RunwayProvider):
        async def submit(self, job):
            raise AssertionError("should not be sent")
    monkeypatch.setitem(PROVIDERS, "stub_rw2", Stub())
    try:
        client.put("/api/budget", json={"monthly_usd": 0.01})
        j = store.create_job(task_type="image_to_video", provider="stub_rw2", model="m", params={"prompt": "x"},
                             inputs={}, est_seconds=5, est_credits=100, est_usd=1.0)
        asyncio.run(worker.submit(j))
        row = next(r for r in egress.log(50) if r["job"] == j["id"])
        assert row["blocked"]
    finally:
        client.put("/api/budget", json={"monthly_usd": 0})


def test_jobs_cut_off_by_a_restart_are_failed_instead_of_running_for_good(client):
    """A job marked "running" whose sending (or local work) was cut off by a restart had no task at the provider,
    so polling skipped it and it stayed "running" for good (2026-12-11)."""
    from app import store, worker
    j = store.create_job(task_type="face_blur", provider="local", model="yunet", params={}, inputs={},
                         est_seconds=1, est_credits=0, est_usd=0)
    store.update_job(j["id"], status="running")
    sent = store.create_job(task_type="image_to_video", provider="mock", model="m", params={}, inputs={},
                            est_seconds=1, est_credits=0, est_usd=0)
    store.update_job(sent["id"], status="running", provider_task_id="task_9")
    cut = worker.fail_interrupted()
    assert j["id"] in cut and store.get_job(j["id"])["status"] == "failed"
    # one with a task is left to the poller (which may fail it itself: the mock forgets tasks; reading its status
    # here raced with the live poller, 2026-12-12)
    assert sent["id"] not in cut


def test_the_setup_check_lists_every_part_with_what_to_do(client, monkeypatch):
    """A first install only learned at the first failure that ffmpeg, the CJK fonts or speech recognition were
    missing (2026-12-11). The setup check lists every part, needed or optional, with the fix for this computer."""
    import shutil
    r = client.get("/api/setup-check").json()
    keys = {i["key"] for i in r["items"]}
    assert {"python", "ffmpeg", "write", "disk", "fonts", "faces", "whisper", "runway", "claude"} <= keys
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name in ("ffmpeg", "ffprobe") else real(name, *a, **k))
    r = client.get("/api/setup-check").json()
    ff = next(i for i in r["items"] if i["key"] == "ffmpeg")
    assert not ff["ok"] and ff["need"] == "needed" and "ffmpeg" in ff["fix"] and not r["ready"]


def test_the_spend_panel_shows_this_month_cost_per_result_people_and_free_work(client):
    """The spend panel showed only all-time totals: not this month, not the cost of one usable result, not who
    spent it, and not how much was done at no cost on this computer (the "editing is free" claim, in numbers)."""
    from app import store
    j = store.create_job(task_type="image_to_video", provider="mock", model="m1", params={}, inputs={},
                         est_seconds=5, est_credits=100, est_usd=1.0, user_name="Min")
    store.update_job(j["id"], status="succeeded")
    store.add_usage(store.get_job(j["id"]), 100, 1.0, "succeeded")
    f = store.create_job(task_type="timeline", provider="local", model="ffmpeg", params={}, inputs={},
                         est_seconds=12, est_credits=0, est_usd=0)
    store.update_job(f["id"], status="succeeded")
    d = client.get("/api/spend").json()
    assert d["month"]["usd"] >= 1.0 and d["per_result_usd"] is not None
    assert any(g["key"] == "Min" for g in d["by_person"])
    assert d["free"]["jobs"] >= 1


def test_a_paid_run_action_runs_once_even_when_clicked_twice(client):
    """Two clicks close together both passed the busy check (it was set only after the paid jobs had started), so
    both paid; and shots [0, 0, 0] bought shot 1 three times (2026-12-11)."""
    import asyncio
    from app import recipes
    calls = []

    @recipes._once("demo")
    async def paid(rid):
        calls.append(rid)
        await asyncio.sleep(0.05)
        return "ok"

    async def both():
        return await asyncio.gather(paid("run_x"), paid("run_x"), return_exceptions=True)
    got = asyncio.run(both())
    assert calls == ["run_x"] and sum(isinstance(g, ValueError) for g in got) == 1
    assert asyncio.run(paid("run_x")) == "ok"                    # free again once the first is done


def test_after_a_restart_marks_left_in_memory_are_cleared_and_running_runs_end(client):
    """A restart left scene marks, a listing video, a finish and a template run "being made" for good: the scene
    couldn't be made again or undone and the run card said running forever (2026-12-11)."""
    from app import recipes
    run = {"id": "run_restart1", "created_at": recipes.now(), "updated_at": recipes.now(), "recipe": "amazon_listing",
           "status": "running", "fields": {"_busy": {"life": "job_1"}, "_video_busy": True,
                                            "_finish": {"status": "running"}}, "steps": [], "outputs": [], "error": None,
           "project_code": None}
    recipes._save(run)
    assert "run_restart1" in recipes.clear_interrupted()
    r = recipes.get_run("run_restart1")
    assert r["status"] == "failed" and not r["fields"].get("_busy") and not r["fields"].get("_video_busy")
    assert r["fields"]["_finish"]["status"] == "failed"


def test_the_template_runner_keeps_edits_made_while_it_waits(client):
    """The runner saved its whole copy of the run at each step: a headline changed while the music was being made
    was undone at the next step (2026-12-11). It now saves only what it changed, on top of the stored run."""
    from app import recipes
    run = {"id": "run_merge1", "created_at": recipes.now(), "updated_at": recipes.now(), "recipe": "social_ads",
           "status": "running", "fields": {"ad_headline": "Old", "n": 1}, "steps": [], "outputs": [{"label": "A", "url": "/a", "job": None, "slot": "s1"}],
           "error": None, "project_code": None}
    recipes._save(run)
    ctx = recipes.Ctx(run)
    with recipes._run_lock("run_merge1"):                        # an edit made while the runner waits
        r = recipes.get_run("run_merge1")
        r["fields"]["ad_headline"] = "New"
        r["outputs"][0]["url"] = "/a2"
        recipes._save(r)
    ctx.run["fields"]["n"] = 2                                    # the runner's own change
    s = ctx.step("Next")
    ctx.done(s)
    r = recipes.get_run("run_merge1")
    assert r["fields"]["ad_headline"] == "New" and r["fields"]["n"] == 2
    assert r["outputs"][0]["url"] == "/a2" and r["steps"][-1]["status"] == "done"


def test_board_positions_are_finite_and_the_talking_card_keeps_its_background_choice(client):
    """A position of "nan" or 1e999 was saved as is and every later read of the board failed; and the talking card's
    background choice was dropped on save, so "keep the photo's background" was always on (2026-12-11)."""
    from app import canvas
    nodes, _ = canvas.clean({"nodes": [{"id": "a1", "type": "talking", "x": "nan", "y": 1e999,
                                        "data": {"background": "redraw"}}]})
    assert nodes[0]["x"] == 0 and abs(nodes[0]["y"]) <= 1e6 and nodes[0]["data"]["background"] == "redraw"


def test_uploads_must_be_real_media_and_huge_requests_are_refused_early(client):
    """A ".mp4" that was really a playlist would make ffmpeg open what it names; an unreadable upload stayed in the
    inputs folder; a request far over the limit was written to disk before being refused; a broken UTF-16 report
    crashed the server (2026-12-11)."""
    import io
    r = client.post("/api/assets", files={"file": ("x.mp4", io.BytesIO(b"#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n"), "video/mp4")})
    assert r.status_code == 400
    r = client.post("/api/assets", content=b"x", headers={"content-length": str(5 << 30), "content-type": "application/octet-stream"})
    assert r.status_code == 413


def test_new_scene_pictures_arriving_dont_undo_a_change_made_meanwhile(client, monkeypatch):
    """Scene changes read the run, waited minutes for pictures and reviews, then saved their old copy: a picture picked
    for another scene in the meantime was undone (code review 2, 2026-12-11). Every scene save now re-reads under the
    run's lock."""
    import asyncio
    from app import recipes
    run = {"id": "run_takes1", "created_at": recipes.now(), "updated_at": recipes.now(), "recipe": "amazon_listing",
           "status": "done", "fields": {"_scenes": {"life": "a_life", "step0": "a_old"}, "_busy": {"life": "j1"}},
           "steps": [], "outputs": [], "error": None, "project_code": None}
    recipes._save(run)
    jobs = {"j1": {"id": "j1", "status": "succeeded", "inputs": {"result_asset": {"id": "a_new1"}}},
            "j2": {"id": "j2", "status": "succeeded", "inputs": {"result_asset": {"id": "a_new2"}}}}
    monkeypatch.setattr(recipes.store, "get_job", lambda i: jobs.get(i))

    def review_meanwhile(run, key, aid):       # while the new pictures are checked, the user picks another scene
        with recipes._run_lock("run_takes1"):
            r = recipes.get_run("run_takes1")
            r["fields"]["_scenes"]["step0"] = "a_picked"
            recipes._save(r)
        return None
    monkeypatch.setattr(recipes, "_auto_review", review_meanwhile)
    asyncio.run(recipes._collect_takes("run_takes1", "life", ["j1", "j2"]))
    f = recipes.get_run("run_takes1")["fields"]
    assert f["_scenes"]["step0"] == "a_picked"
    assert f["_takes"]["life"]["assets"] == ["a_new1", "a_new2"] and not f["_busy"].get("life")


def test_a_client_link_shows_only_client_comments_and_goes_out_from_the_art_director(client, photos, monkeypatch):
    """Security review: a client link showed staff notes ("margin is thin"), the history and people's names; a maker
    could copy the link and sign off as the client from a private window; links never expired (2026-12-11)."""
    from app import approvals
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid, base = run["id"], f"/api/runs/{run['id']}/approval"
    tok = client.get(base).json()["approval"]["token"]
    client.post(f"{base}/comments", json={"who": "Mina", "role": "maker", "text": "INTERNAL: margin is thin"})
    client.post(base, json={"action": "submit", "who": "Mina", "role": "maker"})
    client.post(base, json={"action": "request_changes", "who": "Alex", "role": "ad", "note": "INTERNAL: reused stock"})
    client.post(base, json={"action": "submit", "who": "Mina", "role": "maker"})
    client.post(base, json={"action": "ad_approve", "who": "Alex", "role": "ad"})
    assert client.post(f"/api/review/{tok}/comments", json={"who": "Kim", "text": "Logo bigger"}).status_code == 200
    seen = client.get(f"/api/review/{tok}").json()["approval"]
    assert [c["text"] for c in seen["comments"]] == ["Logo bigger"]
    assert seen["history"] == [] and seen["people"] == {} and "token" not in seen
    assert "INTERNAL" not in str(client.get(f"/api/review/{tok}").json())
    # sign-in on: only an art director gets the link, and a new link stops the old one
    monkeypatch.setenv("STUDIO_AUTH", "header")
    monkeypatch.setenv("STUDIO_ADS", "ad@co.test")
    H = lambda e: {"X-Forwarded-Email": e}
    try:
        assert client.get(base, headers=H("min@co.test")).json()["approval"]["token"] is None
        assert client.get(base, headers=H("ad@co.test")).json()["approval"]["token"] == tok
        assert client.post(f"{base}/link", headers=H("min@co.test")).status_code == 403
        new = client.post(f"{base}/link", headers=H("ad@co.test")).json()["approval"]["token"]
        assert new != tok and client.get(f"/api/review/{tok}").status_code == 404
        assert client.get(f"/api/review/{new}").status_code == 200
    finally:
        monkeypatch.delenv("STUDIO_AUTH", raising=False)
    # an old link stops working
    with approvals._lock:
        d = approvals._load(); d[rid]["token_t"] -= 31 * 86400; approvals._save(d)
    assert client.get(f"/api/review/{new}").status_code == 404


def test_the_open_review_api_takes_only_small_requests_and_comments_while_it_waits(client, photos):
    """Anyone could post 200 MB of JSON to the review API with a made-up link, and comment without end at any stage
    (2026-12-11)."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    tok = client.get(f"/api/runs/{run['id']}/approval").json()["approval"]["token"]
    r = client.post("/api/review/made-up/comments", content=b"{" + b" " * (70 << 10) + b"}",
                    headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert client.post(f"/api/review/{tok}/comments", json={"who": "Kim", "text": "hi"}).status_code == 400   # still a draft


def test_a_signed_in_person_is_always_the_one_charged_and_blank_projects_have_a_limit(client, monkeypatch):
    """A maker over their limit could type another name; a blank project code skipped every project limit (2026-12-11)."""
    from app import budget, egress, store
    tok = egress._user.set("min@co.test")
    try:
        j = store.create_job(task_type="image", provider="local", model="x", params={}, inputs={}, est_seconds=1,
                             est_credits=0, est_usd=0, user_name="someone-new", project_code=None)
        assert j["user_name"] == "min@co.test"
    finally:
        egress._user.reset(tok)
    s = {"monthly_usd": 0, "project_usd": 5, "person_usd": 0, "projects": {}}
    assert [k for k, *_ in budget._limits(s, "", "")] == ["project"]


def test_finding_the_product_in_a_scene_goes_through_the_face_rule(monkeypatch, tmp_path):
    """The scene picture was encoded by hand, so a scene with a person went to Claude past the face rule and the
    log listed only the product photo (2026-12-11)."""
    from PIL import Image
    from app import egress, review
    scene, prod = tmp_path / "scene.jpg", tmp_path / "prod.jpg"
    Image.new("RGB", (64, 64), "white").save(scene); Image.new("RGB", (64, 64), "gray").save(prod)
    sent = []
    monkeypatch.setattr(review, "available", lambda: True)
    monkeypatch.setattr(egress, "attach", lambda p: sent.append(str(p)))
    monkeypatch.setattr(review, "_load", lambda: {})
    def stop(*a, **k):
        raise egress.Blocked("stop here")
    monkeypatch.setattr(egress, "claude", stop)
    assert review.locate(scene, prod, "a mug") is None
    assert str(scene) in sent and str(prod) in sent


def test_exports_cant_run_as_formulas_and_sign_in_must_be_named_exactly(monkeypatch):
    """A project code like =HYPERLINK(...) ran when the usage export was opened in Excel; STUDIO_AUTH with a typo turned
    sign-in off without a word (2026-12-11)."""
    import pytest
    from app import auth, recipes
    assert recipes.cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and recipes.cell("@x") == "'@x" and recipes.cell("AB12") == "AB12"
    monkeypatch.setenv("STUDIO_AUTH", "heder")
    with pytest.raises(RuntimeError):
        auth.mode()


def test_voice_and_music_quotes_answer(client):
    """Every voice and music quote failed with a server error: a speech-check line from the video quote had been
    pasted into the audio quote, naming things that don't exist there (found in the code split, 2026-12-11)."""
    r = client.post("/api/audio", json={"kind": "music", "prompt": "calm piano", "duration": 10, "quote": True})
    assert r.status_code == 200 and "usd" in r.json()


def test_a_dropper_is_not_a_drop():
    """A serum shot "the dropper and the label" got the dropped-object warning: the rule took any word starting with
    "drop" (seen in the demo data, 2026-12-11). Only the action words warn."""
    from app import recipes
    drop = lambda t: any("Dropped or tossed" in w for w in recipes.shot_warnings(t))
    assert not drop("Close-up: the dropper and the label, crisp")
    assert not drop("Macro detail: the brush tips, soft light")
    assert not drop("Hero shot: the box centred, the background falling into soft shadow")   # light, not an object
    assert drop("A hand drops the key inside") and drop("The key falls into the tray") and drop("The cup tips over")


def test_offline_demo_stills_cut_the_product_onto_a_set(tmp_path):
    """Offline demo stills pasted the whole product photo, backdrop and all, on a grey card; they now cut the product
    out and stand it on a table, whole and inside the frame (2026-12-11). Synthetic product only."""
    import importlib.util
    from pathlib import Path
    import numpy as np
    from PIL import Image
    from app.providers import mock
    spec = importlib.util.spec_from_file_location("demo_products", Path(__file__).parent.parent / "scripts" / "demo_products.py")
    dp = importlib.util.module_from_spec(spec); spec.loader.exec_module(dp)
    made = dp.make(tmp_path)
    for k, (p, _) in made.items():
        out = tmp_path / f"s_{k}.png"
        mock._studio_scene(str(p), "hero shot: on a table", 4242, 720, 1280, out)
        a = np.asarray(Image.open(out).convert("RGB")).astype(int)
        back = np.array(dp.BACK)
        # none of the photo's backdrop came along, and the top rows are wall, not product
        assert (np.abs(a - back).sum(axis=2) < 6).mean() < 0.01
        assert a[:20].std() < 30


def test_what_every_product_gets_in_its_prompt_names_no_objects():
    """A coffee mug's scenes showed a car in 4 of 6 pictures (paid experiment, 2026-12-11): the default look said
    "polished car paint" and a guard said "no logos on keys, watches, cars or phones", both left from a key box. Words
    in a prompt invite the thing, so what goes to every product names no objects."""
    import re
    from app import lessons, listing
    general = listing.DEFAULT_LOOK + " " + listing.SHORT_LOOK + " " + lessons.guards(None, text="a ceramic coffee mug")
    assert not re.search(r"\b(cars?|keys?|watch(es)?|phones?|wallets?|bags?)\b", general, re.I), general


def test_a_matte_product_is_told_to_stay_matte_and_step_scenes_name_no_examples():
    """Second paid experiment (2026-12-11): no more cars, but a matte teal mug still came out as glossy enamel. The
    metal-finish guard ("never turns matte"), switched on by the gold rim, read as being about the whole mug; and the
    step prompt still named "(a car door, a phone)". A matte product now gets a matte guard, the metal guard is about
    metal parts only, and the step prompt names no examples."""
    import re
    from app import lessons, recipes
    g = lessons.guards(None, text="a matte teal ceramic coffee mug with a thin gold rim")
    assert "Matte surfaces stay matte" in g and "never turns matte" not in g
    # read before a third paid run (2026-12-12): the thin gold rim still switched on "polished metal parts are mirrors
    # ... crisp highlights" beside the matte sentence. A colour laid on as decoration is not a metal part
    assert "mirror" not in g and "highlights" not in g and "Polished" not in g, g
    assert "metal parts" in lessons.guards(None, text="a matte black box with a polished brass clasp")
    assert "metal parts" in lessons.guards(None, text="a leather wallet with a gold clasp")
    assert "Matte surfaces stay matte" not in lessons.guards(None, text="a glossy red lacquer box")
    f = {"product_name": "a matte teal ceramic coffee mug", "product_photo": None, "steps": "Pour in your coffee."}
    p = recipes._scene_prompt("step0", f, {})
    assert not re.search(r"\b(cars?|phones?|doors?)\b", p, re.I), p


PROMPT_PRODUCTS = [
    ("a matte teal ceramic coffee mug with a thin gold rim", "Pour in your coffee.\nHold it by the handle.\nWash it after."),
    ("a glossy red lacquer jewellery box with a brass clasp", "Lift the lid.\nLay a ring inside.\nClose the lid."),
    ("an amber glass serum bottle with a black dropper", "Shake the bottle.\nSqueeze the dropper.\nPress it into your skin."),
    ("a tan leather tote with a brass buckle", "Open the buckle.\nPut your laptop inside.\nCarry it on your shoulder."),
]


def test_every_prompt_the_studio_builds_is_clean_for_any_product():
    """A car in 4 of 6 paid mug pictures, a glossy "matte" mug, a watch in an ad scene: all from shared sentences
    nobody read before paying (2026-12-11). Every prompt builder, for four quite different products, passes the prompt
    checks: nothing named that the person didn't write, no sentence fighting the product, no placeholders."""
    from app import promptlint, recipes
    for name, steps in PROMPT_PRODUCTS:
        f = {"product_name": name, "product_photo": None, "product_card": None, "steps": steps, "look": "",
             "life_headline": "A slower moment.",
             "_shots": [{"text": "Wide shot: it on a table, soft window light", "camera": "Push in"},
                        {"text": "Macro detail: the finish up close", "camera": "Static"},
                        {"text": "Hero shot: it centred and large", "camera": "Pull back"}]}
        own = recipes._own_text(f)
        built = {}
        for k in ("life", "step0", "step1", "step2"):
            built[f"scene {k}"] = recipes._scene_prompt(k, f, {})
            built[f"plain {k}"] = recipes._plain_prompt(k, f, {})
        built["ad scene"] = recipes._ad_scene_prompt("life", f, {})
        # later shots take the first still as their place, and steps may follow a person reference: the sentences
        # that only appear then are checked too ("(outdoors, at a car)" hid in them, 2026-12-11)
        f["_shots"][0]["key"] = "as_placeholder00"
        f["_shots"][0]["approved"] = True
        f["person_ref"] = "as_person0000"
        f["_scenes"] = {"life": "as_person0000"}
        for k in ("step0", "step1"):
            built[f"scene {k} with person"] = recipes._scene_prompt(k, f, {})
        for i, sh in enumerate(f["_shots"]):
            built[f"keyframe {i}"] = recipes._keyframe_prompt(i, f, {})
            built[f"video {i}"] = recipes._video_prompt(sh, f)
        for what, p in built.items():
            assert not promptlint.check(p, own), (name, what, promptlint.check(p, own), p)


def test_an_experiment_shows_its_prompts_free_and_wont_send_one_with_a_problem(client, photos, monkeypatch):
    """The paid experiment could be read first and wasn't (2026-12-11): now it can be previewed for nothing, and it
    refuses to send while a prompt has a problem."""
    from app import regions as _rg; monkeypatch.setattr(_rg, "looks_drawn", lambda p: False)   # (the test photo is a drawing)
    from app import recipes, listing
    run = client.post("/api/templates/amazon_listing/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "a matte teal ceramic mug",
        "steps": "Pour in your coffee.", "generate_scenes": False}}).json()
    rid = wait_until(lambda: (lambda r: r if r["status"] != "running" else None)(client.get(f"/api/runs/{run['id']}").json()))["id"]
    pv = client.post("/api/experiments/preview", json={"rid": rid, "keys": ["life", "step0"]}).json()["prompts"]
    assert len(pv) == 4 and all(p["prompt"] and p["notes"] == [] for p in pv)
    monkeypatch.setattr(listing, "DEFAULT_LOOK", listing.DEFAULT_LOOK + ", polished car paint")
    monkeypatch.setattr(recipes, "LISTING_LOOK", listing.DEFAULT_LOOK, raising=False)
    import app.recipes.amazon as amazon
    monkeypatch.setattr(amazon, "LISTING_LOOK", listing.DEFAULT_LOOK)
    sent = []
    monkeypatch.setitem(recipes.ACT, "images", lambda *a, **k: sent.append(1))
    r = client.post("/api/experiments", json={"rid": rid, "keys": ["life"], "per_arm": 1})
    assert r.status_code == 400 and "car" in r.json()["detail"] and not sent


def test_a_template_wont_pay_for_a_prompt_naming_what_nobody_asked_for(client, photos, monkeypatch):
    """Every paid picture and clip a template or scene action sends goes through the prompt checks first: a shared
    sentence like "polished car paint" stops the run before anything is paid for (2026-12-11)."""
    from app import listing, store
    import app.recipes.amazon as amazon
    import app.recipes.film as film
    bad = listing.DEFAULT_LOOK + ", polished car paint"
    monkeypatch.setattr(amazon, "LISTING_LOOK", bad)
    monkeypatch.setattr(film, "LISTING_LOOK", bad)
    before = len([j for j in store.list_jobs(500) if j["task_type"] == "image_gen"])
    run = client.post("/api/templates/storyboard_film/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "a matte teal ceramic mug",
        "shots": "Wide shot: the mug on a table // Push in\nHero shot: the mug centred // Pull back"}}).json()
    r = wait_until(lambda: (lambda x: x if x["status"] != "running" else None)(client.get(f"/api/runs/{run['id']}").json()))
    assert r["status"] == "failed" and "Nothing was sent" in (r.get("error") or "") and "car" in r["error"]
    assert len([j for j in store.list_jobs(500) if j["task_type"] == "image_gen"]) == before


def test_the_prompt_gate_doesnt_refuse_what_the_person_chose(monkeypatch):
    """Code review 3 (2026-12-11): the new prompt gate refused legitimate work. A "refined" people style wrote "a slim
    watch, no chunky jewellery" into every prompt; a matte mug on a "glossy marble counter" (the person's own shot)
    and a "no people" look clashed with studio sentences; product-card parts like a "phone pocket" were not counted
    as the person's words. Contradictions are judged on the product only; the card, the kit and its people sentence
    count as the person's own; studio sentences name no objects."""
    from app import listing, promptlint, recipes
    assert not promptlint.strays(listing.people_prompt({"people_style": "refined"}), "a mug")
    own, product = "a matte black mug. Wide shot: the mug on a glossy marble counter. Look: empty room, no people", "a matte black mug"
    assert promptlint.check("The mug on a glossy marble counter. Hands keep five fingers.", own, product=product) == []
    assert promptlint.check("The mug, high-gloss lacquered finish.", own, product=product)       # the product itself
    f = {"product_name": "a canvas tote", "product_card": None, "steps": "Fill it.", "_shots": []}
    monkeypatch.setattr(recipes.products, "get", lambda pid: {"name": "Tote", "colours": [{"part": "phone pocket lining"}]})
    assert "phone" in recipes._own_text({**f, "product_card": "pc_1"})


def test_object_words_match_whole_words_only():
    """"car" passed because the person had written "Carry it", "cup" because of "cupboard", "tea" because of "Teal"
    (code review 3, 2026-12-11): words are matched whole, with their plurals."""
    from app import promptlint
    own = "Teal mug, morning light. Carry it to the cupboard. Wide shot."
    got = promptlint.strays("polished car paint, a cup of tea, shoes, a gold ring", own)
    assert {"car paint", "cup", "tea", "shoes", "ring"} <= set(got), got
    assert promptlint.strays("two mugs on a table", "a teal mug") == []


def test_a_batch_is_checked_before_anything_in_it_is_paid(client, photos, monkeypatch):
    """A refusal at the second scene came after the first was paid, and a paid clip was never joined to its shot
    (code review 3, 2026-12-11). A batch's prompts are all checked before the first is sent; the gate reads the run as
    it is when the prompt goes out; free camera moves are never refused."""
    from app import recipes, store
    import app.recipes.amazon as amazon
    real = amazon._scene_prompt
    monkeypatch.setattr(amazon, "_scene_prompt", lambda k, f, b: real(k, f, b) + (" A polished car outside." if k == "step1" else ""))
    before = len([j for j in store.list_jobs(500) if j["task_type"] == "image_gen"])
    run = client.post("/api/templates/amazon_listing/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "a matte teal ceramic mug", "generate_scenes": True,
        "steps": "Pour in your coffee.\nHold it by the handle.", "life_headline": "A slower morning."}}).json()
    r = wait_until(lambda: (lambda x: x if x["status"] != "running" else None)(client.get(f"/api/runs/{run['id']}").json()))
    assert r["status"] == "failed" and "Nothing was sent" in (r.get("error") or "")
    assert len([j for j in store.list_jobs(500) if j["task_type"] == "image_gen"]) == before      # not even the first
    tok = recipes.RUN.set(run["id"])
    try:
        assert recipes.problems("A polished car outside.")
        rr = recipes.get_run(run["id"]); rr["fields"]["look"] = "a vintage car showroom"; recipes._save(rr)
        assert not recipes.problems("A polished car outside.")              # read when the prompt goes out
        called = []
        wrapped = recipes.core._checked("generate", lambda p, **k: called.append(p))
        wrapped("A polished bicycle.", provider="still")                    # free: never refused
        assert called
    finally:
        recipes.RUN.reset(tok)


def test_an_experiment_on_another_kind_of_run_is_a_plain_refusal(client):
    """Previewing an experiment on a run that isn't a listing answered with a server error (code review 3)."""
    from app import recipes
    run = {"id": "run_notlisting", "created_at": recipes.now(), "updated_at": recipes.now(), "recipe": "social_3cut",
           "status": "done", "fields": {}, "steps": [], "outputs": [], "error": None, "project_code": None}
    recipes._save(run)
    assert client.post("/api/experiments/preview", json={"rid": "run_notlisting", "keys": ["life"]}).status_code == 400


def test_a_client_on_a_phone_sees_the_pictures_and_can_comment(client):
    """On a phone the fixed bar took a third of the screen, the change box cut its own hint, taps were 14-28 px, inputs
    under 16 px made an iPhone zoom, and the name a comment needs sat out of sight at the bottom (2026-12-11)."""
    import pathlib
    html = (pathlib.Path(__file__).resolve().parents[1] / "static" / "review.html").read_text()
    phone = html[html.index("@media (max-width:600px)"):]
    assert ".bar{position:static" in phone and "font-size:16px" in phone and "min-height:44px" in phone
    assert html.index('id="who"') < html.index('id="grid"')            # the name comes before the pictures


def test_a_products_name_becomes_rules_for_the_picture():
    """Runs without a product card relied on the name alone, and a "matte teal mug with a thin gold rim" came out
    glossy (2026-12-11). The name's finish and part colours become plain rules in every picture and clip prompt."""
    from app import products, recipes
    r = products.from_name("a matte teal ceramic coffee mug with a thin gold rim")
    assert "matte" in r and "Gold only on the rim" in r
    assert "The dropper is black" in products.from_name("an amber glass serum bottle with a black dropper")
    assert products.from_name("plain box") == ""
    f = {"product_name": "a matte teal ceramic coffee mug with a thin gold rim", "product_photo": None, "product_card": None,
         "steps": "Pour in.", "look": "", "_shots": [{"text": "Wide shot: on a table", "camera": "Push in"}]}
    for p in (recipes._scene_prompt("life", f, {}), recipes._keyframe_prompt(0, f, {}), recipes._video_prompt(f["_shots"][0], f),
              recipes._ad_scene_prompt("life", f, {})):
        assert "Gold only on the rim" in p and "surface is matte" in p
    card = {"facts": ["Lid: closes flush"], "colours": []}
    assert "surface is matte" in products.facts_for(card, "a matte black box")       # the card says nothing of finish


def test_a_scene_that_fails_its_check_is_made_once_more_when_the_kit_says_so(client, photos, monkeypatch):
    """Delivered pictures should all be right, not 4 of 6 (paid mug experiment, 2026-12-11). With the brand kit's
    "make it again once" on, a remade scene that fails its check is made once more and only a passing one goes in;
    never more than one retry."""
    from app import recipes, store
    run = client.post("/api/templates/amazon_listing/run", json={"fields": {
        "product_photo": photos["product"]["id"], "product_name": "a matte teal ceramic mug", "generate_scenes": False,
        "steps": "Pour in your coffee."}}).json()
    rid = wait_until(lambda: (lambda r: r if r["status"] != "running" else None)(client.get(f"/api/runs/{run['id']}").json()))["id"]
    monkeypatch.setitem(recipes.ACT, "brand", lambda kit=None: ({"auto_review": True, "auto_retry": True}, None))
    seen = []

    def review(run, key, aid):            # only this run's pictures: other tests' background work may call it too
        if run["id"] != rid:
            return None
        seen.append(aid)
        return {"verdict": "fail", "summary": "glossy, not matte"} if len(seen) == 1 else {"verdict": "pass"}
    monkeypatch.setattr(recipes, "_auto_review", review)
    import json
    made_assets = []

    async def fake_images(prompt, **k):      # paid pictures stand in as finished at once: the retry logic is the subject
        j = store.create_job(task_type="image_gen", provider="mock", model="mock-1", params={"prompt": prompt}, inputs={},
                             est_seconds=1, est_credits=7, est_usd=0.07)
        aid = photos["scene"]["id"] if not made_assets else photos["product"]["id"]
        made_assets.append(aid)
        store.update_job(j["id"], status="succeeded", inputs=json.dumps({"result_asset": {"id": aid}}))
        return store.get_job(j["id"])
    monkeypatch.setitem(recipes.ACT, "images", fake_images)
    old = {j["id"] for j in store.list_jobs(500) if j["task_type"] == "image_gen"}
    assert client.post(f"/api/runs/{rid}/scenes/life", json={"count": 1}).status_code == 200
    try:
        f = wait_until(lambda: (lambda x: x if not (x.get("_busy") or {}).get("life") and (x.get("_scenes") or {}).get("life") else None)(
            recipes.get_run(rid)["fields"]), timeout=180)
    except AssertionError:
        r = recipes.get_run(rid)
        raise AssertionError(f"error={r.get('error')!r} busy={r['fields'].get('_busy')} takes={r['fields'].get('_takes')} seen={seen}")
    new = {j["inputs"]["result_asset"]["id"] for j in store.list_jobs(500) if j["task_type"] == "image_gen" and j["id"] not in old}
    assert len(new) == 2                                                  # the first try and one retry
    failed = (f.get("_takes") or {}).get("life", {}).get("assets") or []
    assert len(failed) == 1 and failed[0] in new                          # the failed one waits under Pick
    assert f["_scenes"]["life"] in new and f["_scenes"]["life"] != failed[0]   # the passing retry is in use


def _instant_images(monkeypatch, photos):
    """Paid pictures stand in as finished at once (the retry logic is what these tests check)."""
    import json
    from app import recipes, store
    made = []

    async def fake(prompt, **k):
        j = store.create_job(task_type="image_gen", provider="mock", model="mock-1", params={"prompt": prompt}, inputs={},
                             est_seconds=1, est_credits=7, est_usd=0.07)
        aid = [photos["scene"]["id"], photos["product"]["id"]][len(made) % 2]
        made.append(aid)
        store.update_job(j["id"], status="succeeded", inputs=json.dumps({"result_asset": {"id": aid}}))
        return store.get_job(j["id"])
    monkeypatch.setitem(recipes.ACT, "images", fake)
    return made


def test_storyboard_stills_and_ad_versions_that_fail_their_check_are_made_once_more(client, photos, monkeypatch):
    """The "make it once more" setting reaches storyboard stills and ad versions too: when every new one fails its
    check, one more is made; never more than once (2026-12-11)."""
    from app import recipes
    f = {"product_photo": photos["product"]["id"], "product_name": "a matte teal ceramic mug",
         "shots": "Wide shot: the mug on a table // Push in\nHero shot: the mug centred // Pull back"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    made = _instant_images(monkeypatch, photos)
    monkeypatch.setitem(recipes.ACT, "brand", lambda kit=None: ({"auto_review": True, "auto_retry": True}, None))
    calls = []

    def review(fl, i, aid):
        if aid not in made:                  # only the pictures this test made
            return None
        calls.append(aid)
        return {"verdict": "fail" if len(calls) == 1 else "pass", "summary": "x"}
    monkeypatch.setattr(recipes, "_review_keyframe", review)
    assert client.post(f"/api/runs/{rid}/shots/1/keyframes", json={"count": 1}).status_code == 200
    try:
        sh = wait_until(lambda: (lambda x: x if not (x["fields"].get("_kbusy") or {}).get("1") and len(made) >= 2 else None)(
            recipes.get_run(rid)), timeout=60)["fields"]["_shots"][1]
    except AssertionError:
        r = recipes.get_run(rid)
        raise AssertionError(f"made={made} calls={calls} kbusy={r['fields'].get('_kbusy')} err={r.get('error')!r} takes={r['fields']['_shots'][1].get('takes')}")
    assert len(made) == 2 and len(calls) == 2                       # one try, one retry, no more
    assert set(made) <= set(sh["takes"])                           # both kept for the person to pick


def test_one_stuck_or_orphaned_job_does_not_stop_the_others_finishing(client, photos, monkeypatch):
    """Jobs were checked one after another: a running job whose service had gone raised on every tick, so every job
    behind it stayed "running" for good, and one hung service call held up the rest (2026-12-11)."""
    import asyncio, time
    from app import store, worker
    from app.providers import PROVIDERS
    from app.providers.base import PollResult

    class Hangs:
        async def poll(self, task_id):
            await asyncio.sleep(3600)
            return PollResult(status="running", progress=0)
    monkeypatch.setitem(PROVIDERS, "hangs", Hangs())
    monkeypatch.setattr(worker, "POLL_TIMEOUT", 1, raising=False)
    def running(provider):
        j = store.create_job(task_type="text_to_image", provider=provider, model="x", params={"prompt": "a mug"},
                             inputs={}, est_seconds=0, est_credits=0, est_usd=0, project_code=None)
        store.update_job(j["id"], status="running", provider_task_id="t1")
        return j["id"]
    gone, hung = running("no_such_service"), running("hangs")
    r = client.post("/api/images", json={"prompt": "a mug on a table", "refs": [{"asset": photos["product"]["id"], "tag": "product"}],
                                          "aspect": "1:1", "provider": "mock"})
    assert r.status_code == 200, r.text
    jid = r.json()["id"] if "id" in r.json() else r.json()[0]["id"]
    end = time.time() + 60
    while time.time() < end and store.get_job(jid)["status"] in ("queued", "running"):
        time.sleep(0.5)
    assert store.get_job(jid)["status"] == "succeeded"
    assert store.get_job(gone)["status"] == "failed" and "no longer set up" in store.get_job(gone)["error"]
    store.update_job(hung, status="failed", error="test over")


def test_a_value_the_runner_holds_keeps_its_later_changes_across_saves(client):
    """The listing filled a dict it had put in its fields (the generated scenes) after a step had been saved; each save
    replaced every value with the stored copy, so the scenes went into an orphan and were never saved: the Pictures
    panel said none and editing the Lifestyle words failed (2026-12-11)."""
    from app import recipes
    run = {"id": "run_hold1", "created_at": recipes.now(), "updated_at": recipes.now(), "recipe": "amazon_listing",
           "status": "running", "fields": {"n": 1}, "steps": [], "outputs": [], "error": None, "project_code": None}
    recipes._save(run)
    ctx = recipes.Ctx(run)
    f = ctx.run["fields"]
    scenes = {"life": None}
    f["_scenes"] = scenes
    s = ctx.step("Make the scenes")                               # saved here, before the scenes are made
    ctx.add_job(s, {"id": "job_x"})                               # saved again while the scenes are unchanged
    scenes["life"] = "as_made1"                                   # filled in later, through the held reference
    ctx.save()
    ctx.done(s)
    assert recipes.get_run("run_hold1")["fields"]["_scenes"] == {"life": "as_made1"}


def test_a_korean_headline_with_an_english_line_is_drawn_in_a_korean_font(tmp_path):
    """The font was picked by the text's main language: a Korean headline over an English sub line and button was
    "English", so the Hangul drew as empty boxes (2026-12-11). Any Hangul needs a Korean font; one is bundled, so
    it no longer depends on the computer (Linux used a Chinese face for Korean)."""
    from PIL import Image, ImageDraw
    from app import listing, social, voice
    prod = tmp_path / "p.png"
    im = Image.new("RGB", (600, 600), (246, 246, 244))
    ImageDraw.Draw(im).rectangle((220, 180, 380, 420), fill=(30, 110, 110))
    im.save(prod)
    st = listing.Style({}, None, {})
    head, sub, cta = "매일 아침, 열 방울", "Vitamin C serum with a glass dropper, for every skin type", "Shop now"
    _, checks = social.compose("feed_4x5", None, prod, st, head, sub, cta, "")
    assert all(voice.covers(st.faces[k], head + sub + cta) for k in ("serif", "text")), st.faces
    assert not any("boxes" in c["text"] for c in checks)
    assert voice.caption_font("아침 Coffee and more English words here", None)[0] == voice.KO_FONT
    assert voice.KO_FONT.exists() and voice.covers(voice.KO_FONT, "가나다라 ABC 123")


def test_new_images_refuses_a_starters_blank_before_anything_is_sent(client):
    """New images had no prompt check outside a template, and a starter chip's "[product]" or "[HEADLINE]" went to a
    paid model as written (2026-12-11). The blank is caught first; a filled-in prompt goes through."""
    from app import store
    before = len(store.list_jobs(500))
    r = client.post("/api/images", json={"prompt": "Packshot of [product] on a seamless soft grey backdrop", "count": 1, "provider": "mock"})
    assert r.status_code == 400 and "[product]" in r.json()["detail"] and "Nothing was sent" in r.json()["detail"]
    r = client.post("/api/images", json={"prompt": 'Minimal poster with the headline "[HEADLINE]"', "count": 1, "provider": "mock"})
    assert r.status_code == 400
    assert len(store.list_jobs(500)) == before
    ok = client.post("/api/images", json={"prompt": "Packshot of a teal mug on a seamless soft grey backdrop", "count": 1, "provider": "mock"})
    assert ok.status_code == 200, ok.text


def test_vary_and_upscale_show_their_price_and_vary_keeps_the_product_reference(client, photos):
    """Vary and Upscale spent credits on one click with no price, and Vary dropped the product reference while adding
    the board's look a second time (2026-12-11). Both can be quoted without starting anything; an image remembers the
    person's own prompt and references, so Vary can send them again."""
    import time
    from app import store
    r = client.post("/api/images", json={"prompt": "A teal mug on a stone counter", "count": 1, "provider": "mock",
                                          "refs": [{"asset": photos["product"]["id"], "tag": "product"}]})
    assert r.status_code == 200, r.text
    jid = r.json()[0]["id"] if isinstance(r.json(), list) else r.json()["id"]
    end = time.time() + 60
    while time.time() < end and store.get_job(jid)["status"] in ("queued", "running"):
        time.sleep(0.3)
    j = store.get_job(jid)
    assert j["params"]["user_prompt"] == "A teal mug on a stone counter"
    assert j["params"]["user_refs"] == [{"asset": photos["product"]["id"], "tag": "product", "person": False}]
    before = len(store.list_jobs(500))
    q = client.post(f"/api/jobs/{jid}/upscale", json={"scale": 2, "quote": True})
    assert q.status_code == 200 and "credits" in q.json()
    v = client.post("/api/images", json={"prompt": j["params"]["user_prompt"], "count": 4, "provider": "mock", "quote": True,
                                          "refs": [{"asset": j["inputs"]["result_asset"]["id"], "tag": "base"}] + j["params"]["user_refs"]})
    assert v.status_code == 200 and "credits" in v.json()
    assert len(store.list_jobs(500)) == before                     # quotes start nothing
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    assert "priceImgActions(j)" in js and "j.params.user_refs" in js


def test_a_project_budget_holds_however_the_code_is_typed(client):
    """"spring-26", "SPRING-26 " and "SPRING 26" were three projects, so typing a code differently skipped its budget
    (2026-12-11). Codes have one spelling wherever jobs, runs and budgets meet."""
    from app import budget, store
    try:
        assert client.put("/api/budget", json={"projects": {"spring-26": 1.0}, "person_usd": 0}).status_code == 200
        assert "SPRING-26" in budget.settings()["projects"]
        store.add_usage({"id": "j_sp", "provider": "runway", "model": "gen4", "task_type": "image_to_video",
                         "project_code": "SPRING-26", "user_name": "Min", "est_seconds": 5}, 99, 0.99, "succeeded")
        for typed in ("SPRING-26", "spring-26", "SPRING-26 ", "SPRING 26", " spring_26"):
            try:
                budget.check(0.05, typed, "Min")
                raise AssertionError(f"{typed!r} slipped past the project budget")
            except budget.OverBudget:
                pass
        j = store.create_job(task_type="image_gen", provider="mock", model="x", params={}, inputs={}, est_seconds=0,
                             est_credits=0, est_usd=0, project_code=" spring 26")
        assert j["project_code"] == "SPRING-26"
    finally:
        client.put("/api/budget", json={"projects": {}, "monthly_usd": 0, "project_usd": 0, "person_usd": 0})


def test_an_expired_or_replaced_review_link_shows_a_page_not_json(client, photos):
    """A client opening an old link saw raw JSON in English (2026-12-11): it now gets a short page in Korean and
    English saying to ask the agency for a new link (410 when expired, 404 when unknown or replaced)."""
    from app import approvals
    r = client.get("/review/notarealtoken")
    assert r.status_code == 404 and r.headers["content-type"].startswith("text/html")
    assert "새 링크" in r.text and "new link" in r.text and "{" not in r.text.split("<body>")[1]
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    tok = client.get(f"/api/runs/{run['id']}/approval").json()["approval"]["token"]
    assert client.get(f"/review/{tok}").status_code == 200
    data = approvals._load()
    data[run["id"]]["token_t"] = 1.0                               # issued long ago
    approvals._save(data)
    r = client.get(f"/review/{tok}")
    assert r.status_code == 410 and "만료" in r.text
    client.cookies.clear()


def test_only_the_client_link_decides_for_the_client_and_open_comments_are_not_passed_over(client, photos):
    """Inside the studio anyone could pick "Client" and approve, and the history looked like a real client approval; a
    set went back to review unchanged after the client asked for changes, and the art director passed it with the
    client's comments still open (2026-12-11)."""
    run = _listing(client, photos)
    rid = run["id"]
    token = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda action, role, note="", **kw: client.post(f"/api/runs/{rid}/approval",
                                                         json={"action": action, "who": "Kim", "role": role, "note": note, **kw})
    step("submit", "maker"); step("ad_approve", "ad")
    # the client asks for changes through the link, with a pinned comment
    slot = client.get(f"/api/review/{token}").json()["outputs"][0]["slot"]
    client.post(f"/api/review/{token}/comments", json={"who": "Client Park", "text": "The label is blurry", "slot": slot})
    client.post(f"/api/review/{token}", json={"action": "request_changes", "who": "Client Park", "note": "Move the headline up"})
    # nothing changed and the comments are open: it can't go back for review as it is
    r = step("submit", "maker")
    assert r.status_code == 400 and "Nothing changed" in r.json()["detail"]
    ap = client.get(f"/api/runs/{rid}/approval").json()["approval"]
    for c in [c for c in ap["comments"] if c["role"] == "client"][:1]:              # one answered, one still open
        client.post(f"/api/runs/{rid}/approval/comments/{c['id']}/resolve", json={"who": "Kim"})
    assert step("submit", "maker").status_code == 400
    for c in client.get(f"/api/runs/{rid}/approval").json()["approval"]["comments"]:
        client.post(f"/api/runs/{rid}/approval/comments/{c['id']}/resolve", json={"who": "Kim"})
    assert step("submit", "maker").status_code == 200
    # the client comments again while the art director reviews: passing on needs saying so
    assert step("ad_approve", "ad").status_code == 200
    client.post(f"/api/review/{token}/comments", json={"who": "Client Park", "text": "Warmer light?"})
    # nobody in the studio decides or comments as the client
    assert step("client_approve", "client").status_code == 400
    assert step("client_approve", "ad").status_code == 400
    assert client.post(f"/api/runs/{rid}/approval/comments", json={"who": "Kim", "role": "client", "text": "Looks good"}).status_code == 400
    # an approval by email is recorded by the art director, with how and when, and with the open comment acknowledged
    assert step("client_recorded", "maker", note="Email from Park, 12/11").status_code == 400
    assert step("client_recorded", "ad").status_code == 400                                       # no note
    r = step("client_recorded", "ad", note="Email from Park, 12/11")
    assert r.status_code == 400 and "still open" in r.json()["detail"]
    ap = step("client_recorded", "ad", note="Email from Park, 12/11", confirm_open=True).json()["approval"]
    assert ap["stage"] == "approved" and ap["approved"]["by"].startswith("recorded by Kim")
    assert ap["history"][-1]["action"] == "client_recorded" and ap["history"][-1]["via"] == "recorded in the studio"


def test_a_new_background_reaches_every_version_and_removing_b_keeps_the_languages(client, photos):
    """Changing the background rebuilt A and B but left each language version (and the reel) on the old photo, and
    "Remove version B" deleted every language's words too (2026-12-11)."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"], make_reel=True)
    rid = run["id"]
    client.post(f"/api/runs/{rid}/social", json={"version": "b", "changes": {"ad_headline": "Stop relay theft tonight."}})
    r = client.put(f"/api/runs/{rid}/social/lang/ko", json={"ad_headline": "차 키를 안전하게", "ad_sub": "두 겹의 차폐"})
    assert r.status_code == 200, r.text
    key = lambda o: o.get("slot") or ("reel" if o.get("reel") else o["label"])
    before = {key(o): o.get("asset") for o in client.get(f"/api/runs/{rid}").json()["outputs"]}
    assert "feed_1x1_ko" in before and "reel" in before
    after = {key(o): o.get("asset") for o in client.post(f"/api/runs/{rid}/social", json={"version": "a", "scene": ""}).json()["outputs"]}
    for slot in ("feed_1x1", "feed_1x1_b", "feed_1x1_ko", "story_9x16_ko", "reel"):
        assert after[slot] != before[slot], slot                       # rebuilt on the new background
    r = client.delete(f"/api/runs/{rid}/social/b").json()
    assert "ko" in r["fields"]["_variants"] and "b" not in r["fields"]["_variants"]
    assert any(o.get("slot") == "feed_1x1_ko" for o in r["outputs"]) and not any((o.get("slot") or "").endswith("_b") for o in r["outputs"])


def test_the_social_ad_set_finds_the_product_locally_before_asking_claude(client, photos):
    """The ad set asked only Claude where the product was: without Claude every ad showed the photo as a small boxed
    picture, and with it each lookup cost money nobody had agreed to (2026-12-11). The free local finder goes first;
    Claude is asked only when the brand kit's automatic checks are on."""
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(3)
    label = Image.fromarray((rng.random((60, 50, 3)) * 255).astype(np.uint8)).resize((300, 360), Image.NEAREST)
    prod = Image.new("RGB", (600, 600), (248, 248, 246))
    prod.paste(label, (150, 120))                                    # a printed product with plenty of marks
    scene = Image.new("RGB", (1024, 1024), (200, 180, 150))
    scene.paste(label.resize((200, 240), Image.NEAREST), (520, 430))   # the same product, smaller, in a room
    up = lambda im, n: client.post("/api/assets", files={"file": (n, _png_bytes(im), "image/png")}).json()["id"]
    run = _social(client, photos, product_photo=up(prod, "p.png"), scene_photo=up(scene, "s.png"))
    assert run["status"] == "done", run.get("error")
    assert run["fields"]["_box"], "the local finder should have found the product in the scene"
    from app.recipes import ads
    import pathlib
    src = pathlib.Path(ads.__file__).read_text()
    assert src.count("recipes._auto_claude()") >= 3                     # every Claude lookup in ads needs consent


def _png_bytes(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def test_older_work_can_be_paged_into_the_library_and_every_project_is_listed(client):
    """The library, the canvas picker and the 3D background picker saw only the newest 50 jobs: older work and its
    projects vanished (2026-12-11). Older jobs come page by page, and the project filter lists every code."""
    from app import store
    made = [store.create_job(task_type="image_gen", provider="mock", model="x", params={"prompt": f"p{i}"}, inputs={},
                             est_seconds=0, est_credits=0, est_usd=0, project_code=("OLDPROJ" if i == 0 else None))["id"]
            for i in range(60)]
    newest = client.get("/api/jobs").json()
    assert len(newest) == 50 and made[0] not in {j["id"] for j in newest}
    older = client.get(f"/api/jobs?limit=60&before={newest[-1]['id']}").json()
    ids = [j["id"] for j in newest + older]
    assert made[0] in ids and len(ids) == len(set(ids))                      # nothing twice, nothing skipped
    assert "OLDPROJ" in client.get("/api/projects").json()
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    assert "openLibraryItem(" in js and 'tabindex="0" role="button"' in js and "lib-older" in js


def test_the_download_carries_the_sign_off_record_and_says_draft_until_approved(client, photos):
    """The ZIP was the same at any stage and carried no record of who approved what (2026-12-11). A set not yet
    approved downloads as DRAFT, and every download holds sign-off.txt with the history and comments."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    z = client.get(f"/api/runs/{rid}/zip")
    assert "DRAFT_" in z.headers["content-disposition"]
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    rec = zf.read("sign-off.txt").decode()
    assert "NOT APPROVED" in rec and "Comments:" in rec
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda a, r: client.post(f"/api/runs/{rid}/approval", json={"action": a, "who": "Kim", "role": r})
    step("submit", "maker"); step("ad_approve", "ad")
    client.post(f"/api/review/{tok}", json={"action": "client_approve", "who": "Client Park"})
    client.cookies.clear()
    z = client.get(f"/api/runs/{rid}/zip")
    assert "DRAFT_" not in z.headers["content-disposition"]
    rec = zipfile.ZipFile(io.BytesIO(z.content)).read("sign-off.txt").decode()
    assert "Approved" in rec and "Client Park" in rec and "through the client's link" in rec and "passed it to the client" in rec


def test_the_reel_is_kept_once_downloads_and_ends_on_the_product(client, photos, tmp_path):
    """The social reel ended on a nearly blank card with a small grey "Shop now", put its headline in the Reels button
    zone, was kept twice when the run saved, and was missing from "Download all" (2026-12-11)."""
    import numpy as np
    from PIL import Image
    from app import listing
    run = _social(client, photos, scene_photo=photos["scene"]["id"], make_reel=True)
    reels = [o for o in run["outputs"] if o.get("reel")]
    assert len(reels) == 1 and reels[0]["slot"] == "reel"
    names = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{run['id']}/zip").content)).namelist()
    assert any(n.endswith("_reel.mp4") for n in names)
    st = listing.Style({}, None, {})
    st.start("Shop now Aurum")
    from app import assets as _assets
    import pathlib
    card = np.asarray(listing.end_card_image(st, (1080, 1920), "Shop now", pathlib.Path(_assets.get(photos["product"]["id"])["path"]), "Aurum", True))
    paper = np.array(st.paper)
    assert (np.abs(card.astype(int) - paper).sum(-1) > 30).mean() > 0.05      # the product, the name and the button
    ov = tmp_path / "ov.png"
    listing._caption_overlay(st, (1080, 1920), "Ten drops every morning", "Vitamin C", ov)
    a = np.asarray(Image.open(ov))[..., 3]
    assert a[int(1920 * 0.8):].max() == 0 and a[:int(1920 * 0.78)].max() > 0      # the band clears the button zone


def test_the_offline_demo_answers_a_typed_prompt_with_a_set_not_colour_bars(client):
    """The offline demo answered a typed prompt with TV colour bars (the first thing a pitch audience sees), and
    takes without a take number came out identical (2026-12-11). It draws a calm set with the prompt's object in the
    prompt's colour, different per picture."""
    import time
    import numpy as np
    from PIL import Image
    from app import assets, store
    r = client.post("/api/images", json={"prompt": "A teal mug on a wooden table", "count": 2, "provider": "mock"})
    assert r.status_code == 200, r.text
    first = r.json()
    ids = [j["id"] for j in store.list_jobs(50) if j.get("group_id") and j.get("group_id") == first.get("group_id")]
    assert len(ids) == 2
    end = time.time() + 60
    while time.time() < end and any(store.get_job(i)["status"] in ("queued", "running") for i in ids):
        time.sleep(0.3)
    pics = [np.asarray(Image.open(assets.get(store.get_job(i)["inputs"]["result_asset"]["id"])["path"]).convert("RGB")).astype(int) for i in ids]
    teal = np.array([20, 120, 118])
    for p in pics:
        near = (np.abs(p - teal).sum(-1) < 90).mean()
        assert near > 0.01                                          # the object is there, in the prompt's colour
        assert len(np.unique(p[5, ::8] // 32, axis=0)) < 6           # no rainbow of test-card stripes along the top
    assert not np.array_equal(pics[0], pics[1])


def test_claude_checks_count_as_spending_and_stop_at_a_budget(client, monkeypatch):
    """Claude checks (picture check about $0.08, set check $0.12, finding the product $0.02) never reached Spend or the
    budgets, so a budget could be passed with them and the spend panel undercounted (2026-12-11)."""
    from app import budget, egress, store
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    try:
        client.put("/api/budget", json={"monthly_usd": 0, "projects": {}, "person_usd": 0, "project_usd": 0})
        before = len([r for r in store.usage_rows() if r["provider"] == "claude"])
        egress.claude("picture check", usd=0.08)
        rows = [r for r in store.usage_rows() if r["provider"] == "claude"]
        assert len(rows) == before + 1 and abs(rows[0]["cost_usd"] - 0.08) < 1e-9
        spent = sum(r["cost_usd"] or 0 for r in store.usage_rows())
        client.put("/api/budget", json={"monthly_usd": spent + 0.05})   # room for less than one more check
        try:
            egress.claude("picture check", usd=0.08)
            raise AssertionError("a Claude check past the budget should be stopped")
        except egress.Blocked as e:
            assert "budget" in str(e).lower()
        assert len([r for r in store.usage_rows() if r["provider"] == "claude"]) == before + 1
        log = client.get("/api/egress").json()["log"]
        assert log[0]["service"] == "claude" and log[0]["blocked"]
    finally:
        client.put("/api/budget", json={"monthly_usd": 0, "projects": {}, "person_usd": 0, "project_usd": 0})


def test_a_pasted_korean_script_becomes_several_timed_captions(client):
    """"Captions from a script" took one line (a pasted script lost its line breaks) and split only on full stops, so
    Korean ad copy without them became one caption for the whole video (2026-12-11)."""
    text = "느린 아침\n얇은 금색 테두리\n손에 쥐는 순간 따뜻함이 오래 가는 무광 청록 세라믹 머그를 만나 보세요"
    caps = client.post("/api/timeline-captions", json={"text": text, "seconds": 12}).json()
    assert len(caps) >= 4 and caps[0]["text"] == "느린 아침" and caps[1]["text"] == "얇은 금색 테두리"
    assert all(c["end"] > c["start"] for c in caps) and caps[-1]["end"] <= 12.3
    assert all(a["end"] <= b["start"] + 0.01 for a, b in zip(caps, caps[1:]))
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "timeline.js").read_text()
    body = js[js.index("$('tlCapScript')"):js.index("$('tlCapScript')") + 600]
    assert "prompt(" not in body and "scriptBox()" in body


def test_ad_backgrounds_offer_this_products_keyframes_and_library_pictures(client, photos, monkeypatch):
    """Ads never offered storyboard keyframes or pictures from New images, so a studio full of pictures showed "No
    checked scenes yet" (2026-12-12). Keyframes and library pictures are offered now, tagged with where they came from
    and their check; another product's keyframe is folded away as "other", never offered as this product's."""
    import time
    from app import store
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: False)
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Hero shot: the closed box on a console // Push in", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    key = run["fields"]["_shots"][0]["key"]
    assert key
    r = client.post("/api/images", json={"prompt": "The grey key box on a walnut shelf", "count": 1, "provider": "mock",
                                         "refs": [{"asset": photos["product"]["id"]}]})
    assert r.status_code == 200, r.text
    end = time.time() + 60
    while time.time() < end and store.get_job(r.json()["id"])["status"] in ("queued", "running"):
        time.sleep(0.3)
    lib = store.get_job(r.json()["id"])["inputs"]["result_asset"]["id"]
    mine = client.get("/api/scenes", params={"product": photos["product"]["id"], "name": "grey key box"}).json()
    by = {x["asset"]: x for x in mine}
    assert by[key]["source"] == "Storyboard" and by[key]["match"] == "same"
    assert by[lib]["source"] == "New images" and by[lib]["match"] == "same"
    other = client.get("/api/scenes", params={"product": photos["scene"]["id"], "name": "teal mug"}).json()
    assert {x["asset"]: x["match"] for x in other}[key] == "other"               # Y's ads: X's keyframe is folded away
    assert [x["match"] for x in other] == sorted((x["match"] for x in other), key={"same": 0, "unknown": 1, "other": 2}.get)


def test_library_titles_say_product_template_and_shot_and_search_finds_old_work(client, photos, monkeypatch):
    """Library tiles showed the raw model prompt ("The opening frame of a film shot, one single photograph…") for
    every storyboard still, and there was no search (2026-12-12). Each job gets a title a person reads, and the
    library is searched on the server, older work and Korean words included."""
    import time
    from app import store
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: False)
    f = {"product_photo": photos["product"]["id"], "product_name": "a grey key box", "project_code": "LIB-T",
         "shots": "Hero shot: the closed box on a console // Push in", "shot_seconds": "4"}
    run = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])
    key = run["fields"]["_shots"][0]["key"]
    jobs = client.get("/api/jobs", params={"limit": 200}).json()
    still = next(j for j in jobs if (j["inputs"].get("result_asset") or {}).get("id") == key)
    assert still["title"] == "grey key box · Storyboard · Shot 1" and still["run"] == run["id"]
    # sent for sign-off, it keeps the name the template gave it (it read "… · Shot 1 · Sign-off · Picture 1")
    assert client.post("/api/review-set", json={"jobs": [still["id"]], "title": still["title"]}).status_code == 200
    again = next(j for j in client.get("/api/jobs", params={"limit": 200}).json() if j["id"] == still["id"])
    assert again["title"] == "grey key box · Storyboard · Shot 1"
    ids = []
    for prompt in ("머그 컵을 원목 선반 위에", "A walnut shelf with a lamp"):
        r = client.post("/api/images", json={"prompt": prompt, "count": 1, "provider": "mock", "project_code": "LIB-T"})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    end = time.time() + 60
    while time.time() < end and any(store.get_job(i)["status"] in ("queued", "running") for i in ids):
        time.sleep(0.3)
    by_title = {j["id"]: j for j in client.get("/api/jobs").json()}
    assert by_title[ids[1]]["title"] == "A walnut shelf with a lamp" and "run" not in by_title[ids[1]]
    assert [j["id"] for j in client.get("/api/jobs", params={"q": "머그"}).json()] == [ids[0]]
    assert ids[1] in [j["id"] for j in client.get("/api/jobs", params={"q": "WALNUT lamp"}).json()]
    assert not client.get("/api/jobs", params={"q": "walnut 머그"}).json()          # every word must match
    assert all(j["project_code"] == "LIB-T" for j in client.get("/api/jobs", params={"q": "lib-t"}).json())
    assert client.get("/api/jobs", params={"q": "100%"}).json() == []               # % is a letter, not a wildcard


def test_connection_and_form_errors_and_new_lines_read_in_korean():
    """A stopped server showed the browser's own "Failed to fetch", and a form check showed pydantic's "String should
    have at least 3 characters", in English on the Korean page (2026-12-12). Both are said in plain words the page
    translates; the other lines added today (library titles, Quality notes, camera errors) have Korean too."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    fn = js[js.index("const OFFLINE"):js.index("const post = ")]
    script = fn + """
globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
(async () => { const out = [];
  try { await api('/x'); } catch (e) { out.push(e.message); }
  globalThis.fetch = async () => ({ ok: false, status: 422, json: async () => ({ detail: [{ msg: 'String should have at least 3 characters', loc: ['body', 'prompt'] }] }) });
  try { await api('/x'); } catch (e) { out.push(e.message); }
  globalThis.fetch = async () => ({ ok: false, status: 422, json: async () => ({ detail: [{ msg: 'Field required', loc: ['body', 'who'] }] }) });
  try { await api('/x'); } catch (e) { out.push(e.message); }
  console.log(JSON.stringify(out)); })();"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    msgs = json.loads(out.stdout)
    assert msgs[0].startswith("Can't reach the studio server") and "fetch" not in msgs[0]
    assert msgs[1] == "Too short: at least 3 characters." and msgs[2] == "Something required is missing."
    lines = msgs + ["grey key box · Storyboard · Shot 2", "Listing · Step 3", "Storyboard · Shot 1 clip",
                    "Not counted: 3 free demo pictures made offline.", "Too few to conclude: 2 and 2 pictures; 10 each way needed.",
                    "Pictures of other products (4)", "Request failed (502)",
                    'Unknown camera move "pull bak". Did you mean Pull back? Use one of: Static, Push in, Pull back. (in "x // pull bak")',
                    'Orbit which way: Orbit left or Orbit right? (in "x // orbit")']
    for en, ko in zip(lines, _korean(lines)):
        assert ko != en and re.search("[가-힣]", ko), en
    assert _korean(["grey key box · Storyboard · Shot 2"])[0].startswith("grey key box · 스토리보드 · 2번 샷")


def test_client_page_speaks_to_the_client_shows_the_round_and_carries_agency_replies(client, photos):
    """The client page showed internal stage names ("Art director review"), no round, no studio or client brand, and
    the agency could not answer a client's comment where the client reads it (2026-12-12)."""
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda a, r, note="": client.post(f"/api/runs/{rid}/approval", json={"action": a, "who": "Kim", "role": r, "note": note})
    seen = lambda: client.get(f"/api/review/{tok}").json()
    assert seen()["approval"]["label"] == "Being prepared by the agency"
    step("submit", "maker"); step("ad_approve", "ad")
    d = seen()
    assert d["approval"]["label"] == "Waiting for your review" and d["approval"]["round"] == 1
    assert d["studio"]["name"] and "client_brand" in d
    slot = d["outputs"][0]["slot"]
    assert client.post(f"/api/review/{tok}/comments", json={"who": "Client Park", "text": "Make the headline bigger.", "slot": slot}).status_code == 200
    cid = seen()["approval"]["comments"][0]["id"]
    staff = lambda **kw: client.post(f"/api/runs/{rid}/approval/comments", json={"who": "Kim", "role": "ad", **kw})
    assert staff(text="Internal: check the font licence.", slot=slot).status_code == 200
    assert staff(text="Will do, in the next round.", reply_to=cid, to_client=True).status_code == 200
    cs = seen()["approval"]["comments"]
    assert [c["text"] for c in cs] == ["Make the headline bigger.", "Will do, in the next round."]     # no staff notes
    assert cs[1]["who"] == "Agency" and cs[1]["reply_to"] == cid and cs[1]["slot"] == slot
    assert client.post(f"/api/review/{tok}", json={"action": "request_changes", "who": "Client Park", "note": "Bigger headline."}).status_code == 200
    d = seen()["approval"]
    assert d["label"] == "With the agency: revising" and d["decision"]["action"] == "changes"
    for c in client.get(f"/api/runs/{rid}/approval").json()["approval"]["comments"]:      # answered: resolve them
        client.post(f"/api/runs/{rid}/approval/comments/{c['id']}/resolve", json={"who": "Kim"})
    r1 = step("submit", "maker")
    r2 = client.post(f"/api/runs/{rid}/approval", json={"action": "ad_approve", "who": "Kim", "role": "ad", "confirm_open": True})
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    d = seen()["approval"]
    assert d["round"] == 2 and d["label"] == "Waiting for your review"
    client.post(f"/api/review/{tok}", json={"action": "client_approve", "who": "Client Park"})
    d = seen()["approval"]
    assert d["label"] == "Approved" and d["decision"]["action"] == "approved" and d["approved"]["by"] == "Client Park"


def test_storyboard_shots_can_be_added_moved_duplicated_and_removed_keeping_their_stills(client, photos, monkeypatch):
    """A client asking for a fourth shot meant a new run and paying for every still again; shots could not be moved
    or removed (2026-12-12). Shots are edited in place, free: stills, lengths and fades move with their shot, a new
    shot waits for its own (priced) still, a removed shot can come back, and nothing moves while stills are made."""
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: False)
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Close-up: the closed box // Push in\nHero shot: the closed box // Pull back", "shot_seconds": "4",
         "shot_lengths": [1.2, 2.5], "shot_fades": ["both", ""]}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    keys = [sh["key"] for sh in recipes.get_run(rid)["fields"]["_shots"]]
    # the large view puts a still beside the real product: every run with a product photo says where it is
    assert client.get(f"/api/runs/{rid}").json()["product_url"].endswith(photos["product"]["file"])
    edit = lambda **kw: client.post(f"/api/runs/{rid}/shot-list", json=kw)
    r = edit(op="move", i=1, to=0).json()["fields"]
    assert [sh["key"] for sh in r["_shots"]] == keys[::-1] and r["shot_lengths"] == [2.5, 1.2] and r["shot_fades"] == ["", "both"]
    assert r["shots"].splitlines()[0] == "Hero shot: the closed box // Pull back"
    r = edit(op="duplicate", i=0).json()["fields"]
    assert len(r["_shots"]) == 3 and r["_shots"][1]["key"] == keys[1] and not r["_shots"][1]["videos"] and r["shot_lengths"][1] == 2.5
    r = edit(op="add", text="A hand lifts the lid", camera="줌인").json()["fields"]
    new = r["_shots"][-1]
    assert new["key"] is None and new["camera"] == "Push in" and r["shot_lengths"][-1] == 4.0
    no = client.post(f"/api/runs/{rid}/shots/3", json={"approve": True})
    assert no.status_code == 400 and "still" in no.json()["detail"]
    r = edit(op="remove", i=0).json()["fields"]
    assert [sh["key"] for sh in r["_shots"]][:2] == [keys[1], keys[0]] and len(r["_shots"]) == 3
    r = edit(op="undo_remove").json()["fields"]
    assert r["_shots"][0]["key"] == keys[1] and r["shot_lengths"][0] == 2.5 and len(r["_shots"]) == 4
    run = recipes.get_run(rid)
    run["fields"]["_kbusy"] = {"1": ["job_x"]}
    recipes._save(run)
    busy = edit(op="move", i=0, to=2)
    assert busy.status_code == 400 and "being made" in busy.json()["detail"]
    assert edit(op="remove", i=9).status_code == 400


def test_needs_you_lists_what_waits_for_each_role(client, photos):
    """Client decisions and sets waiting for review went unseen: the art director checked every run by hand and
    nothing told a maker their set came back (2026-12-12). The run list says what happened last and what the client
    left open, and the page's "Needs you" list picks out what waits for this person's role."""
    import json, pathlib, re, shutil, subprocess, time
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    run = _social(client, photos, scene_photo=photos["scene"]["id"])
    rid = run["id"]
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda a, r: client.post(f"/api/runs/{rid}/approval", json={"action": a, "who": "Kim", "role": r})
    mine = lambda: next(r for r in client.get("/api/runs").json() if r["id"] == rid)
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    fn = js[js.index("function needsYou("):js.index("function renderNeeds(")]

    def needs(role):
        script = fn + f"\nconsole.log(JSON.stringify(needsYou({json.dumps([mine()])}, {json.dumps(role)}, {time.time() * 1000}).map(x => x.why)));"
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

    step("submit", "maker")
    assert mine()["approval"]["last"]["action"] == "submit"
    assert needs("ad") == ["Waiting for your review"] and needs("maker") == []
    step("ad_approve", "ad")
    client.post(f"/api/review/{tok}/comments", json={"who": "Client Park", "text": "Bigger headline, please."})
    assert mine()["approval"]["client_open"] == 1 and needs("maker") == ["The client left 1 comment(s)"]
    client.post(f"/api/review/{tok}", json={"action": "request_changes", "who": "Client Park", "note": "See comments."})
    assert needs("maker") == ["Sent back with 2 open comment(s)"] and needs("ad") == []
    ko = _korean(["Waiting for your review", "Sent back with 2 open comment(s)", "The client left 1 comment(s)",
                  "Approved by the client today", "Needs you"])
    assert all(re.search("[가-힣]", k) for k in ko), ko


def test_suggested_clips_are_offered_and_picked_only_when_asked(client, photos, monkeypatch):
    """The storyboard worked out the one clean take of each shot but never showed it, so joining took a click per
    shot and Join sat greyed out with no reason (2026-12-12). The suggestion is offered; nothing is picked until
    the person asks."""
    monkeypatch.setattr(recipes.regions, "near_copy", lambda a, b, limit=15.0: False)
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "project_code": "TEST",
         "shots": "Hero shot: the closed box // Push in\nClose-up: the closed box // Static", "shot_seconds": "4"}
    rid = wait_run(client, client.post("/api/templates/storyboard_film/run", json={"fields": f}).json()["id"])["id"]
    for i in range(2):
        client.post(f"/api/runs/{rid}/shots/{i}", json={"approve": True})
    client.post(f"/api/runs/{rid}/animate", json={"takes": 1, "priority": "free"})
    run = wait_until(lambda: (lambda x: x if all(v["status"] == "done" for s in x["fields"]["_shots"] for v in s["videos"])
                              and all(s.get("auto_video") for s in x["fields"]["_shots"]) else None)(
        client.get(f"/api/runs/{rid}").json()), 120)
    shots = run["fields"]["_shots"]
    assert not any(s.get("video") for s in shots)                   # offered, not chosen
    assert client.post(f"/api/runs/{rid}/assemble").status_code == 400
    r = client.post(f"/api/runs/{rid}/use-suggested")
    assert r.status_code == 200
    assert [s["video"] for s in r.json()["fields"]["_shots"]] == [s["auto_video"] for s in shots]
    assert client.post(f"/api/runs/{rid}/use-suggested").status_code == 400   # nothing left to suggest


def test_an_ad_batch_makes_naver_and_google_wide_banners(client, photos):
    """The wide formats run through the whole batch: made, checked, named, listed and zipped like the others."""
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "include_plain": True,
         "hooks": "Your car key, safely offline.", "formats": "Naver / Google 1.91:1 only", "project_code": "TEST"}
    r = client.post("/api/templates/ad_batch/run", json={"fields": f})
    assert r.status_code == 200, r.text
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")] + list(run["fields"].get("_held") or [])
    assert ads and all("1.91:1" in o["label"] for o in ads)
    for o in ads:
        assert Image.open(assets.get(o["asset"])["path"]).size == (1200, 628)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/runs/{run['id']}/zip").content))
    assert "ads.csv" in z.namelist()


def test_roles_guard_brand_rules_the_ai_label_and_lessons_and_every_change_is_recorded(client, photos, monkeypatch):
    """With sign-in on, any maker could delete lessons, change the brand kit and the AI label, read everyone's spend
    and resolve a client comment under any name; nothing recorded who changed what; the setup check said Ready with
    sign-in off (2026-12-12)."""
    from app import audit, lessons
    monkeypatch.setattr(audit, "PATH", audit.PATH.with_name("audit_test.jsonl"))
    audit.PATH.unlink(missing_ok=True)
    # sign-in off: the setup check says it is a demo set-up, and the AI label can't be blanked
    sc = client.get("/api/setup-check").json()
    assert sc["team_ready"] is False and any(i["key"] == "signin" and not i["ok"] for i in sc["items"])
    assert client.put("/api/brand", json={"disclosure_text": "  "}).status_code == 400
    monkeypatch.setenv("STUDIO_AUTH", "header")
    monkeypatch.setenv("STUDIO_ADS", "ad@co.test")
    monkeypatch.setenv("STUDIO_ADMINS", "boss@co.test")
    H = lambda e, n="": {"X-Forwarded-Email": e, "X-Forwarded-User": n}
    maker, ad, boss = H("min@co.test", "Min"), H("ad@co.test", "Kim"), H("boss@co.test", "Lee")
    try:
        assert client.put("/api/brand", json={"disclosure_text": "Made with AI"}, headers=maker).status_code == 403
        assert client.put("/api/brand", json={"disclosure_text": "Made with AI"}, headers=ad).status_code == 200
        assert client.post("/api/brands", json={"name": "Other client"}, headers=maker).status_code == 403
        lid = lessons.add("Latch stands up like a handle", "Is the latch flat?", "The latch lies flat.")["id"]
        assert client.delete(f"/api/lessons/{lid}", headers=maker).status_code == 403
        assert client.delete(f"/api/lessons/{lid}", headers=ad).status_code == 200
        assert client.get("/api/spend", headers=maker).json()["by_person"] == []
        assert "by_person" in client.get("/api/spend", headers=boss).json()
        assert client.put("/api/budget", json={"monthly_usd": 500}, headers=boss).status_code == 200
        assert client.get("/api/audit", headers=maker).status_code == 403
        log = client.get("/api/audit", headers=boss).json()["entries"]
        kinds = {e["kind"] for e in log}
        assert {"AI label", "budget", "lesson"} <= kinds
        label = next(e for e in log if e["kind"] == "AI label")
        assert "Made with AI" in label["what"] and label["who"] == "Kim"
        assert all(e["kind"] == "budget" for e in client.get("/api/audit", params={"kind": "budget"}, headers=boss).json()["entries"])
    finally:
        client.put("/api/brand", json={"disclosure_text": "AI-generated"}, headers=boss)
        client.put("/api/budget", json={"monthly_usd": 0}, headers=boss)


def test_approval_comes_only_from_sign_off_and_pictures_can_be_sent_as_a_contact_sheet(client, photos):
    """An "Approved" switch anyone could click was what delivered files carried, along with the full engineered
    prompt, and single pictures could not be sent for sign-off at all (2026-12-12). A person shortlists or rejects;
    approval comes from Sign-off; pictures go through it as one contact sheet; files carry the real sign-off."""
    import time
    from app import finishing, store
    r = client.post("/api/images", json={"prompt": "A walnut shelf with a lamp", "count": 2, "provider": "mock"})
    assert r.status_code == 200, r.text
    gid = r.json()["group_id"]
    ids = [j["id"] for j in store.list_jobs(50) if j.get("group_id") == gid]
    end = time.time() + 60
    while time.time() < end and any(store.get_job(i)["status"] in ("queued", "running") for i in ids):
        time.sleep(0.3)
    bad = client.patch(f"/api/jobs/{ids[0]}/review", json={"review_status": "approved"})
    assert bad.status_code == 400 and "Sign-off" in bad.json()["detail"]
    assert client.patch(f"/api/jobs/{ids[1]}/review", json={"review_status": "rejected", "starred": True}).status_code == 200
    prov = finishing.provenance(store.get_job(ids[0]), {})
    assert "prompt" not in prov and "review_status" not in prov and prov["sign_off"]["approved"] is False
    sent = client.post("/api/review-set", json={"jobs": ids, "title": "Shelf pictures"})
    assert sent.status_code == 200, sent.text
    rid = sent.json()["run"]
    assert [o["slot"] for o in sent.json()["outputs"]] == ["pic1", "pic2"]
    jobs = {j["id"]: j for j in client.get("/api/jobs").json()}
    assert jobs[ids[0]]["run"] == rid and jobs[ids[0]]["signoff"]["stage"] == "draft"
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    step = lambda a, role: client.post(f"/api/runs/{rid}/approval", json={"action": a, "who": "Kim", "role": role})
    step("submit", "maker"); step("ad_approve", "ad")
    assert client.post(f"/api/review/{tok}", json={"action": "client_approve", "who": "Client Park"}).status_code == 200
    client.cookies.clear()
    assert {j["id"]: j for j in client.get("/api/jobs").json()}[ids[0]]["signoff"]["stage"] == "approved"
    prov = finishing.provenance(store.get_job(ids[0]), {})
    assert prov["sign_off"]["approved"] is True and prov["sign_off"]["by"] == "Client Park"
    assert client.post("/api/review-set", json={"jobs": ["job_nope"]}).status_code == 400


def test_timeline_captions_move_clear_of_the_product(client, tmp_path):
    """Finished films kept captions clear of the product, but Timeline renders still drew them across it (2026-12-12).
    The edit's product path comes from each clip's track, trimmed, shifted and fitted to the edit's shape; a clip with
    no track leaves its captions where the style puts them."""
    import subprocess
    from app import timeline, voice, finishing
    from app.config import OUTPUTS
    vid = OUTPUTS / "tl_track_test.mp4"
    subprocess.run(finishing.FF + ["-f", "lavfi", "-i", "testsrc2=s=1280x720:d=3:r=24", "-pix_fmt", "yuv420p", str(vid)],
                   check=True, capture_output=True, timeout=120)
    track = [{"t": t, "box": [0.4, 0.6, 0.6, 0.9]} for t in (0.5, 1.0, 1.5, 2.0, 2.5)]
    j = store.create_job(task_type="image_to_video", provider="mock", model="m", params={}, inputs={"vcheck": {"track": track}},
                         est_seconds=1, est_credits=0, est_usd=0)
    store.update_job(j["id"], status="succeeded", output_path=vid.name)
    plain = store.create_job(task_type="image_to_video", provider="mock", model="m", params={}, inputs={},
                             est_seconds=1, est_credits=0, est_usd=0)
    store.update_job(plain["id"], status="succeeded", output_path=vid.name)
    doc = {"format": "9:16", "crossfade": 0.0, "clips": [{"source": j["id"], "in": 1.0, "out": 3.0},
                                                           {"source": plain["id"], "in": 0.0, "out": 3.0}]}
    path = timeline.timeline_path(doc, finishing.FORMATS["9:16"])
    assert path and path[0][0] == 0.0                                  # trimmed: the clip's 1.0 s is the edit's 0 s
    top = (1920 - 1080 * 720 / 1280) / 2 / 1920
    assert abs(path[0][1][1] - (top + 0.6 * (1080 * 720 / 1280) / 1920)) < 0.01   # fitted into the tall frame
    spans = voice.product_spans([(0.2, 1.5, "First"), (3.5, 4.5, "Second")], path)
    assert spans[0] and spans[0][0] > top and spans[1] is None
    vid.unlink(missing_ok=True)


def test_every_line_on_the_page_has_korean():
    """Thirty lines of the page (labels such as "Status", "Angles", "Backgrounds", hints and example prompts) stayed
    English in Korean mode (2026-12-12). Every text and placeholder in index.html translates, except names and codes."""
    import html as H, pathlib, re
    src = (pathlib.Path(__file__).resolve().parents[1] / "static" / "index.html").read_text()
    keep = {"Ctrl/⌘ Z", "SPRING-26 = 500", "outside glaze = #2a7a7c", "Maison Lumé = May-zon Loo-may"}
    texts = set()
    for m in re.finditer(r">([^<>{}]{3,300})<", src):
        s = re.sub(r"\s+", " ", m.group(1)).strip()
        if re.search(r"[a-z]{3}", s, re.I):
            texts.add(H.unescape(s))
    for m in re.finditer(r'(?:placeholder|title|aria-label)="([^"]{3,300})"', src):
        s = H.unescape(m.group(1))
        if re.search(r"[a-z]{3}", s, re.I) and "\n" not in s:
            texts.add(s)
    texts = sorted(t for t in texts if t not in keep and "<" not in t)
    ko = _korean(texts)
    missing = [en for en, k in zip(texts, ko) if k == en]
    assert not missing, missing


def test_the_real_logo_is_taken_from_a_close_up_and_laid_at_full_size(client, tmp_path):
    """Image models redraw a logo as near-letters; on a real job the logo had to be taken from the factory close-up and
    laid on the lid by hand, and laid on a small picture it came out soft (2026-12-12). The studio keeps the letters
    on the product card and lays them in perspective, at full size, as a new picture."""
    import pathlib
    from PIL import ImageDraw, ImageFont
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 64)
    rng = np.random.default_rng(5)
    close = Image.fromarray(np.clip(165 + rng.normal(0, 6, (300, 900, 3)), 0, 255).astype("uint8"))
    ImageDraw.Draw(close).text((60, 110), "THORNE & VALE", font=font, fill=(70, 68, 64))
    buf = io.BytesIO(); close.save(buf, "PNG")
    cid = client.post("/api/assets", files={"file": ("close.png", buf.getvalue(), "image/png")}).json()["id"]
    card = client.post("/api/products", json={"name": "Grey key box", "size": "19 x 12 x 7 cm"}).json()
    r = client.post(f"/api/products/{card['id']}/logo", json={"asset": cid, "box": [0.03, 0.25, 0.97, 0.75], "width_mm": 75})
    assert r.status_code == 200, r.text
    lg = r.json()["logo"]
    assert lg["style"] == "dark" and lg["ratio"] < 0.7 and lg["aspect"] > 4
    # saving the card again from the editor (which doesn't send the logo) keeps it
    client.post("/api/products", json={"id": card["id"], "name": "Grey key box", "size": "19 x 12 x 7 cm"})
    assert next(c for c in client.get("/api/products").json() if c["id"] == card["id"])["logo"]["url"]
    # a small picture of a plain grey lid
    pic = Image.new("RGB", (800, 600), (230, 228, 222))
    ImageDraw.Draw(pic).polygon([(150, 300), (650, 330), (720, 230), (240, 210)], fill=(160, 160, 158))
    buf = io.BytesIO(); pic.save(buf, "PNG")
    pid = client.post("/api/assets", files={"file": ("pic.png", buf.getvalue(), "image/png")}).json()["id"]
    quad = [[150 / 800, 300 / 600], [650 / 800, 330 / 600], [720 / 800, 230 / 600], [240 / 800, 210 / 600]]
    r = client.post("/api/logo-lay", json={"asset": pid, "product": card["id"], "quad": quad})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["task_type"] == "logo_lay" and j["status"] == "succeeded" and j["est_credits"] == 0
    out = np.asarray(Image.open(assets.get(j["inputs"]["result_asset"]["id"])["path"]).convert("RGB")).astype(int)
    assert out.shape[1] >= 1600                                         # laid at full size, not enlarged afterwards
    k = out.shape[1] / 800
    far = out[int(20 * k):int(120 * k), int(20 * k):int(120 * k)]
    assert np.abs(far - np.array([230, 228, 222])).max() <= 2           # nothing changes off the lid
    lid = out[int(250 * k):int(290 * k), int(380 * k):int(520 * k)]
    assert lid.min() < 110                                              # the letters darken the lid like the deboss
    assert client.post("/api/logo-lay", json={"asset": pid, "product": "pc_nope", "quad": quad}).status_code == 400
    # a surface the picture cuts off is marked where its corners would be, outside the picture (2026-12-13)
    wide = [[-0.4, 0.8], [1.5, 0.8], [1.3, 0.3], [-0.2, 0.3]]
    assert client.post("/api/logo-lay", json={"asset": pid, "product": card["id"], "quad": wide}).status_code == 200
    assert client.post("/api/logo-lay", json={"asset": pid, "product": card["id"], "quad": [[-9, 0.8]] + wide[1:]}).status_code == 400
    # the hidden corners worked out from the card's size; a card without three sizes says what is missing
    seen = wide[:3] + [[0.2, 0.3]]                                   # one corner in the picture, three edges showing
    fit = client.post("/api/logo-fit", json={"asset": pid, "product": card["id"], "quad": seen, "below": [[0.3, 0.95], [0.7, 0.95]]})
    assert fit.status_code == 200 and len(fit.json()["quad"]) == 4 and fit.json()["ruler"], fit.text
    assert client.post("/api/logo-fit", json={"asset": pid, "product": card["id"], "quad": wide, "below": [[0.3, 0.95], [0.7, 0.95]]}).status_code == 400   # two level edges only: too little
    assert client.post("/api/logo-fit", json={"asset": pid, "product": "pc_nope", "quad": wide, "below": [[0.3, 0.95], [0.7, 0.95]]}).status_code == 400


def test_an_ad_batch_makes_each_look_as_its_own_named_version(client, photos):
    """Looks are an axis of the batch: each ad comes in every chosen look, labelled and named apart."""
    f = {"product_photo": photos["product"]["id"], "product_name": "grey key box", "include_plain": True,
         "hooks": "Your car key, safely offline.", "formats": "Feed 1:1 only", "looks": "Editorial and colour block", "project_code": "TEST"}
    run = wait_run(client, client.post("/api/templates/ad_batch/run", json={"fields": f}).json()["id"])
    assert run["status"] == "done", run.get("error")
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")] + list(run["fields"].get("_held") or [])
    assert sorted(o["look"] for o in ads) == ["colour_block", "editorial"]
    cb = next(o for o in ads if o["look"] == "colour_block")
    assert cb["label"].endswith("Colour block") and cb["ad_name"].endswith("-1x1-CB")


def test_the_team_channel_hears_when_it_is_someones_turn(client, monkeypatch):
    """Client decisions and comments went unseen until someone opened the studio (2026-12-12). An admin saves an
    incoming webhook; each sign-off step and client comment sends one line with a link to that sign-off; nothing is
    sent without a webhook, events left unticked stay quiet, and a dead webhook never breaks the step."""
    import time
    import urllib.request
    from app import notify
    real_post = notify._post
    sent = []
    monkeypatch.setattr(notify, "_post", lambda url, body: (sent.append((url, body["text"])) or (True, "200")))
    assert client.put("/api/notify", json={"url": "http://plain.example/hook", "events": ["submit"]}).status_code == 400
    r = client.post("/api/images", json={"prompt": "A notify shelf", "count": 1, "provider": "mock"})
    gid = r.json()["group_id"]
    ids = [x["id"] for x in store.list_jobs(50) if x.get("group_id") == gid]
    end = time.time() + 60
    while time.time() < end and store.get_job(ids[0])["status"] in ("queued", "running"):
        time.sleep(0.3)
    ids = [i for i in ids if ((store.get_job(i).get("inputs") or {}).get("result_asset") or {}).get("id")][:1]
    r = client.post("/api/review-set", json={"jobs": ids, "title": "Notify shelf"})
    assert r.status_code == 200, (r.text, [store.get_job(i)["status"] for i in ids])
    rid = r.json()["run"]
    act = lambda a, role, note="": client.post(f"/api/runs/{rid}/approval", json={"action": a, "who": "Kim", "role": role, "note": note})
    assert act("submit", "maker").status_code == 200
    time.sleep(0.3)
    assert sent == []                                                     # no webhook: nothing goes out
    ok = client.put("/api/notify", json={"url": "https://hooks.example/abc", "events": ["ad_approve", "client_approve", "client_comment"],
                                         "base": "https://studio.example/"})
    assert ok.status_code == 200 and ok.json()["base"] == "https://studio.example"
    assert act("request_changes", "ad", "Warmer light").status_code == 200   # unticked event: quiet
    assert act("submit", "maker").status_code == 200                         # unticked
    assert act("ad_approve", "ad").status_code == 200
    tok = client.get(f"/api/runs/{rid}/approval").json()["approval"]["token"]
    assert client.post(f"/api/review/{tok}/comments", json={"who": "Client Park", "text": "Love the shelf"}).status_code == 200
    time.sleep(0.3)
    assert client.post(f"/api/review/{tok}", json={"action": "client_approve", "who": "Client Park"}).status_code == 200
    client.cookies.clear()
    end = time.time() + 5
    while time.time() < end and len(sent) < 3:
        time.sleep(0.1)
    texts = [t for _, t in sent]
    assert len(texts) == 3, texts
    assert "sent to the client" in texts[0] and f"https://studio.example/#signoff={rid}" in texts[0]
    assert "client comment" in texts[1] and "Love the shelf" in texts[1] and "Client Park" in texts[1]
    assert "approved by the client" in texts[2] and "Notify shelf" in texts[2]
    # a dead webhook never breaks the step: the failure is logged, not raised
    monkeypatch.setattr(notify, "_post", real_post)
    def down(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(urllib.request, "urlopen", down)
    assert notify.send("ad_approve", "x", "y", rid, wait=True) is True
    assert '"ok": false' in notify.LOG.read_text().splitlines()[-1]
    assert client.post("/api/notify/test").status_code == 502
    client.put("/api/notify", json={"url": "", "events": []})
    assert client.post("/api/notify/test").status_code == 400


def _check_texts():
    """Every "text" a check can carry, from the source: literals as they are, f-strings with {} for each value, and
    each branch of a conditional or a joined string."""
    import ast, pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "app"

    def render(x):
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            return [x.value]
        if isinstance(x, ast.JoinedStr):
            return ["".join(p.value if isinstance(p, ast.Constant) else "{}" for p in x.values)]
        if isinstance(x, ast.IfExp):
            return render(x.body) + render(x.orelse)
        if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add):
            return [a + b for a in render(x.left) for b in render(x.right)][:16]
        return ["{}"]
    out = []
    for p in sorted(root.rglob("*.py")):
        if p.name in ("notify.py", "review.py"):       # a channel message and the words sent to the picture checker
            continue
        for node in ast.walk(ast.parse(p.read_text())):
            # template step names and results, change-record lines and setup fixes reach the page too (2026-12-12)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                base, n, args = node.func.value.id, node.func.attr, node.args
                pick = (args[0] if base == "ctx" and n == "step" and args else
                        args[1] if (base, n) in (("ctx", "done"), ("ctx", "fail"), ("audit", "log")) and len(args) > 1 else None)
                if pick is not None:
                    out += [(f"{p.name}:{node.lineno}", s) for s in render(pick) if any(c.isalpha() for c in s.replace("{}", ""))]
            if isinstance(node, ast.Dict) and p.name == "setupcheck.py":
                out += [(f"{p.name}:{v.lineno}", v.value) for k, v in zip(node.keys, node.values)
                        if isinstance(k, ast.Constant) and k.value == "any" and isinstance(v, ast.Constant)]
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value == "text":
                        out += [(f"{p.name}:{v.lineno}", s) for s in render(v)
                                if any(c.isalpha() for c in s.replace("{}", ""))]
    return out


def test_every_check_the_server_writes_reads_in_korean():
    """Checks came from the server in English and about sixty stayed English on the Korean page ("Product fills 62%
    of the frame", "Shots 2 and 3 came out as the same picture") (2026-12-12); so did template step names and results,
    change-record lines and setup fixes. Every such text in app/, with sample values for its numbers and names,
    translates."""
    import itertools, re
    names = {"Look: {}.": ["Editorial"], "{}, {} shots, {} s on average": ["fast cutting", "6", "1.2"],
             "Brand guide: the {} colour #{} isn't in the brand palette.": ["Accent", "2a7a7c"],
             "The product takes only {} of the frame in shot {} ({} shots need about {} or more); the rest is background.":
                 ["45%", "2", "medium", "60%"],
             "Client: {} on {}": ["request changes", "run_abc123"]}
    units = (r"(?<![A-Za-z])(Runway|Claude|Amazon|YouTube|AI|ffmpeg|LUFS|dBTP|OpenCV|SRT|Faraday|shield|signal|lining|Python|pip|install|"
             r"Enter|Demo)(?![A-Za-z])")
    code = r"[\w-]*[_./=][\w./=-]*"                   # names a person types as they are: STUDIO_AUTH=header, deploy/
    english = lambda k: re.search(r"[A-Za-z]{4,}", re.sub(units, "", re.sub(code, "", re.sub(r'["“][^"”]*["”]', "", k))))
    texts = _check_texts()
    assert len(texts) > 80
    tries = []
    for where, t in texts:
        n = t.count("{}")
        if t in names:
            combos = [names[t]]
        else:
            combos = [c for c in itertools.product(["3", "45%", "Medium", "Demo"], repeat=min(n, 3))] or [()]
        for c in combos:
            s = t
            for v in list(c) + ["3"] * (n - len(c)):
                s = s.replace("{}", v, 1)
            tries.append((where, t, s))
    ko = _korean([s for _, _, s in tries])
    ok = {t for (_, t, _), k in zip(tries, ko) if not english(k)}
    missing = sorted({(w, t) for w, t, _ in tries if t not in ok})
    assert not missing, missing


def test_timeline_cuts_each_choose_their_join_and_pictures_supers_and_music_entry_work(client, tmp_path):
    """Timeline had one transition for the whole edit, videos only, captions only and music from 0 s (2026-12-12).
    Each cut picks its own join (a straight cut overlaps nothing), a picture holds on the video track with a slow
    move, a super is drawn large over the picture, and the music comes in where it is set, from where it is set."""
    import subprocess
    from app import media, timeline
    from app.config import OUTPUTS

    def up(name, args, mime):
        p = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-y"] + args + [str(p)], check=True)
        with open(p, "rb") as fh:
            return client.post("/api/assets", files={"file": (name, fh, mime)}).json()
    red = up("r.mp4", ["-f", "lavfi", "-i", "color=c=red:s=640x360:d=3:r=24", "-pix_fmt", "yuv420p"], "video/mp4")
    blue = up("b.mp4", ["-f", "lavfi", "-i", "color=c=blue:s=640x360:d=3:r=24", "-pix_fmt", "yuv420p"], "video/mp4")
    Image.new("RGB", (800, 600), (20, 160, 40)).save(tmp_path / "g.png")
    with open(tmp_path / "g.png", "rb") as fh:
        pic = client.post("/api/assets", files={"file": ("g.png", fh, "image/png")}).json()
    song = up("s.wav", ["-f", "lavfi", "-i", "sine=frequency=500:duration=10"], "audio/wav")
    t = client.post("/api/timelines", json={"name": "Joins"}).json()
    added = client.post(f"/api/timelines/{t['id']}/clips", json={"source": pic["id"], "label": "pic"})
    assert added.status_code == 200, added.text
    c0 = added.json()["doc"]["clips"][0]
    assert c0["still"] is True and c0["out"] == 3.0 and c0["move"] == "push"
    doc = {"format": "16:9", "crossfade": 0.6, "transition": "fade", "keep_sound": False,
           "clips": [{"source": red["id"], "in": 0, "out": 3, "label": "red"},
                     {"source": blue["id"], "in": 0, "out": 3, "label": "blue", "transition": "cut"},
                     {"source": pic["id"], "in": 0, "out": 2.5, "label": "pic", "still": True, "move": "pull", "transition": "wipeleft"}],
           "music": {"asset": song["id"], "volume": 1, "start": 4, "offset": 2, "duck": False},
           "supers": [{"start": 0.5, "end": 2.5, "text": "SPRING SALE", "place": "middle"}, {"start": 1, "end": 1.1, "text": "x"}]}
    r = client.put(f"/api/timelines/{t['id']}", json={"rev": added.json()["rev"], "doc": doc})
    assert r.status_code == 200, r.text
    d = r.json()["doc"]
    assert [c.get("transition") for c in d["clips"]] == [None, "cut", "wipeleft"] and len(d["supers"]) == 1
    assert timeline.joins(d) == [("cut", 0.0), ("wipeleft", 0.6)]
    assert timeline.starts(d) == [0.0, 3.0, 5.4] and timeline.length(d) == 7.9
    rr = client.post(f"/api/timelines/{t['id']}/render")
    assert rr.status_code == 200, rr.text
    j = rr.json()
    out = OUTPUTS / j["output_path"]
    meta = media.probe(out)
    assert abs(meta["seconds"] - 7.9) < 0.25 and meta.get("has_audio")

    def px(s, vf="scale=1:1"):
        return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(s), "-i", str(out), "-frames:v", "1", "-vf", vf,
                               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    assert px(2.8)[0] > 150 and px(3.1)[2] > 150 and px(3.1)[0] < 30     # a straight cut: red, then blue with no mix
    g = px(7.0)
    assert g[1] > g[0] and g[1] > g[2]                                 # the picture holds at the end
    # the super: bright letters in the middle of the red frame while it shows, none before
    mid = "crop=iw*0.6:ih*0.2:iw*0.2:ih*0.4,scale=1:1"
    assert px(1.5, mid)[1] > px(0.2, mid)[1] + 12
    # the music: silent before 4 s, sounding after
    def loud(a, b):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", str(out), "-vn", "-ac", "1",
                              "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout
        x = np.abs(np.frombuffer(raw, dtype=np.int16).astype(float))
        return x.mean() if len(x) else 0
    assert loud(1, 3.5) < 50 and loud(4.6, 6) > 500
    vids = client.get("/api/timeline-media").json()
    assert "stills" in vids


def test_every_line_the_page_scripts_write_reads_in_korean():
    """The page's scripts write their own lines ("Uploading…", "Describe the shot first.", "Click again to delete",
    "Pick step 2"): about fifty stayed English on the Korean page because only the HTML was checked (2026-12-12).
    Every whole line the scripts put on the page (through tr()/t(), textContent, a confirm box, or text between tags in
    a template) translates. Fragments that are joined to a value later are covered by their patterns elsewhere."""
    import pathlib, re
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    lit = r"'((?:[^'\\\n]|\\.){3,400})'"
    keep = {"Claude", "SRT", "Runway"}
    texts = set()
    for f in ("app.js", "timeline.js", "canvas.js", "model3d.js"):
        src = (root / f).read_text()
        found = [m.group(1) for pat in (r"\b(?:tr|t)\(\s*" + lit, r"\.textContent\s*=\s*" + lit,
                                        r"(?:alert|confirm|prompt)\(\s*(?:tr\(|t\()?" + lit)
                 for m in re.finditer(pat, src)]
        found += [re.sub(r"\s+", " ", m.group(1)).strip() for m in re.finditer(r">([^<>`${}]{3,300})<", src)]
        for s in found:
            s = s.replace("\\'", "'").strip()
            if (re.search(r"[A-Za-z]{3}", s) and s not in keep and "&" not in s and "${" not in s and not s.endswith((":", " "))
                    and not re.search(r"&&|\|\||==|=>|\(|\)\.|^[\w./#-]+$|^[+·]", s)):
                texts.add(s)
    texts = sorted(texts)
    assert len(texts) > 200
    missing = [en for en, k in zip(texts, _korean(texts)) if k == en]
    assert not missing, missing


def test_library_titles_and_dates_read_in_the_pages_language():
    """Library cards read "teal mug · Storyboard · Shot 2 clip" and "Dec 12, 01:23 PM" on the Korean page: titles sit
    where the page's translator never looks (a person's prompt must stay as written) and dates used the browser's
    English (2026-12-12). The studio's own words in a title and the date follow the page's language; a person's words
    stay as they are."""
    import json, pathlib, re, shutil, subprocess
    if not shutil.which("node"):
        import pytest; pytest.skip("node not installed")
    root = pathlib.Path(__file__).resolve().parents[1] / "static"
    js = (root / "app.js").read_text()
    when = js[js.index("const LOCALE"):js.index("\n", js.index("const when ="))]
    title = re.search(r"title = (\(j\.title \|\| full\)[^;]+);", js).group(1)
    run = """
const { chromium } = require('playwright');
(async () => { const [i18n, when, title] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
  const b = await chromium.launch(); const p = await b.newPage();
  await p.setContent('<body><main>x</main></body>');
  await p.evaluate(() => localStorage.setItem && 0).catch(() => {});
  await p.addScriptTag({ content: i18n });
  const out = await p.evaluate(([when, title]) => {
    window.studioLang.set('ko');
    const tr = s => window.studioLang.t(s);
    eval(when + '; window.W = when;');
    const T = (jt, full) => { const j = { title: jt }; return eval(title); };
    return { date: window.W('2026-12-12T13:23:00'), t1: T('teal mug · Storyboard · Shot 2 clip', ''),
             t2: T(null, 'A teal mug on a walnut shelf'), t3: T(null, 'Real logo laid on: Demo key box') };
  }, [when, title]);
  console.log(JSON.stringify(out)); await b.close(); })();
"""
    out = subprocess.run(["node", "-e", run], input=json.dumps([(root / "i18n.js").read_text(), when, title]),
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert "12월" in r["date"] and "Dec" not in r["date"], r
    assert r["t1"] == "teal mug · 스토리보드 · 2번 샷 클립", r
    assert r["t2"] == "A teal mug on a walnut shelf"                      # a person's prompt, as written
    assert r["t3"].startswith("실제 로고") and "Demo key box" in r["t3"]


def test_a_plain_generated_surface_gets_the_real_materials_pattern_before_the_logo(client, tmp_path):
    """A suede lid came out plain grey, like plastic, while its sides and the factory photo showed the mottle
    (2026-12-12). The close-up the logo comes from shows the material too: its pattern is kept with the logo and laid,
    at real scale, on a surface that came out much plainer than the real one; a surface that already has its pattern is
    left as it is."""
    import pathlib
    from PIL import ImageDraw, ImageFilter, ImageFont
    from app import logo
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 64)
    rng = np.random.default_rng(7)
    blobs = Image.fromarray((rng.random((60, 180)) * 255).astype("uint8")).resize((900, 300), Image.BICUBIC).filter(ImageFilter.GaussianBlur(14))
    b = np.asarray(blobs).astype(float); b = (b - b.mean()) / b.std()
    close = Image.fromarray(np.clip(165 * (1 + 0.06 * b)[..., None] + rng.normal(0, 2, (300, 900, 3)), 0, 255).astype("uint8"))
    ImageDraw.Draw(close).text((60, 110), "THORNE & VALE", font=font, fill=(70, 68, 64))
    buf = io.BytesIO(); close.save(buf, "PNG")
    cid = client.post("/api/assets", files={"file": ("close.png", buf.getvalue(), "image/png")}).json()["id"]
    card = client.post("/api/products", json={"name": "Suede box", "size": "19 x 12 x 7 cm"}).json()
    lg = client.post(f"/api/products/{card['id']}/logo", json={"asset": cid, "box": [0.03, 0.25, 0.97, 0.75], "width_mm": 75}).json()["logo"]
    assert lg["pattern"] and lg["pattern_per_logo"] > 1
    quad_px = [(300, 620), (1300, 680), (1440, 460), (480, 420)]
    quad = [[x / 1600, y / 1200] for x, y in quad_px]

    def lay(lid_pattern):
        pic = Image.new("RGB", (1600, 1200), (230, 228, 222))
        ImageDraw.Draw(pic).polygon(quad_px, fill=(160, 160, 158))
        if lid_pattern:
            a = np.asarray(pic).astype(float)
            m = np.zeros((1200, 1600), bool); mm = Image.new("L", (1600, 1200)); ImageDraw.Draw(mm).polygon(quad_px, fill=255); m = np.asarray(mm) > 0
            n = np.asarray(Image.fromarray((rng.random((120, 160)) * 255).astype("uint8")).resize((1600, 1200), Image.BICUBIC).filter(ImageFilter.GaussianBlur(12))).astype(float)
            n = (n - n.mean()) / n.std()
            a[m] *= (1 + 0.06 * n[m])[:, None]
            pic = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
        bb = io.BytesIO(); pic.save(bb, "PNG")
        pid = client.post("/api/assets", files={"file": ("p.png", bb.getvalue(), "image/png")}).json()["id"]
        j = client.post("/api/logo-lay", json={"asset": pid, "product": card["id"], "quad": quad}).json()
        out = np.asarray(Image.open(assets.get(j["inputs"]["result_asset"]["id"])["path"]).convert("L").resize((1600, 1200), Image.BOX)).astype(float)
        src = np.asarray(pic.convert("L")).astype(float)                         # (laid enlarged ×2, measured back at this size)
        return j, out, src
    area = np.zeros((1200, 1600), bool); area[470:520, 520:700] = True          # lid, clear of the letters
    j, out, src = lay(False)
    clear = np.zeros((300, 900), bool); clear[15:95, 40:860] = True                # the close-up above the letters
    real = logo.mottle(np.asarray(close.convert("L")).astype(float), clear, 900)
    got = logo.mottle(out, area, 1000)
    assert logo.mottle(src, area, 1000) < 0.002 and got > real * 0.5, (got, real)
    assert any("pattern" in n for n in j["inputs"]["notes"])
    j2, out2, src2 = lay(True)                                                    # already has its pattern
    assert not any("pattern" in n or "softened" in n for n in j2["inputs"]["notes"])    # (a drawn lid's proportions may be noted)
    assert np.abs(out2[area] - src2[area]).max() <= 2


def _soft(a, r=1.5):
    from app.logo import _blur
    return _blur(a, r)


def _mirror_scene(hook=True, size=760):
    """A wall with a round mirror's rim running down it (dark rim, a bright band outside it, the glass inside), and
    optionally a hook against the rim with its shadow: synthetic, the shape of the real case (2026-12-12)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(float)
    wall = 205 + 20 * yy / size
    r = np.hypot(xx - (size + 470), yy - size * 0.45)
    R = 820
    img = wall.copy()
    img = np.where(r < R, 146.0, img)                                  # glass
    img = np.where(np.abs(r - R) < 4, 62.0, img)                       # rim
    img = np.where((r >= R + 4) & (r < R + 24), 238.0, img)            # the bright band outside it
    if hook:
        cx, cy = 400, 300
        sh = ((xx - (cx + 30)) / 26) ** 2 + ((yy - (cy + 60)) / 70) ** 2 < 1
        img = np.where(sh & (r > R + 4), img - 18, img)                # its shadow on the wall and band
        hk = (((xx - cx) / 18) ** 2 + ((yy - cy) / 90) ** 2 < 1) | (((xx - (cx + 22)) / 24) ** 2 + ((yy - (cy + 20)) / 16) ** 2 < 1)
        img = np.where(hk, 120.0, img)
    img = _soft(img)                                                    # soft edges as in a photo, then its grain
    rng = np.random.default_rng(3)
    img = img + rng.normal(0, 1.2, img.shape)
    return np.clip(np.stack([img, img * 0.99, img * 0.97], -1), 0, 255).astype("uint8")


def test_a_stray_thing_is_removed_with_its_shadow_and_the_edge_beside_it_stays_whole(client, tmp_path):
    """A hook against a mirror's rim: filled from the wall around it the rim's band broke, its shadow left behind was
    stretched into a crescent, and telling it from the wall by brightness took in the mirror (2026-12-12). Removing it
    takes the shadow too, fills along the rim (the band and glass run on unbroken), leaves the glass in the box alone,
    and a thing on a plain wall is filled smoothly."""
    from app import erase
    clean = _mirror_scene(False).astype(float)
    with_hook = _mirror_scene(True)
    p = tmp_path / "hook.png"; Image.fromarray(with_hook).save(p)
    box = (360 / 760, 200 / 760, 470 / 760, 400 / 760)
    out, info = erase.erase(p, box, out=tmp_path / "o.png")
    got = np.asarray(Image.open(out)).astype(float)
    assert info["how"] == "along" and info["outside_box"] > 0               # the shadow below the box went too
    region = np.zeros((760, 760), bool); region[200:440, 340:520] = True
    d = np.abs(got - clean).max(2)
    assert d[region].mean() < 5 and np.percentile(d[region], 99) < 30, (d[region].mean(), np.percentile(d[region], 99))
    # the glass in the box, where the hook doesn't cover it, is untouched (brightness alone took the mirror in)
    from app.logo import _dilate
    yy, xx = np.mgrid[0:760, 0:760]
    covered = _dilate(np.abs(with_hook.astype(float) - clean).max(2) > 6, 10)
    glass = (np.hypot(xx - (760 + 470), yy - 760 * 0.45) < 812) & region & ~covered
    assert glass.sum() > 3000 and np.abs(got - with_hook.astype(float)).max(2)[glass].max() <= 6   # grain at the seam
    # through the API: a new picture in the library, free, with what was done
    buf = io.BytesIO(); Image.fromarray(with_hook).save(buf, "PNG")
    aid = client.post("/api/assets", files={"file": ("h.png", buf.getvalue(), "image/png")}).json()["id"]
    r = client.post("/api/erase", json={"asset": aid, "box": list(box)})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["task_type"] == "erase" and j["status"] == "succeeded" and j["est_credits"] == 0
    assert any("shadow" in n for n in j["inputs"]["notes"])
    assert client.post("/api/erase", json={"asset": aid, "box": [0, 0, 0.9, 0.9]}).status_code == 400   # too big
    # redrawing the whole box rebuilds what runs through it
    out2, info2 = erase.erase(p, (330 / 760, 180 / 760, 560 / 760, 470 / 760), out=tmp_path / "w.png", whole=True)
    d2 = np.abs(np.asarray(Image.open(out2)).astype(float) - clean).max(2)
    assert info2["how"] == "along" and d2[180:470, 330:560].mean() < 6
    # a box that cuts through a large thing never smears it (half a mug, 2026-12-12): refused, or the thing left whole
    for name, thing in (("block", (slice(520, 700), slice(60, 300))), ("blob", None)):
        big = clean.copy()
        if thing:
            big[thing] = 70
        else:
            big[np.hypot(xx - 200, yy - 610) < 110] = 70
        bp = tmp_path / f"{name}.png"; Image.fromarray(big.astype("uint8")).save(bp)
        try:
            ob, _ = erase.erase(bp, (50 / 760, 500 / 760, 180 / 760, 720 / 760), out=tmp_path / f"{name}_o.png")
        except ValueError as e:
            assert "whole thing" in str(e)
        else:
            inside = np.abs(big - 70).max(2) < 1 if big.ndim == 3 else None
            dd = np.abs(np.asarray(Image.open(ob)).astype(float) - big).max(2)
            assert np.percentile(dd[np.abs(big.mean(2) - 70) < 2], 95) < 8, name
    # a plain wall: smooth
    plain = clean.copy(); plain[600:660, 100:160] = 90
    pp = tmp_path / "plain.png"; Image.fromarray(plain.astype("uint8")).save(pp)
    out3, info3 = erase.erase(pp, (95 / 760, 595 / 760, 165 / 760, 665 / 760), out=tmp_path / "p.png")
    d3 = np.abs(np.asarray(Image.open(out3)).astype(float) - clean).max(2)
    assert info3["how"] == "smooth" and d3[590:670, 90:170].max() < 12


def test_every_picture_kind_shows_as_a_picture_in_the_monitor():
    """A removed-from-the-picture result and a real-logo result showed as an empty video player: the monitor knew only
    some picture kinds (2026-12-12). Every kind the library counts as a picture is shown as a picture."""
    import pathlib, re
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "app.js").read_text()
    kinds = re.findall(r"'(\w+)'", re.search(r"const IMG_TASKS = \[(.*?)\];", js).group(1))
    i = js.index("const local = j.task_type")
    block = js[i:js.index("aud = isAud(j);", i)]
    missing = [k for k in kinds if f"'{k}'" not in block]
    assert not missing, missing
    # and each takes the next step (remove something, then the logo, then a side): the actions under a picture were
    # shown only for generated and edited ones, so a picture made here was a dead end (2026-12-12)
    done = re.search(r"const imgDone = ([^;]+);", js).group(1)
    assert "photo" in done and "local" in block[block.index("const photo"):]
    # a face that got only the material's pattern was captioned "Real logo laid"
    assert "local ? kindOf(j)" in js and re.search(r"kindOf = j => .*face !== 'top' \? 'Real material laid'", js)
    assert re.search("[가-힣]", _korean(["Real material laid"])[0])


def _table_scene(mug=True, W=900, H=1200):
    """A mug on a table against a wall, its soft shadow on the table, the picture inside a darker frame (whose border
    is the strongest edge around): synthetic, the shape of the demo picture the first version failed on (2026-12-12)."""
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    img = np.zeros((H, W, 3)) + np.array([112.0, 102, 84])                 # the frame around the picture
    wall = np.stack([236 - 12 * xx / W - 8 * yy / H] * 3, -1) * np.array([1.0, 0.97, 0.93])
    table = np.stack([150 - 10 * yy / H + 6 * xx / W] * 3, -1) * np.array([1.0, 0.70, 0.56])
    scene = np.where((yy < 640)[..., None], wall, table)
    inside = (yy >= 150) & (yy < 1050) & (xx >= 40) & (xx < 860)
    img = np.where(inside[..., None], scene, img)
    if mug:
        d = ((xx - 450) / 190) ** 2 + ((yy - 805) / 46) ** 2
        img = img - (30 * np.exp(-d * 1.6) * (yy >= 640))[..., None]       # the shadow, fading out
        body = (xx > 335) & (xx < 565) & (yy > 500) & (yy < 800)
        img = np.where(body[..., None], np.array([22.0, 118, 112]), img)
    img = np.stack([_soft(img[..., k]) for k in range(3)], -1)
    return np.clip(img + np.random.default_rng(4).normal(0, 1.2, img.shape), 0, 255).astype("uint8")


def test_a_thing_on_a_table_goes_with_its_whole_shadow_and_a_box_cutting_through_it_is_refused(tmp_path):
    """A mug on a table (2026-12-12): the fill followed the picture's own border instead of the table's edge behind
    the mug and spread across the whole box; the shadow's faint skirt was left and the shadow stayed as a dark patch;
    and a box across half the mug, or one cutting off its base, smeared what was left. Now the table's edge is
    followed, the shadow goes to its faint end, and a box that cuts through the thing is refused."""
    import pytest
    from app import erase
    W, H = 900, 1200
    clean = _table_scene(False).astype(float)
    p = tmp_path / "mug.png"; Image.fromarray(_table_scene(True)).save(p)
    box = lambda x0, y0, x1, y1: (x0 / W, y0 / H, x1 / W, y1 / H)
    out, info = erase.erase(p, box(270, 440, 640, 900), out=tmp_path / "o.png")
    got = np.asarray(Image.open(out)).astype(float)
    d = np.abs(got - clean).max(2)
    assert info["how"] == "along"                                          # the table's edge, not the frame's
    region = d[440:900, 270:640]
    assert region.mean() < 4 and np.percentile(region, 99) < 25, (region.mean(), np.percentile(region, 99))
    assert d[640 - 3:640 + 3, 300:600].mean() < 12                         # the table's edge runs on, still sharp
    # the shadow is gone, skirt and all: what is left of its darkness (it was 30) stays under 4.5 anywhere
    left = erase._blur((clean - got).mean(2), 6.0)[790:880, 250:650].max()
    assert left < 4.5, left
    for cut in (box(270, 440, 450, 900), box(270, 440, 640, 740)):         # half the mug; its base cut off
        with pytest.raises(ValueError, match="whole thing"):
            erase.erase(p, cut, out=tmp_path / "c.png")


def test_a_plain_face_without_the_logo_gets_the_real_materials_pattern_too(client, tmp_path):
    """After the plain lid was fixed, the same box's side was still plain (2026-12-12): the fix only reached the
    surface the logo sits on. Any face can now be marked: the pattern is laid at that face's real size, no sharper
    than the picture; a face that already has it is refused, unchanged, and so is a card without three sizes.
    On the real picture three things then went wrong that a tidy drawing hid: corners marked a little wide put the
    face's own border into the measure (a plain face was refused as patterned) and the pattern onto the shelf beside
    it, and a light strip along the close-up's edge drew a line across the face where the pattern repeated."""
    import pathlib, re
    from PIL import ImageDraw, ImageFilter, ImageFont
    from app import logo
    font = ImageFont.truetype(str(pathlib.Path(__file__).resolve().parents[1] / "app" / "fonts" / "CormorantGaramond-Medium.ttf"), 64)
    rng = np.random.default_rng(11)
    blobs = Image.fromarray((rng.random((60, 180)) * 255).astype("uint8")).resize((900, 300), Image.BICUBIC).filter(ImageFilter.GaussianBlur(14))
    b = np.asarray(blobs).astype(float); b = (b - b.mean()) / b.std()
    close = Image.fromarray(np.clip(165 * (1 + 0.06 * b)[..., None] + rng.normal(0, 5, (300, 900, 3)), 0, 255).astype("uint8"))
    ImageDraw.Draw(close).text((60, 110), "THORNE & VALE", font=font, fill=(70, 68, 64))
    ImageDraw.Draw(close).rectangle((0, 296, 900, 300), fill=(250, 250, 250))       # a screenshot's light edge
    buf = io.BytesIO(); close.save(buf, "PNG")
    cid = client.post("/api/assets", files={"file": ("close.png", buf.getvalue(), "image/png")}).json()["id"]
    card = client.post("/api/products", json={"name": "Suede box", "size": "19 x 12 x 7 cm"}).json()
    client.post(f"/api/products/{card['id']}/logo", json={"asset": cid, "box": [0.03, 0.25, 0.97, 0.75], "width_mm": 75})
    quad_px = [(300, 900), (520, 1040), (500, 560), (290, 470)]            # a side seen at a slant: narrow and tall
    wide = [(292, 908), (528, 1049), (507, 551), (283, 461)]                # its corners as a person marks them
    quad = [[x / 1600, y / 1200] for x, y in wide]
    pic = Image.new("RGB", (1600, 1200), (230, 228, 222))
    ImageDraw.Draw(pic).polygon(quad_px, fill=(176, 176, 174))
    ImageDraw.Draw(pic).line([(293, 600), (504, 690)], fill=(120, 120, 118), width=3)     # the lid's seam across it
    pic = pic.filter(ImageFilter.GaussianBlur(1.2))
    bb = io.BytesIO(); pic.save(bb, "PNG")
    pid = client.post("/api/assets", files={"file": ("p.png", bb.getvalue(), "image/png")}).json()["id"]
    body = {"asset": pid, "product": card["id"], "quad": quad, "face": "side"}
    r = client.post("/api/logo-lay", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["est_credits"] == 0 and "material" in j["params"]["prompt"].lower() and any("pattern" in n for n in j["inputs"]["notes"])
    res = j["inputs"]["result_asset"]
    out = np.asarray(Image.open(assets.get(res["id"])["path"]).convert("L")).astype(float)
    src = np.asarray(pic.convert("L")).astype(float)
    assert out.shape == src.shape                                           # no logo to draw: the picture keeps its size
    mm = Image.new("L", (1600, 1200)); ImageDraw.Draw(mm).polygon(quad_px, fill=255)
    ImageDraw.Draw(mm).line([(280, 594), (520, 697)], fill=0, width=3)        # (measured clear of the seam)
    area = np.asarray(mm.filter(ImageFilter.MinFilter(41))) > 0
    clear = np.zeros((300, 900), bool); clear[15:95, 40:860] = True
    real = logo.mottle(np.asarray(close.convert("L")).astype(float), clear, 900)
    got = logo.mottle(out, area, 250)
    assert logo.mottle(src, area, 250) < 0.002 and real * 0.85 < got < real * 1.3, (got, real)    # as strong as the real one
    assert np.abs(out - src)[~np.asarray(mm.filter(ImageFilter.MaxFilter(9)), bool)].max() <= 2     # only that face
    change = np.abs(out / np.maximum(src, 1) - 1)[area]
    assert np.percentile(change, 99.9) < 4 * np.percentile(change, 90), (np.percentile(change, 99.9), np.percentile(change, 90))   # no line
    grain = lambda a: float((a - logo._blur(a, 1.0))[area].std())
    assert grain(out) < 0.6, grain(out)                                     # no speckle sharper than the picture
    # the result already has its pattern: refused, and said why
    r2 = client.post("/api/logo-lay", json={**body, "asset": res["id"]})
    assert r2.status_code == 400 and "already" in r2.json()["detail"]
    # a face's real size needs the card's three sizes
    flat = client.post("/api/products", json={"name": "Flat card", "size": "19 x 12 cm"}).json()
    client.post(f"/api/products/{flat['id']}/logo", json={"asset": cid, "box": [0.03, 0.25, 0.97, 0.75], "width_mm": 75})
    r3 = client.post("/api/logo-lay", json={**body, "product": flat["id"]})
    assert r3.status_code == 400 and "three sizes" in r3.json()["detail"]
    said = [r2.json()["detail"], r3.json()["detail"], j["params"]["prompt"]]
    assert all(re.search("[가-힣]", k) and k != e for k, e in zip(_korean(said), said))
    # a card whose logo was set before patterns were kept gets its pattern from the same close-up, when first needed
    from app import products
    old = products.get(card["id"]); old["logo"].pop("pattern"); old["logo"].pop("pattern_per_logo"); products.save(old)
    assert not products.get(card["id"])["logo"].get("pattern")
    assert client.post("/api/logo-lay", json=body).status_code == 200 and products.get(card["id"])["logo"]["pattern"]
    # a face with a faint pattern of its own (a third of the real one) gets what it lacks, and the two don't simply add
    # up: it still lands as strong as the real material (the real side landed at 55%)
    n = np.asarray(Image.fromarray((rng.random((120, 160)) * 255).astype("uint8")).resize((1600, 1200), Image.BICUBIC).filter(ImageFilter.GaussianBlur(12))).astype(float)
    a = np.asarray(pic).astype(float) * (1 + 0.016 * (n - n.mean()) / n.std())[..., None]
    faint = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
    bb = io.BytesIO(); faint.save(bb, "PNG")
    fid = client.post("/api/assets", files={"file": ("f.png", bb.getvalue(), "image/png")}).json()["id"]
    j4 = client.post("/api/logo-lay", json={**body, "asset": fid}).json()
    out4 = np.asarray(Image.open(assets.get(j4["inputs"]["result_asset"]["id"])["path"]).convert("L")).astype(float)
    had, got4 = logo.mottle(np.asarray(faint.convert("L")).astype(float), area, 250), logo.mottle(out4, area, 250)
    assert real * 0.15 < had < real * 0.5 and real * 0.85 < got4 < real * 1.3, (had, got4, real)


def test_an_experiment_with_a_drawn_product_picture_is_not_sent(client, photos):
    """Two paid experiments used a drawing of a mug as the product photo and blamed the glossy result on the words
    (2026-12-12). The preview reads the reference too: a drawn one is said, and nothing is sent unless forced."""
    run = _listing(client, photos)                                    # the test product picture is a drawing
    pv = client.post("/api/experiments/preview", json={"rid": run["id"], "keys": ["life"]}).json()["prompts"]
    assert all(any("drawing" in n for n in p["notes"]) for p in pv), pv
    r = client.post("/api/experiments", json={"rid": run["id"], "keys": ["life"], "per_arm": 1})
    assert r.status_code == 400 and "drawing" in r.json()["detail"]
    assert client.post("/api/experiments", json={"rid": run["id"], "keys": ["life"], "per_arm": 1, "force": True}).status_code == 200


def test_an_experiment_can_send_the_studio_way_alone_for_half_the_credits(client, photos, monkeypatch):
    """Checking a fix needs the studio's pictures, not the comparison: a third mug experiment would have paid 21 of its
    42 credits for plain-way pictures nobody needed (2026-12-12)."""
    from app import regions as _rg; monkeypatch.setattr(_rg, "looks_drawn", lambda p: False)   # (the test photo is a drawing)
    run = _listing(client, photos)
    pv = client.post("/api/experiments/preview", json={"rid": run["id"], "keys": ["life", "step0"], "arms": ["studio"]}).json()["prompts"]
    assert [p["arm"] for p in pv] == ["studio", "studio"]
    r = client.post("/api/experiments", json={"rid": run["id"], "keys": ["life", "step0"], "per_arm": 1, "arms": ["studio"]})
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) == 2
    both = client.post("/api/experiments", json={"rid": run["id"], "keys": ["life"], "per_arm": 1}).json()
    assert len(both["items"]) == 2                                        # both ways, as before
    assert client.post("/api/experiments", json={"rid": run["id"], "keys": ["life"], "per_arm": 1, "arms": []}).status_code == 400
