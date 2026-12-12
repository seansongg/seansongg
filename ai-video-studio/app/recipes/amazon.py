"""Amazon listing and A+ content: scenes, takes, review actions and the listing video."""
import asyncio
import os
import re
import shutil
import traceback

import tempfile
from pathlib import Path

from .. import aplus, assets, direction, lessons, listing, products, promptlint, regions, review, store, metrics
from .core import _own_text, _product_text
from .. import recipes  # the package: names other parts or tests may swap are read from it when used
from .core import ACT, _tasks, _save, Ctx, _run_lock, _once, get_run, precheck


def _about(f: dict) -> str:
    """What the run's product is, for choosing the lessons that can apply to it (no latch lessons for a mug). The
    shots count too: a close-up of "the brass buckle" says the bag has polished metal even with no card."""
    shots = " ".join(sh.get("text") or "" for sh in f.get("_shots") or [])
    return lessons.about(f.get("product_name"), products.get(f.get("product_card"))) + " " + shots.lower()


APLUS_ORDER = ["header", "tile1", "tile2", "tile3", "highlight", "copy"]


def build_aplus(run: dict) -> None:
    """(Re)build every A+ image and the copy sheet from the run's fields. Local, free."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    pic = lambda k: Path(assets.get(f[k])["path"]) if f.get(k) else None
    header_src = pic("aplus_header_photo")
    sources = {
        "header": header_src,
        "tile1": pic("aplus_tile1_photo"),
        "tile2": pic("aplus_tile2_photo"),
        "tile3": pic("aplus_tile3_photo"),
        "highlight": pic("aplus_highlight_photo"),
    }
    labels = {"header": "A+ header 970x600", "tile1": "A+ feature 1 (300x300)", "tile2": "A+ feature 2 (300x300)",
              "tile3": "A+ feature 3 (300x300)", "highlight": "A+ highlights image (300x300)"}
    files, all_checks, made = {}, [], {}
    for n, slot in enumerate(APLUS_ORDER[:-1], 1):
        w, h = aplus.SIZES["header" if slot == "header" else "highlight" if slot == "highlight" else "tile"]
        w, h = w * aplus.SCALE, h * aplus.SCALE
        src = sources[slot]
        if src is None and slot == "header":
            raise ValueError("Add a header photo (a wide scene works best).")
        img = aplus.fit(src, w, h) if src else aplus.product_tile(st, product, w, h)
        made[slot] = img
        fd, tmp = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        size = aplus.save_jpeg(img, Path(tmp))
        checks = aplus.image_checks(img, size, labels[slot])
        a = assets.register(Path(tmp), origin=f"run:{run['id']}")
        files[slot] = f"{n:02d}_{slot}.jpg"
        run["outputs"] = [o for o in run["outputs"] if o.get("slot") != slot] + [
            {"label": labels[slot], "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks}]
        all_checks += [c for c in checks if c["level"] != "ok"]
    # every picture the page will show, with the product photo standing in for empty ones
    shown = {k: f.get(k) or f["product_photo"] for k in ("aplus_header_photo", "aplus_tile1_photo", "aplus_tile2_photo",
                                                          "aplus_tile3_photo", "aplus_highlight_photo")}
    names = {"aplus_header_photo": "header", "aplus_tile1_photo": "feature 1", "aplus_tile2_photo": "feature 2",
             "aplus_tile3_photo": "feature 3", "aplus_highlight_photo": "highlights"}
    by = {}
    for k, aid in shown.items():
        by.setdefault(aid, []).append(names[k])
    for aid, where in by.items():
        if len(where) > 1:
            all_checks.append({"level": "warn", "text": f"The same picture appears in {', '.join(where)}; shoppers see it twice. Use a different photo."})
    bullets = _lines(f.get("aplus_bullets"))
    copy_checks = aplus.copy_checks(f, bullets, lambda texts: products.fact_checks(texts, products.get(f.get("product_card"))))
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    Path(tmp).write_text(aplus.copy_sheet(f, bullets, files))
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if o.get("slot") != "copy"] + [
        {"label": "A+ copy sheet (paste into A+ Content Manager)", "url": a["url"], "job": None, "slot": "copy",
         "asset": a["id"], "checks": copy_checks + all_checks}]
    pv = aplus.preview(st, made, f, bullets)
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    pv.save(tmp, quality=88)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if not o.get("preview")] + [
        {"label": "A+ page preview (how it reads on Amazon; not for upload)", "url": a["url"], "job": None, "preview": True, "asset": a["id"]}]
    rank = {k: i for i, k in enumerate(APLUS_ORDER)}
    run["outputs"] = sorted(run["outputs"], key=lambda o: -1 if o.get("preview") else rank.get(o.get("slot"), 99))
    _save(run)


async def run_amazon_aplus(ctx: Ctx, f: dict) -> None:
    s = ctx.step("Module images (no text in them) and the copy sheet")
    await asyncio.to_thread(build_aplus, ctx.run)
    copy = next(o for o in ctx.run["outputs"] if o.get("slot") == "copy")
    imgs = [c for o in ctx.run["outputs"] if o.get("slot") not in (None, "copy") for c in o["checks"] if c["level"] != "ok"]
    ctx.done(s, _report(copy["checks"] + imgs))
    if any(c["level"] == "block" for c in copy["checks"]):
        ctx.run["error"] = "Amazon would reject some of the copy: see the notes, fix the fields and run again."
        ctx.save()



def _lines(text: str) -> list[str]:
    return [x.strip(" -•\t") for x in (text or "").splitlines() if x.strip(" -•\t")]


def _features(text: str) -> list[dict]:
    out = []
    for ln in _lines(text):
        t, _, b = ln.partition(":")
        cap = lambda x: x[:1].upper() + x[1:]
        out.append({"title": cap(t.strip()), "body": cap(b.strip())})
    return out


def _size(text: str) -> list[str]:
    """'19 x 12 x 7 cm' -> ['19 cm', '12 cm', '7 cm'] (width, depth, height as written)."""
    unit = (re.search(r"[a-zA-Z\"]+\s*$", text or "") or [""])[0].strip()
    nums = re.findall(r"\d+(?:[.,]\d+)?", text or "")
    return [f"{n} {unit}".strip() for n in nums[:3]]


def _report(lines: list[dict]) -> str:
    mark = {"ok": "OK", "warn": "Check", "block": "Fix", "info": "Note"}
    return " | ".join(f"{mark.get(c['level'], c['level'])}: {c['text']}" for c in lines)


LISTING_LOOK = listing.DEFAULT_LOOK

# One listing = up to five slots. Each slot can be recomposed on its own (text changes, free) and the
# generated scenes behind it can be redone one at a time.
SLOTS = {"main": "Main image", "benefits": "Benefits", "layers": "Inside view", "lifestyle": "Lifestyle",
         "steps": "How to use", "size": "Size"}
SLOT_FIELDS = {
    "main": [],
    "benefits": ["features", "feat_headline", "feat_sub", "feat_footer"],
    "layers": ["layers", "layers_headline", "layers_footer"],
    "lifestyle": ["life_headline", "life_line"],
    "steps": ["steps_headline", "steps_sub", "steps", "steps_closing", "steps_footnote"],
    "size": ["size", "size_headline", "size_note"],
}
SCENE_SLOT = {"life": "lifestyle", "step0": "steps", "step1": "steps", "step2": "steps"}


def _style(brand: dict, logo) -> listing.Style:
    fonts = {}
    for k in ("display", "text"):
        aid = brand.get(f"font_{k}")
        if aid:
            try:
                fonts[k] = assets.get(aid)["path"]
            except Exception:  # noqa: BLE001 - a deleted font falls back to the bundled one
                pass
    return listing.Style(brand, logo, fonts)


def _person_for(key: str | None, f: dict) -> str | None:
    """The person reference to send for this picture. Never the picture being remade itself: given its own
    picture as a reference, the model hands back a near copy (2026-12-08)."""
    pr = f.get("person_ref")
    if not pr or (key and (f.get("_scenes") or {}).get(key) == pr):
        return None
    return pr


def _scene_prompt(key: str, f: dict, brand: dict) -> str:
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    card = products.get(f.get("product_card"))
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    exact = "The product exactly as in the reference image: same shape, colour, materials and details. No text, no logos, no watermarks."
    person = ("Any hands or arms belong to the same person as in the person reference photo: same skin tone, build, "
              "wearing exactly what they wear there, the same sleeves or bare arms (no other clothes). Unless the step happens "
              "elsewhere, it is the same room, table and light as in that photo." if _person_for(key, f) else "")
    facts = products.facts_for(card, f.get("product_name"), with_refs=products.refs(card) if card else None)
    skip = ()
    if key == "life":
        head = f"{name} in a calm, well-styled home setting where it would really be used, seen whole."
        if not (people or person):
            # the room shot shows the product on its own unless someone was asked for (a person reference, the brand's
            # people, the run's own words): a hand with a ring reached into one from the look's "well-kept hands"
            head += " No people in view."
            skip = ("hands",)
    else:
        c = _lines(f.get("steps"))[int(key[-1])]
        head = (f"One single photograph, not a collage or split screen, with no captions, labels or any text. It shows "
                f"this step, with only neat, well-kept hands in view: {c} If the step is about the {direction.bare(name)}, it is exactly the product in "
                f"the reference. If the step is about something else, show that thing and leave the product out. "
                f"Natural light.")      # no examples named: "(a car door, a phone)" here invited a car (2026-12-11)
    # (priority, text): 0 never dropped; higher numbers go first when the prompt is too long
    return _fit_prompt([(0, head), (3, look), (2, people), (0, exact), (1, lessons.guards(f.get("product_card"), skip=skip, text=_about(f))),
                        (0, person), (0, facts)])


PROMPT_MAX = 2900     # Runway's limit is 3000 characters; keep a margin


def _fit_prompt(parts: list[tuple[int, str]]) -> str:
    """Join prompt parts in order; when too long, drop the lowest-priority parts first (higher number = drop
    sooner) so the step, the product facts and the person never get cut."""
    keep = [p for p in parts if p[1]]
    while len(" ".join(t for _, t in keep)) > PROMPT_MAX and any(pr > 0 for pr, _ in keep):
        worst = max(range(len(keep)), key=lambda i: keep[i][0])
        pr, text = keep[worst]
        cut = text.rstrip().rfind(". ", 0, len(text.rstrip()) - 1)
        if cut > 0 and ": " in text[:cut]:
            # a list of sentences (the lessons) loses its last one first, not all at once: a full card dropped every
            # lesson, the hard-won product ones included (2026-12-09)
            keep[worst] = (pr, text[:cut + 1])
        else:
            keep.pop(worst)
    return " ".join(t for _, t in keep)[:PROMPT_MAX]


def _scene_refs(f: dict, key: str | None = None) -> list[dict]:
    """The product photo plus the product card's part close-ups."""
    card = products.get(f.get("product_card"))
    refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + \
        [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(card)]
    pr = _person_for(key, f)
    if pr:     # the same person in every scene of a set: hands, skin, watch, sleeves
        refs.append({"asset": pr, "tag": "person", "person": True})
    return refs


def _checks(texts: list[str], f: dict) -> list[dict]:
    card = products.get(f.get("product_card"))
    return listing.text_checks(texts) + products.fact_checks(texts, card) + products.care_checks(texts, f.get("product_name"), card)


def _slot_texts(slot: str, f: dict) -> list[str]:
    if slot == "benefits":
        return [f.get("feat_headline", ""), f.get("feat_sub", ""), f.get("feat_footer", "")] + \
               [x["title"] + " " + x["body"] for x in _features(f.get("features"))]
    if slot == "layers":
        return [f.get("layers_headline", ""), f.get("layers_footer", "")] + \
               [x["title"] + " " + x["body"] for x in _features(f.get("layers"))]
    if slot == "lifestyle":
        return [f.get("life_headline", ""), f.get("life_line", "")]
    if slot == "steps":
        return [f.get("steps_headline", ""), f.get("steps_sub", ""), f.get("steps_closing", "")] + _lines(f.get("steps"))
    return []


def compose(slot: str, f: dict, scenes: dict, st: listing.Style):
    """Build one slot's image. Returns (PIL image, checks). Raises ValueError when it can't."""
    name = f["product_name"].strip()
    photo = assets.get(f["product_photo"])
    checks = _checks(_slot_texts(slot, f), f)
    if slot == "main":
        img, notes = listing.main_image(Path(photo["path"]))
        return img, listing.main_checks(img, notes, bool((photo.get("origin") or "").startswith("job_")))
    if slot == "benefits":
        feats = _features(f.get("features"))
        if not feats:
            raise ValueError("Add at least one benefit.")
        img = listing.features(Path(photo["path"]), st, f.get("feat_headline") or name, f.get("feat_sub", ""),
                               feats, f.get("feat_footer", ""))
        if len(feats) > 3:
            checks.append({"level": "warn", "text": f"{len(feats)} benefits: three read better on a phone; move the rest to the bullet points."})
        return img, checks + listing.phone_check(st)
    if slot == "layers":
        items = _features(f.get("layers"))
        if len(items) < 2:
            raise ValueError("List at least two layers, outside first.")
        img = listing.layers(st, f.get("layers_headline") or "What's inside", "", items, f.get("layers_footer", ""))
        chk = [] if any(listing.layer_kind(x["title"]) == "mesh" for x in items) else \
            [{"level": "info", "text": "No layer reads as shielding (shield, signal, Faraday, lining...), so no signal is drawn."}]
        return img, checks + chk + listing.phone_check(st)
    if slot == "lifestyle":
        if not scenes.get("life"):
            raise ValueError("No lifestyle picture yet: add one or generate a scene.")
        img = listing.lifestyle(Path(assets.get(scenes["life"])["path"]), st, f.get("life_headline") or name,
                                f.get("life_line", ""))
        return img, checks + listing.phone_check(st)
    if slot == "steps":
        caps = _lines(f.get("steps"))[:3]
        pics = [scenes.get(f"step{i}") for i in range(len(caps))]
        if not caps or not all(pics):
            raise ValueError("Each step needs a picture: add photos or generate the scenes.")
        img = listing.steps([Path(assets.get(a)["path"]) for a in pics], st, f.get("steps_headline") or "How it works",
                            f.get("steps_sub", ""), caps, f.get("steps_closing", ""), f.get("steps_footnote", ""))
        return img, checks + listing.phone_check(st)
    if slot == "size":
        size = _size(f.get("size", ""))
        if len(size) < 2:
            raise ValueError("Write the size as W x D x H, e.g. 19 x 12 x 7 cm.")
        src = assets.get(f.get("size_photo") or f["product_photo"])
        img = listing.dimensions(Path(src["path"]), st, size[0], size[2] if len(size) > 2 else size[1],
                                 size[1] if len(size) > 2 else "", f.get("size_headline", ""), f.get("size_note", ""))
        return img, checks + [{"level": "info", "text": "Width, height and depth are read in the order written: W x D x H."}]
    raise ValueError("Unknown slot.")


def _store_slot(run: dict, slot: str, img, checks: list[dict], save: bool = True) -> dict:
    """Save the image as an asset and put it in the run's outputs, replacing that slot's previous image."""
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(tmp, quality=93, subsampling=0)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    entry = {"label": SLOTS[slot], "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks}
    outs = [o for o in run["outputs"] if o.get("slot") != slot]
    outs.append(entry)
    order = run["fields"].setdefault("_order", [])
    if slot not in order:
        order.append(slot)
    run["outputs"] = sorted(outs, key=lambda o: order.index(o["slot"]) if o.get("slot") in order else 99)
    for n, o in enumerate(run["outputs"], 1):
        if o.get("slot"):
            o["label"] = f"{n} {SLOTS[o['slot']]}"
    if save:
        _save(run)
    return entry


async def run_amazon_listing(ctx: Ctx, f: dict) -> None:
    project = f.get("project_code", "")
    brand, logo = ctx.act["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    on = lambda k: f.get(k, True) is not False
    # the inside view drew a key box's shielding layers for any product (grey slabs for a mug): only when it is turned
    # on, or its layers were written (2026-12-11)
    layers_on = f.get("make_layers") is True or (f.get("make_layers") is None and bool(_features(f.get("layers"))))
    want = ["main"] + [k for k, t in (("benefits", "make_benefits"), ("layers", "make_layers"), ("lifestyle", "make_lifestyle"),
                                      ("steps", "make_steps"), ("size", "make_size")) if (layers_on if k == "layers" else on(t))]
    caps = _lines(f.get("steps"))[:3] if "steps" in want else []

    s = ctx.step("Check the wording")
    words = _checks(sum((_slot_texts(k, f) for k in want), []), f)
    ctx.done(s, _report(words) if words else "No risky claims found.")

    scenes = {"life": f.get("lifestyle_photo") if "lifestyle" in want else None}
    for i in range(3):
        scenes[f"step{i}"] = f.get(f"step{i + 1}_photo")
    f["_scenes"] = scenes
    if f.get("generate_scenes"):
        keys = (["life"] if "lifestyle" in want and not scenes["life"] else []) + \
               [f"step{i}" for i in range(len(caps)) if not scenes[f"step{i}"]]
        if keys:
            s = ctx.step(f"{len(keys)} scene(s) with the product as reference")
            precheck([_scene_prompt(k, f, brand) for k in keys])      # all of them before the first is paid for
            jobs = [ctx.add_job(s, await ctx.act["images"](_scene_prompt(k, f, brand), refs=_scene_refs(f, k), aspect="1:1",
                                                            project_code=project, board=f.get("board") or None))
                    for k in keys]
            done = await ctx.wait([j["id"] for j in jobs])
            for k, j in zip(keys, done):
                scenes[k] = j["inputs"]["result_asset"]["id"]
                metrics.log("made", rid=ctx.run["id"], key=k, asset=scenes[k], **metrics.job_info(j["id"]),
                            source="run", used=True)
            ctx.save()
            ctx.done(s)

    titles = {"main": "Main image: product on pure white", "benefits": "Benefits image", "layers": "Inside view (layers)", "lifestyle": "Lifestyle image",
              "steps": "How-to steps image", "size": "Size image"}
    # a section that is switched on but has nothing written is not made; one line says which, instead of the
    # benefits image alone reporting "Fix: add at least one benefit" while the others were skipped silently
    empty = {"benefits": not _features(f.get("features")), "lifestyle": not scenes["life"],
             "steps": not (caps and all(scenes[f"step{i}"] for i in range(len(caps)))),
             "size": not f.get("size"), "layers": not f.get("layers")}
    skipped = [titles[k] for k in want if empty.get(k)]
    for slot in want:
        if empty.get(slot):
            continue
        s = ctx.step(titles[slot])
        try:
            img, checks = await asyncio.to_thread(compose, slot, f, scenes, st)
            _store_slot(ctx.run, slot, img, checks, save=False)
            ctx.save()
            ctx.done(s, _report(checks) if checks else "")
        except ValueError as e:
            ctx.done(s, f"Fix: {e}")
    if skipped:
        ctx.done(ctx.step("Not made: nothing written for them"), ", ".join(skipped))


def recompose(rid: str, slot: str, changes: dict) -> dict:
    """Apply text changes for one slot and rebuild only that image. Local, no credits."""
    with _run_lock(rid):   # each scene change reads and saves the run under its lock, so two at once can't undo each other
        run = get_run(rid)
        if run["recipe"] != "amazon_listing" or slot not in SLOTS:
            raise ValueError("This run has no such image.")
        f = run["fields"]
        mine = {k: str(v)[:2000] for k, v in (changes or {}).items() if k in SLOT_FIELDS[slot]}
        if mine:
            f.update(mine)
            _save(run)
    brand, logo = ACT["brand"](f.get("brand_kit"))
    img, checks = compose(slot, f, f.get("_scenes") or {}, _style(brand, logo))   # slow: built outside the lock
    with _run_lock(rid):
        run = get_run(rid)
        _store_slot(run, slot, img, checks)
    return run


async def _regen(rid: str, key: str, job_id: str, source: str = "new") -> None:
    waited = 0
    while waited < 1800:
        j = store.get_job(job_id)
        if j["status"] in ("succeeded", "failed", "cancelled"):
            break
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL
    run = get_run(rid)
    if j["status"] == "succeeded":
        new = j["inputs"]["result_asset"]["id"]
        r = await asyncio.to_thread(recipes._auto_review, run, key, new)
        if r and r.get("verdict") == "fail":   # never swap a picture that failed its checks in on its own
            metrics.log("fixed" if source == "fix" else "made", rid=rid, key=key, asset=None if source == "fix" else new,
                        **metrics.job_info(job_id), source=source, used=False)
            with _run_lock(rid):
                run = get_run(rid)
                run["fields"].setdefault("_busy", {}).pop(key, None)
                t = run["fields"].setdefault("_takes", {}).setdefault(key, {"jobs": [], "assets": []})
                t["assets"] = [new] + [a for a in t.get("assets", []) if a != new]
                run["error"] = f"The new picture failed its check ({r.get('summary', '')[:160]}). Kept the current one; it is under Pick."
                _save(run)
            if source == "new":                       # kept under Pick either way; made once more if the kit says so
                await _retry_once(rid, key, r)
            return
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {}).pop(key, None)    # re-read after the check: clear the flag again
            scenes = run["fields"].setdefault("_scenes", {})
            if scenes.get(key):   # keep the earlier picture so the change can be undone
                hist = run["fields"].setdefault("_history", {}).setdefault(key, [])
                hist.append(scenes[key])
                del hist[:-10]
            scenes[key] = j["inputs"]["result_asset"]["id"]
            _save(run)
        metrics.log("fixed" if source == "fix" else "made", rid=rid, key=key, asset=scenes[key],
                    **metrics.job_info(job_id), source=source, used=True)
        try:
            await asyncio.to_thread(recompose, rid, SCENE_SLOT[key], {})
        except ValueError as e:
            with _run_lock(rid):
                run = get_run(rid)
                run["error"] = str(e)
                _save(run)
    else:
        metrics.log("failed", rid=rid, key=key, source=source, credits=metrics.job_credits(job_id) if j["status"] == "failed" and source == "fix" else 0)
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {}).pop(key, None)
            run["error"] = f"Picture change failed: {j.get('error') or j['status']}"
            _save(run)


async def _retry_once(rid: str, key: str, verdict: dict) -> bool:
    """With the brand kit's "make it again once" on, a new scene picture that failed its check is made once more
    with the same prompt, and only a passing one goes in: delivered pictures should all be right, not 4 of 6 (the
    paid mug experiment, 2026-12-11). Never more than one retry, and not past the account's credits."""
    run = get_run(rid)
    f = run["fields"]
    brand, _ = ACT["brand"](f.get("brand_kit"))
    if not brand.get("auto_retry"):
        return False
    try:
        _check_credits(SCENE_CREDITS)
        j = await ACT["images"](_scene_prompt(key, f, brand), refs=_scene_refs(f, key), aspect="1:1",
                                project_code=f.get("project_code", ""), board=f.get("board") or None)
    except ValueError as e:
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {}).pop(key, None)
            run["error"] = f"The new picture failed its check and couldn't be made again: {e}"[:300]
            _save(run)
        return True
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_busy", {})[key] = j["id"]
        run["error"] = f"The new picture failed its check ({(verdict.get('summary') or '')[:120]}); making it once more."
        _save(run)
    t = asyncio.create_task(_regen(rid, key, j["id"], "retry"))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return True


def track_scene_job(rid: str, key: str, job_id: str, source: str = "fix") -> dict:
    """Wait for a job that changes one picture (e.g. a partial fix), then rebuild its image."""
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT:
            raise ValueError("This run has no such picture.")
        run["fields"].setdefault("_busy", {})[key] = job_id
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_regen(rid, key, job_id, source))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


def _scene_label(key: str) -> str:
    return "Scene" if key == "life" else f"Step {int(key[-1]) + 1}"


def check_set(rid: str) -> dict:
    """Compare every picture of the listing with the others and the person reference (Claude, about $0.12)."""
    run = get_run(rid)
    f = run["fields"]
    scenes = {k: a for k, a in (f.get("_scenes") or {}).items() if a}
    if len(scenes) < 2:
        raise ValueError("There must be at least two pictures to compare.")
    items = [(_scene_label(k), a, _scene_what(k, f)) for k, a in scenes.items()]
    res = review.compare_set(items, f.get("person_ref"), products.get(f.get("product_card")))
    by_label = {_scene_label(k): k for k in scenes}
    res["by_key"] = {by_label[p["label"]]: {"same": p["same"], "differences": p["differences"]}
                     for p in res["pictures"] if p["label"] in by_label}
    res["assets"] = scenes
    res["person_ref"] = f.get("person_ref")
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"]["_set_review"] = res
        _save(run)
    return get_run(rid)


def _set_review_view(f: dict) -> dict | None:
    """The last set check, with pictures changed since then marked."""
    r = f.get("_set_review")
    if not r:
        return None
    now = {k: a for k, a in (f.get("_scenes") or {}).items() if a}
    changed = [k for k in now if r.get("assets", {}).get(k) != now[k]]
    return {"summary": r.get("summary", ""), "by_key": r.get("by_key", {}), "changed": changed,
            "stale": bool(changed) or r.get("person_ref") != f.get("person_ref")}


def set_person_ref(rid: str, key: str | None) -> dict:
    """Make one scene the person reference for the set (or clear it). Free."""
    with _run_lock(rid):
        run = get_run(rid)
        if key and not (run["fields"].get("_scenes") or {}).get(key):
            raise ValueError("That picture is empty.")
        run["fields"]["person_ref"] = run["fields"]["_scenes"][key] if key else None
        _save(run)
    return get_run(rid)


def undo_scene(rid: str, key: str) -> dict:
    """Put the previous picture back and rebuild its image. Local, no credits."""
    with _run_lock(rid):
        run = get_run(rid)
        hist = (run["fields"].get("_history") or {}).get(key) or []
        if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT or not hist:
            raise ValueError("There is no earlier picture to go back to.")
        if (run["fields"].get("_busy") or {}).get(key):
            raise ValueError("This picture is being changed; wait for it to finish.")
        run["fields"]["_scenes"][key] = hist.pop()
        _save(run)
    metrics.log("undone", rid=rid, key=key, asset=run["fields"]["_scenes"][key])
    return recompose(rid, SCENE_SLOT[key], {})


@_once(lambda rid, key, *a, **k: f"scene:{key}")
async def regenerate_scene(rid: str, key: str, count: int = 1) -> dict:
    """Make new scene pictures (about 7 credits each). One goes straight into the image; with several,
    they wait side by side until the user picks one."""
    run = get_run(rid)
    f = run["fields"]
    if run["recipe"] != "amazon_listing" or key not in SCENE_SLOT:
        raise ValueError("This run has no such scene.")
    if key.startswith("step") and int(key[-1]) >= len(_lines(f.get("steps"))):
        raise ValueError("There is no such step.")
    if (f.get("_busy") or {}).get(key):
        raise ValueError("This picture is already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    refs = _scene_refs(f, key)
    jobs = [await ACT["images"](_scene_prompt(key, f, brand), refs=refs, aspect="1:1",
                                project_code=f.get("project_code", ""), board=f.get("board") or None)
            for _ in range(count)]
    if count > 1:
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].setdefault("_busy", {})[key] = jobs[0]["id"]
            run["fields"].setdefault("_takes", {})[key] = {"jobs": [j["id"] for j in jobs], "assets": []}
            run["error"] = None
            _save(run)
        t = asyncio.create_task(_collect_takes(rid, key, [j["id"] for j in jobs]))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
        return run
    j = jobs[0]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_busy", {})[key] = j["id"]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_regen(rid, key, j["id"], "new"))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


async def _collect_takes(rid: str, key: str, job_ids: list[str]) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL
    run = get_run(rid)
    got = [j["inputs"]["result_asset"]["id"] for j in done if j and j["status"] == "succeeded"]
    for j in done:
        if j and j["status"] == "succeeded":
            metrics.log("made", rid=rid, key=key, asset=j["inputs"]["result_asset"]["id"], **metrics.job_info(j["id"]),
                        source="takes", used=False)
        else:
            metrics.log("failed", rid=rid, key=key, source="takes")
    verdicts = {}
    for a in got:
        r = await asyncio.to_thread(recipes._auto_review, run, key, a)
        verdicts[a] = (r or {}).get("verdict")
    got.sort(key=lambda a: {"pass": 0, None: 1, "fail": 2}.get(verdicts[a], 1))   # passing pictures first
    with _run_lock(rid):   # re-read: the reviews take minutes, and the user may have changed other pictures meanwhile
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_busy", {}).pop(key, None)
        f.setdefault("_takes", {})[key] = {"jobs": job_ids, "assets": got}
        if not got:
            run["error"] = "None of the new pictures came through."
        elif len(got) < len(job_ids):
            run["error"] = f"{len(job_ids) - len(got)} of {len(job_ids)} new pictures failed; pick from the rest."
        _save(run)


SCENE_CREDITS = 7


def _copy_of(asset_id: str, rid: str, key: str) -> str | None:
    """Which existing picture a new one nearly copies (the one in use, the person reference), if any."""
    try:
        f = get_run(rid)["fields"]
        new = assets.get(asset_id)["path"]
        for what, other in (("the picture in use", (f.get("_scenes") or {}).get(key)), ("the person reference", f.get("person_ref"))):
            if other and other != asset_id and regions.near_copy(new, assets.get(other)["path"]):
                return what
    except Exception:  # noqa: BLE001
        return None
    return None


def _check_credits(needed: float) -> None:
    """Refuse a batch the account can't pay for, before anything is sent (a half-made batch wastes credits)."""
    have = ACT["credits"]() if "credits" in ACT else None
    if have is not None and have < needed:
        raise ValueError(f"This needs about {needed:.0f} credits but the Runway account has {have}. Add credits first; nothing was sent.")


def _ad_scene_prompt(key: str, f: dict, brand: dict) -> str:
    """A tall version of a checked listing scene, composed to carry ad words below the product."""
    name = f["product_name"].strip()
    what = _scene_what(key, f)
    head = (f"One vertical 9:16 photograph for a social ad, the same moment as the scene reference photo ({what}): the same "
            f"person, hands and sleeves, wearing what they wear there, the same room, table and light. Composed for words: the whole {name} sits in "
            "the upper half of the frame with space around it, and the lower third is a calm, empty stretch of the same table "
            "or floor with no objects, hands or text. A new photograph from a slightly higher, wider camera, not a stretched copy.")
    exact = "The product exactly as in the product reference image: same shape, colour, materials and details. No text, no logos."
    card = products.get(f.get("product_card"))
    facts = products.facts_for(card, f.get("product_name"), with_refs=products.refs(card) if card else None)
    return _fit_prompt([(0, head), (0, exact), (1, lessons.guards(f.get("product_card"), text=_about(f))), (0, facts)])


@_once(lambda rid, key, *a, **k: f"adscene:{key}")
async def make_ad_scene(rid: str, key: str, count: int = 1) -> dict:
    """Make tall ad versions of one listing scene (about 7 credits each). They join the scenes an ad batch can use."""
    run = get_run(rid)
    f = run["fields"]
    src = (f.get("_scenes") or {}).get(key)
    if run["recipe"] != "amazon_listing" or not src:
        raise ValueError("This picture is empty.")
    if (f.get("_ad_busy") or {}).get(key):
        raise ValueError("Ad versions of this picture are already being made.")
    count = max(1, min(4, int(count)))
    _check_credits(count * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    refs = [{"asset": f["product_photo"], "tag": "product", "person": False}] + \
        [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(products.get(f.get("product_card")))] + \
        [{"asset": src, "tag": "scene", "person": True}]
    jobs = [await ACT["images"](_ad_scene_prompt(key, f, brand), refs=refs, aspect="9:16",
                                project_code=f.get("project_code", ""), board=f.get("board") or None) for _ in range(count)]
    with _run_lock(rid):
        run = get_run(rid)
        run["fields"].setdefault("_ad_busy", {})[key] = [j["id"] for j in jobs]
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_collect_ad_scenes(rid, key, src, [j["id"] for j in jobs]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return get_run(rid)


async def _collect_ad_scenes(rid: str, key: str, src: str, job_ids: list[str], retry: bool = False) -> None:
    waited, done = 0, []
    while waited < 1800:
        done = [store.get_job(j) for j in job_ids]
        if all(j and j["status"] in ("succeeded", "failed", "cancelled") for j in done):
            break
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL
    new = []
    for j in done:
        if not (j and j["status"] == "succeeded"):
            metrics.log("failed", rid=rid, key=key, source="adscene")
            continue
        aid = j["inputs"]["result_asset"]["id"]
        copy = await asyncio.to_thread(regions.near_copy, assets.get(aid)["path"], assets.get(src)["path"])
        r = None if copy else await asyncio.to_thread(recipes._auto_review, get_run(rid), key, aid)
        new.append({"asset": aid, "from": key, "copy": copy, "verdict": (r or {}).get("verdict")})
        metrics.log("made", rid=rid, key=key, asset=aid, **metrics.job_info(j["id"]), source="adscene")
    f0 = get_run(rid)["fields"]
    brand, _ = ACT["brand"](f0.get("brand_kit"))
    if new and not retry and brand.get("auto_retry") and all(x["copy"] or x["verdict"] == "fail" for x in new):
        # every ad version failed its check: made once more, the failed ones kept but not offered (2026-12-11)
        try:
            _check_credits(SCENE_CREDITS)
            refs = [{"asset": f0["product_photo"], "tag": "product", "person": False}] + \
                [{"asset": r["asset"], "tag": r["tag"], "person": False} for r in products.refs(products.get(f0.get("product_card")))] + \
                [{"asset": src, "tag": "scene", "person": True}]
            j = await ACT["images"](_ad_scene_prompt(key, f0, brand), refs=refs, aspect="9:16",
                                    project_code=f0.get("project_code", ""), board=f0.get("board") or None)
        except ValueError:
            j = None
        if j:
            with _run_lock(rid):
                run = get_run(rid)
                run["fields"].setdefault("_ad_busy", {})[key] = [j["id"]]
                run["fields"].setdefault("_ad_scenes", []).extend({**x, "copy": x["copy"] or "failed its check"} for x in new)
                run["error"] = "The ad versions failed their check; making one more."
                _save(run)
            t = asyncio.create_task(_collect_ad_scenes(rid, key, src, [j["id"]], retry=True))
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
            return
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        f.setdefault("_ad_busy", {}).pop(key, None)
        f.setdefault("_ad_scenes", []).extend(new)
        bad = [x for x in new if x["copy"]]
        if not new:
            run["error"] = "None of the ad versions came through."
        elif bad:
            run["error"] = f"{len(bad)} ad version(s) came back as a stretched copy of the original and won't be offered."
        _save(run)


def _plain_prompt(key: str, f: dict, brand: dict) -> str:
    """What a general tool would be asked: the step, the look and the product photo, nothing the studio learned."""
    name = f["product_name"].strip()
    look = (f.get("look") or brand.get("scene_look") or LISTING_LOOK).strip().rstrip(".") + "."
    if key == "life":
        head = f"{name} in a calm, well-styled home setting where it would really be used, seen whole."
    else:
        head = f"A photograph of this step, hands only, no text: {_lines(f.get('steps'))[int(key[-1])]}"
    return _fit_prompt([(0, head), (0, look), (0, "The product as in the reference image.")])


# the studio way against the plain way; one alone to check a fix without paying for the comparison (2026-12-12)
ARMS = ("studio", "plain")
DRAWN = ("The product picture looks like a drawing, not a photo: the pictures will copy its drawn shape and shading "
         "whatever the words say. Use a real photo of the product.")


def experiment_preview(rid: str, keys: list[str], arms: tuple = ARMS) -> list[dict]:
    """The exact prompts an experiment would send, each with the prompt checks' notes. Free: nothing is sent. A car
    appeared in 4 of 6 paid pictures from sentences that could have been read first (2026-12-11)."""
    run = get_run(rid)
    f = run["fields"]
    if run["recipe"] != "amazon_listing":           # checked first: other runs have no scenes to build (a 500 before)
        raise ValueError("Experiments run on a listing.")
    steps = _lines(f.get("steps"))
    keys = [k for k in keys if k in SCENE_SLOT and (k == "life" or int(k[-1]) < len(steps))]
    brand, _ = ACT["brand"](f.get("brand_kit"))
    own, product = _own_text(f), _product_text(f)
    # the reference is read too, not only the words: every prompt says "exactly as in the reference image"
    drawn = [DRAWN] if f.get("product_photo") and regions.looks_drawn(assets.get(f["product_photo"])["path"]) else []
    out = []
    for k in keys:
        for arm in [a for a in ARMS if a in arms]:
            prompt = _scene_prompt(k, f, brand) if arm == "studio" else _plain_prompt(k, f, brand)
            out.append({"key": k, "arm": arm, "prompt": prompt, "notes": promptlint.check(prompt, own, product=product) + drawn})
    return out


async def start_experiment(rid: str, keys: list[str], per_arm: int, force: bool = False, arms: tuple = ARMS) -> dict:
    """Make each scene the studio way and the plain way, per_arm pictures each. They never replace pictures in use.
    Refused while a prompt has a problem the checks find, unless force: the money goes only on prompts read first."""
    if not force:
        bad = [p for p in experiment_preview(rid, keys, arms) if p["notes"]]
        if bad:
            raise ValueError("Nothing was sent: a prompt has a problem. " + "; ".join(
                f"{p['key']} ({p['arm']}): {p['notes'][0]}" for p in bad[:3]))
    run = get_run(rid)
    f = run["fields"]
    steps = _lines(f.get("steps"))
    if run["recipe"] != "amazon_listing":
        raise ValueError("Experiments run on a listing.")
    keys = [k for k in keys if k in SCENE_SLOT and (k == "life" or int(k[-1]) < len(steps))]
    if not keys:
        raise ValueError("Pick at least one picture to test.")
    per_arm = max(1, min(4, int(per_arm)))
    n_arms = len([a for a in ARMS if a in arms])
    if not n_arms:
        raise ValueError("Pick the studio way, the plain way or both.")
    _check_credits(len(keys) * n_arms * per_arm * SCENE_CREDITS)
    brand, _ = ACT["brand"](f.get("brand_kit"))
    # sent as part of this run, so the check at sending is the one the preview showed: outside a run the picture route
    # reads a prompt as all the person's own words, and refused a studio sentence the preview had passed (2026-12-12)
    recipes.core.RUN.set(rid)
    jobs = []
    for k in keys:
        for arm in [a for a in ARMS if a in arms]:
            prompt = _scene_prompt(k, f, brand) if arm == "studio" else _plain_prompt(k, f, brand)
            refs = _scene_refs(f, k) if arm == "studio" else [{"asset": f["product_photo"], "tag": "product", "person": False}]
            for _ in range(per_arm):
                j = await ACT["images"](prompt, refs=refs, aspect="1:1", project_code=f.get("project_code", ""),
                                        board=f.get("board") or None)
                jobs.append({"job": j["id"], "key": k, "arm": arm})
    exp = metrics.new_experiment(rid, keys, per_arm, jobs)
    t = asyncio.create_task(_collect_experiment(exp["id"]))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return metrics.view(exp)


async def _collect_experiment(eid: str) -> None:
    waited = 0
    while waited < 1800:
        exp = metrics.get_experiment(eid)
        pending = [i for i in exp["items"] if i["status"] == "making"]
        if not pending:
            return
        changed = {}
        for i in pending:
            j = store.get_job(i["job"])
            if j and j["status"] in ("succeeded", "failed", "cancelled"):
                changed[i["n"]] = j
        if changed:
            def fn(e):
                for i in e["items"]:
                    j = changed.get(i["n"])
                    if j:
                        i["status"] = "ready" if j["status"] == "succeeded" else "failed"
                        i["asset"] = j["inputs"]["result_asset"]["id"] if j["status"] == "succeeded" else None
                        if i["asset"]:
                            i["copy_of"] = _copy_of(i["asset"], e["rid"], i["key"])
                        metrics.log("made" if i["asset"] else "failed", rid=e["rid"], key=i["key"], asset=i["asset"],
                                    credits=metrics.job_credits(i["job"]) if i["asset"] else 0, source="experiment", arm=i["arm"])
            metrics.update_experiment(eid, fn)
            continue
        await asyncio.sleep(recipes.POLL)
        waited += recipes.POLL


def _scene_what(key: str, f: dict) -> str:
    if key == "life":
        return f"{f.get('product_name', 'the product')} in a home setting"
    steps = _lines(f.get("steps"))
    i = int(key[-1])
    return f"how-to step {i + 1}: {steps[i]}" if i < len(steps) else "a how-to step"


def _auto_review(run: dict, key: str, asset_id: str) -> dict | None:
    """Review a new picture when the brand kit turns automatic review on and Claude is set up."""
    brand, _ = ACT["brand"](run["fields"].get("brand_kit"))
    if not (brand.get("auto_review") and review.available()):
        return None
    try:
        return review_scene(run["id"], key, asset_id)
    except (RuntimeError, ValueError) as e:
        return {"verdict": None, "summary": str(e)}


def review_scene(rid: str, key: str, asset_id: str) -> dict:
    run = get_run(rid)
    f = run["fields"]
    pid = f.get("product_card")
    r = review.review(asset_id, f.get("product_photo"), products.get(pid), pid, _scene_what(key, f), f.get("person_ref"))
    metrics.review_event(asset_id, r)
    return r


def pick_take(rid: str, key: str, asset_id: str) -> dict:
    """Use one of the new pictures; the one it replaces can be brought back with Undo. Local, no credits."""
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        takes = ((f.get("_takes") or {}).get(key) or {}).get("assets") or []
        if asset_id not in takes:
            raise ValueError("That picture is not one of the new ones.")
        scenes = f.setdefault("_scenes", {})
        if scenes.get(key) and scenes[key] != asset_id:
            hist = f.setdefault("_history", {}).setdefault(key, [])
            hist.append(scenes[key])
            del hist[:-10]
        scenes[key] = asset_id
        f["_takes"][key]["picked"] = asset_id
        _save(run)
    metrics.log("used", rid=rid, key=key, asset=asset_id)
    return recompose(rid, SCENE_SLOT[key], {})


LISTING_MUSIC = ("Calm, refined instrumental for a premium home product: soft felt piano, warm analog pads, "
                 "gentle pulse, 85 BPM, understated and hopeful, no vocals")


async def _make_video(rid: str, formats: list[str], music_job: str | None) -> None:
    run = get_run(rid)
    f = run["fields"]
    try:
        music = None
        if music_job:
            waited = 0
            while waited < 900:
                j = store.get_job(music_job)
                if j["status"] in ("succeeded", "failed", "cancelled"):
                    break
                await asyncio.sleep(recipes.POLL)
                waited += recipes.POLL
            if j["status"] == "succeeded":
                music = Path(assets.get(j["inputs"]["result_asset"]["id"])["path"])
        brand, logo = ACT["brand"](run["fields"].get("brand_kit"))
        st = _style(brand, logo)
        by = {o["slot"]: Path(assets.get(o["asset"])["path"]) for o in run["outputs"] if o.get("slot") and o.get("asset")}
        order = listing.video_order(list(by))
        imgs = [by[k] for k in order]
        scene = (f.get("_scenes") or {}).get("life")
        opener = Path(assets.get(scene)["path"]) if scene and order and order[0] == "lifestyle" else None
        if opener:   # the opening shot replaces the lifestyle slide (same scene, with its headline faded in)
            order = order[1:]
            imgs = [by[k] for k in order]
        durs = _video_durations(f, order)
        vids = []
        for fmt in formats:
            fd, tmp = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)
            work = Path(tempfile.mkdtemp())
            secs = await asyncio.to_thread(listing.slideshow, imgs, st, fmt, Path(tmp), music, work,
                                           durs, 0.6, f.get("video_end_line", ""), opener,
                                           (f.get("life_headline", ""), f.get("life_line", "")),
                                           Path(assets.get(f["video_end_photo"])["path"]) if f.get("video_end_photo") else None)
            shutil.rmtree(work, ignore_errors=True)
            a = assets.register(Path(tmp), origin=f"run:{rid}")
            vids.append({"format": fmt, "url": a["url"], "asset": a["id"], "seconds": round(secs, 1)})
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"]["_videos"] = vids
            run["fields"].pop("_video_busy", None)
            if music_job and not music:
                run["error"] = "The music didn't come through, so the video is silent."
            _save(run)
    except Exception as e:  # noqa: BLE001 - report on the run instead of losing it
        with _run_lock(rid):
            run = get_run(rid)
            run["fields"].pop("_video_busy", None)
            run["error"] = f"Video failed: {e}"[:400]
            _save(run)
        traceback.print_exc()


def _video_durations(f: dict, order: list[str]) -> list[float]:
    """Each slide stays up long enough to read its words; the main image (no text) is short."""
    return [2.4 if k == "main" else listing.read_seconds(_slot_texts(k, f)) for k in order]


def video_plan(run: dict) -> tuple[list[str], list[float], bool]:
    f = run["fields"]
    slots = [o["slot"] for o in run["outputs"] if o.get("slot") and o.get("asset")]
    order = listing.video_order(slots)
    opener = bool((f.get("_scenes") or {}).get("life")) and order[:1] == ["lifestyle"]
    if opener:
        order = order[1:]
    return order, _video_durations(f, order), opener


@_once("video")
async def make_video(rid: str, formats: list[str], with_music: bool = True) -> dict:
    """Turn the listing's images into a short video (local), with a generated music bed (~6 credits)."""
    run = get_run(rid)
    if run["recipe"] != "amazon_listing" or not any(o.get("slot") for o in run["outputs"]):
        raise ValueError("This run has no listing images yet.")
    if run["fields"].get("_video_busy"):
        raise ValueError("The video is already being made: wait for it to finish.")
    formats = [x for x in formats if x in listing.VIDEO_FORMATS] or ["16:9"]
    order, durs, opener = video_plan(run)
    music_job = None
    if with_music:
        j = await ACT["audio"]("music", prompt=LISTING_MUSIC, duration=round(listing.video_seconds(durs, opener) + 1),
                               instrumental=True, project_code=run["fields"].get("project_code", ""))
        music_job = j["id"]
    with _run_lock(rid):   # the music request took a while: save on top of the run as it is now
        run = get_run(rid)
        run["fields"]["_video_busy"] = True
        run["error"] = None
        _save(run)
    t = asyncio.create_task(_make_video(rid, formats, music_job))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return run


def reorder(rid: str, order: list[str]) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        have = [o["slot"] for o in run["outputs"] if o.get("slot")]
        if sorted(order) != sorted(have):
            raise ValueError("The order must list every image once.")
        run["fields"]["_order"] = order
        run["outputs"] = sorted(run["outputs"], key=lambda o: order.index(o["slot"]) if o.get("slot") in order else 99)
        for n, o in enumerate(run["outputs"], 1):
            if o.get("slot"):
                o["label"] = f"{n} {SLOTS[o['slot']]}"
        _save(run)
    return run
