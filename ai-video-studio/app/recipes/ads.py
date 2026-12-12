"""Social ads (one ad set with layouts, languages and a reel) and the ad batch."""
import asyncio
import os
import shutil
import json
import re
import tempfile
from pathlib import Path

from .. import assets, direction, perf, voice, lessons, listing, products, regions, review, social, store, translate
from .. import recipes  # the package: names other parts or tests may swap are read from it when used
from .core import ACT, _save, Ctx, _run_lock, get_run
from .templates import _url


def _ad_checks(texts: list[str], f: dict) -> list[dict]:
    """Claim checks for ad words: as for listings, except that offers ("Summer sale", "20% off") are allowed in ads."""
    card = products.get(f.get("product_card"))
    return listing.text_checks(texts, "ad") + products.fact_checks(texts, card) + products.care_checks(texts, f.get("product_name"), card)
from .amazon import _about, _lines, _report, LISTING_LOOK, _style, _scene_refs


SOCIAL_MUSIC = ("Short upbeat-but-refined instrumental for a premium product ad: clean pulse, warm synth, light "
                "percussion, 100 BPM, no vocals")


def _social_prompt(f: dict, brand: dict) -> str:
    name = direction.bare(f["product_name"])         # "It shows the a teal mug" (2026-12-09)
    people = listing.people_prompt(brand) if not f.get("people") else f["people"].strip().rstrip(".") + "."
    brief = (f.get("scene_brief") or "where it would really be used at home").strip().rstrip(".")
    card = products.get(f.get("product_card"))
    text = (f"Vertical photograph for a social media ad: {name}, {brief}. The product is seen whole and sharp, "
            "centred, entirely within the upper 45% of the frame and about a third of the frame wide; the lower half "
            "is calm, uncluttered surface or background (it will carry text). "
            f"{(f.get('look') or brand.get('scene_look') or LISTING_LOOK).strip().rstrip('.')}. {people} "
            "The product exactly as in the reference image: same shape, colour, materials and hardware. "
            "No text, no logos, no watermarks.")
    guards = lessons.guards(f.get("product_card"), text=_about(f))
    if guards:
        text += " " + guards
    facts = products.facts_for(card, f.get("product_name"), with_refs=products.refs(card) if card else None)
    if facts:
        text += " " + facts
    return text


def _guide_in(texts: list[str], info: dict) -> dict:
    """What an ad's guide checks need, kept with it so a changed guide re-checks it without remaking it."""
    return {"texts": [t for t in texts if t], "parts": info.get("parts") or {}, "size": info.get("size")}


def refresh_guide(run: dict) -> dict:
    """The run with every ad's brand-guide checks made against the guide as it is now. Setting a do-not-use word
    left ads made before it saying "All checks passed" (2026-12-10). Not saved: read each time it is shown."""
    outs = [o for o in run.get("outputs") or [] if o.get("guide_in")]
    held = [x for x in (run.get("fields") or {}).get("_held") or [] if x.get("guide_in")]
    if not outs and not held:
        return run
    try:
        brand, logo = ACT["brand"]((run.get("fields") or {}).get("brand_kit"))
    except Exception:  # noqa: BLE001 - a removed kit: leave the checks as they were made
        return run
    st, g = _style(brand, logo), social.guide(brand)
    tag = "Brand guide:"
    for o in outs:
        gi = o["guide_in"]
        o["checks"] = [c for c in o.get("checks") or [] if not c.get("text", "").startswith(tag)] + \
            social.guide_checks(g, gi["texts"], st, {"parts": gi["parts"], "size": gi["size"]})
    for x in held:
        gi = x["guide_in"]
        x["reasons"] = [r for r in x.get("reasons") or [] if not r.startswith(tag)] + \
            [c["text"] for c in social.guide_checks(g, gi["texts"], st, {"parts": gi["parts"], "size": gi["size"]})]
    return run


def _store_social(run: dict, slot: str, label: str, img, checks: list[dict], extra: dict | None = None) -> dict:
    fd, tmp = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    img.save(tmp, quality=93, subsampling=0)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    entry = {"label": label, "url": a["url"], "job": None, "slot": slot, "asset": a["id"], "checks": checks, **(extra or {})}
    run["outputs"] = [o for o in run["outputs"] if o.get("slot") != slot] + [entry]
    _save(run)
    return entry


async def run_social_ads(ctx: Ctx, f: dict) -> None:
    brand, logo = ctx.act["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    pid = f.get("product_card")
    texts = [f.get("ad_headline", ""), f.get("ad_sub", ""), f.get("ad_offer", "")]
    s = ctx.step("Check the wording")
    words = _ad_checks(texts, f)
    if len((f.get("ad_headline") or "").split()) > 9:
        words.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
    ctx.done(s, _report(words) if words else "No risky claims found.")

    product = Path(assets.get(f["product_photo"])["path"])
    scene = Path(assets.get(f["scene_photo"])["path"]) if f.get("scene_photo") else None
    if not scene and f.get("generate_scene"):
        s = ctx.step("Scene with the product as reference")
        j = ctx.add_job(s, await ctx.act["images"](_social_prompt(f, brand), refs=_scene_refs(f), aspect="9:16",
                                                    project_code=f.get("project_code", ""), board=f.get("board") or None))
        (j,) = await ctx.wait([j["id"]])
        aid = j["inputs"]["result_asset"]["id"]
        if brand.get("auto_review") and review.available():
            try:
                r = await asyncio.to_thread(review.review, aid, f["product_photo"], products.get(pid), pid,
                                            f"a social ad scene: {f.get('scene_brief') or 'the product in use'}")
            except RuntimeError as e:
                r = {"verdict": None, "summary": str(e)}
            if r.get("verdict") == "fail":
                ctx.output("Generated scene (failed its check, not used)", _url(j), j["id"])
                ctx.done(s, f"Failed check: {r.get('summary', '')}")
                raise ValueError("The generated scene failed its check, so no ads were made from it. "
                                 "Run again, or add your own scene photo.")
        scene = Path(assets.get(aid)["path"])
        f["_scene"] = aid
        ctx.done(s)

    f["_scene"] = f.get("_scene") or f.get("scene_photo") or None
    f["_box"] = _find_box(f) if scene is not None else None
    if scene is not None and not f["_box"] and review.available() and recipes._auto_claude():
        s = ctx.step("Find the product in the scene (Claude, about $0.02)")
        f["_box"] = await asyncio.to_thread(review.locate, scene, product, f["product_name"].strip())
        ctx.done(s, "Found it: the photo can fill the frame." if f["_box"] else "Not found: the whole photo is shown, never cropped into.")
    ctx.save()
    s = ctx.step("Feed 1:1, feed 4:5 and story 9:16")
    await asyncio.to_thread(build_social_set, ctx.run, "a")
    ctx.done(s, " | ".join(f"{o['label']}: " + (", ".join(c["text"][:40] for c in o["checks"] if c["level"] == "warn") or "OK")
                          for o in ctx.run["outputs"] if o.get("slot")))
    if f.get("make_reel"):
        s = ctx.step("9:16 reel")
        music = None
        if f.get("reel_music"):
            mj = ctx.add_job(s, await ctx.act["audio"]("music", prompt=SOCIAL_MUSIC, duration=12, instrumental=True,
                                                       project_code=f.get("project_code", "")))
            try:
                (mj,) = await ctx.wait([mj["id"]])
                f["_reel_music"] = mj["inputs"]["result_asset"]["id"]
                music = Path(assets.get(f["_reel_music"])["path"])
            except Exception:  # noqa: BLE001 - a silent reel is still useful
                music = None
        secs = await asyncio.to_thread(build_social_reel, ctx.run)
        ctx.done(s, f"{secs:.1f} s" + ("" if music or not f.get("reel_music") else " (music didn't come through; silent)"))


AD_FIELDS = ("ad_headline", "ad_sub", "ad_cta", "ad_offer")


def _ad_words(f: dict, variant: str) -> dict:
    """The words of one version. A language version (en, ja, ...) is all its own: a line it leaves out stays out
    rather than showing the original language beside the new one."""
    v = (f.get("_variants") or {}).get(variant) or {}
    if variant in translate.LANGS:
        w = {k: (v.get(k) or "") for k in AD_FIELDS}
        w["ad_cta"] = w["ad_cta"] or translate.DEFAULT_CTA[variant]
        return w
    w = {k: (v.get(k) if v.get(k) is not None else f.get(k)) or "" for k in AD_FIELDS}
    if not w["ad_cta"]:                      # a Korean ad got an English "Shop now" button
        w["ad_cta"] = translate.DEFAULT_CTA.get(voice.lang_of(w["ad_headline"] + w["ad_sub"]), "Shop now")
    return w


def _version_label(variant: str) -> str:
    if variant == "a":
        return ""
    if variant in translate.LANGS:
        return f" · {translate.LANGS[variant]}"
    return f" · version {variant.upper()}"


def _hand_layout(f: dict, variant: str) -> dict:
    """A version's hand layout; a language version without its own follows the original's."""
    lay = f.get("_layout") or {}
    return lay.get(variant) or (lay.get("a") if variant in translate.LANGS else None) or {}


def _ad_guide_checks(brand: dict, st, words: dict, info: dict) -> list[dict]:
    return social.guide_checks(social.guide(brand), [words["ad_headline"], words["ad_sub"], words["ad_cta"], words["ad_offer"]],
                               st, info)


def build_social_set(run: dict, variant: str = "a") -> None:
    """(Re)build the three ad images of one version from the run's stored words, scene and product box. Local."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    scene = Path(assets.get(sid)["path"]) if sid else None
    words = _ad_words(f, variant)
    if not words["ad_headline"].strip():
        raise ValueError("Write a headline first.")
    wchecks = _ad_checks([words["ad_headline"], words["ad_sub"], words["ad_offer"]], f)
    if len(words["ad_headline"].split()) > 9:
        wchecks.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
    if variant in translate.LANGS and variant != "en":
        wchecks.append({"level": "info", "text": "The claim check reads English: have someone who reads "
                                                 f"{translate.LANGS[variant]} check this version before it runs."})
    box = tuple(f["_box"]) if f.get("_box") else None
    hand = _hand_layout(f, variant)
    st.look = LOOK_OF.get(f.get("ad_look") or "", "editorial")
    for fmt, spec in ((k, social.FORMATS[k]) for k in social.SET_FORMATS):
        info = {}
        img, checks = social.compose(fmt, scene, product, st, words["ad_headline"].strip(), words["ad_sub"].strip(),
                                     words["ad_cta"], words["ad_offer"].strip(), box, adj=hand.get(fmt), info=info)
        slot = fmt if variant == "a" else f"{fmt}_{variant}"
        label = spec["label"] + _version_label(variant)
        _store_social(run, slot, label, img, checks + _ad_guide_checks(brand, st, words, info)
                      + [c for c in wchecks if c.get("level") != "ok"],
                      {"guide_in": _guide_in([words["ad_headline"], words["ad_sub"], words["ad_cta"], words["ad_offer"]], info)})
    order = ["a", "b"] + list(translate.LANGS)
    rank = {(x if v == "a" else f"{x}_{v}"): i * 10 + j for i, v in enumerate(order) for j, x in enumerate(social.FORMATS)}
    run["outputs"] = sorted(run["outputs"], key=lambda o: rank.get(o.get("slot"), 50 if o.get("reel") else 99))
    _save(run)


def social_reel(rid: str) -> dict:
    with _run_lock(rid):
        build_social_reel(get_run(rid))
    return get_run(rid)


def build_social_reel(run: dict) -> float:
    """The version-A story ad as a short vertical video ending on the logo. Local; reuses music if the run has it."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    story = next((o for o in run["outputs"] if o.get("slot") == "story_9x16"), None)
    if not story:
        raise ValueError("Make the story ad first.")
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    scene = Path(assets.get(sid)["path"]) if sid else None
    music = Path(assets.get(f["_reel_music"])["path"]) if f.get("_reel_music") else None
    words = _ad_words(f, "a")
    fd, tmp = tempfile.mkstemp(suffix=".mp4")
    os.close(fd)
    work = Path(tempfile.mkdtemp())
    secs = listing.slideshow([Path(assets.get(story["asset"])["path"])], st, "9:16", Path(tmp), music, work, [3.4], 0.6,
                             words["ad_cta"] or "", scene, (words["ad_headline"].strip(), words["ad_sub"].strip()),
                             end_product=Path(assets.get(f["product_photo"])["path"]),
                             end_name=brand.get("name") or "", end_pill=True)
    shutil.rmtree(work, ignore_errors=True)
    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
    run["outputs"] = [o for o in run["outputs"] if not o.get("reel") and not o["url"].endswith(".mp4")] + [
        # a slot of its own: without one the reel was kept twice when the run saved, and left out of "Download all"
        {"label": f"Reel 9:16 · {secs:.1f} s", "url": a["url"], "job": None, "reel": True, "asset": a["id"], "slot": "reel"}]
    _save(run)
    return secs


def social_update(rid: str, changes: dict, variant: str = "a", scene: str | None = None) -> dict:
    """Change the words (of version A or B) and/or the background, then rebuild that version. Free."""
    with _run_lock(rid):
        return _social_update(rid, changes, variant, scene)


def _social_update(rid: str, changes: dict, variant: str, scene: str | None) -> dict:
    run = get_run(rid)
    if run["recipe"] != "social_ads":
        raise ValueError("This run is not a social ad set.")
    f = run["fields"]
    if variant not in ("a", "b"):
        raise ValueError("Unknown version.")
    clean = {k: str(v)[:200] for k, v in (changes or {}).items() if k in AD_FIELDS}
    if variant == "a":
        f.update(clean)
    else:
        f.setdefault("_variants", {}).setdefault("b", {}).update(clean)
    rebuild_b = bool((f.get("_variants") or {}).get("b"))
    if scene is not None:                       # "" = product on the brand colour; an asset id = that photo
        if scene:
            a = assets.get(scene)
            if a["kind"] != "image":
                raise ValueError("The background must be a photo.")
        f["_scene"] = scene or None
        f["_box"] = None
        if scene:
            f["_box"] = _find_box(f)
            if not f["_box"] and review.available() and recipes._auto_claude():
                f["_box"] = review.locate(Path(assets.get(scene)["path"]), Path(assets.get(f["product_photo"])["path"]),
                                          f["product_name"].strip())
    build_social_set(run, variant)
    if scene is not None and variant == "a":
        # every other version is on the same photo: B and each language were left on the old one (2026-12-11)
        for other in [v for v in (f.get("_variants") or {}) if v == "b" or v in translate.LANGS]:
            if other != "b" or rebuild_b:
                build_social_set(run, other)
    if variant == "a" and any(o.get("reel") for o in run["outputs"]):
        build_social_reel(run)                  # the reel is made from version A: keep it in step
    return get_run(rid)


def _find_box(f: dict):
    """Where the product is in the ad's scene: a box someone marked, else the free local finder (an ad set made
    without Claude showed the photo as a small boxed picture because only Claude was asked, 2026-12-11)."""
    sid = f.get("_scene")
    if not sid:
        return None
    if not review.marked_box(sid):
        try:
            recipes.auto_mark(sid, f["product_photo"], f["product_name"].strip(), False)
        except Exception:  # noqa: BLE001 - not found: the whole photo is shown, never cropped into
            pass
    b = review.marked_box(sid)
    return list(b) if b else None


def _social_inputs(run: dict, variant: str):
    f = run["fields"]
    if run["recipe"] != "social_ads":
        raise ValueError("This run is not a social ad set.")
    if variant not in ("a", "b") and variant not in translate.LANGS:
        raise ValueError("Unknown version.")
    if variant in translate.LANGS and variant not in (f.get("_variants") or {}):
        raise ValueError("Save this language's words first.")
    brand, logo = ACT["brand"](f.get("brand_kit"))
    sid = f["_scene"] if "_scene" in f else f.get("scene_photo")
    w = _ad_words(f, variant)
    st = _style(brand, logo)
    st.look = LOOK_OF.get(f.get("ad_look") or "", "editorial")
    return dict(scene=Path(assets.get(sid)["path"]) if sid else None, product=Path(assets.get(f["product_photo"])["path"]),
                st=st, headline=w["ad_headline"].strip() or " ", sub=w["ad_sub"].strip(),
                cta=w["ad_cta"], offer=w["ad_offer"].strip(), box=tuple(f["_box"]) if f.get("_box") else None,
                brand=brand, words=w)


def social_preview(rid: str, variant: str, fmt: str, adj: dict | None) -> dict:
    """One ad laid out with these hand changes, not saved: the picture, where the words are and the checks. Local, free."""
    import base64, io
    if fmt not in social.FORMATS:
        raise ValueError("Unknown size.")
    a = _social_inputs(get_run(rid), variant)
    info = {}
    img, checks = social.compose(fmt, a["scene"], a["product"], a["st"], a["headline"], a["sub"], a["cta"], a["offer"],
                                 a["box"], adj=adj, info=info)
    checks = checks + _ad_guide_checks(a["brand"], a["st"], a["words"], info)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "info": info,
            "checks": checks, "adj": social.clean_adj(adj)}


def social_layout(rid: str, variant: str, fmt: str, adj: dict | None, all_sizes: bool = False) -> dict:
    """Keep a hand layout for one size (or the same layout on every size), then remake that version. None goes back
    to the automatic layout. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        _social_inputs(run, variant)
        if fmt not in social.FORMATS:
            raise ValueError("Unknown size.")
        hand = run["fields"].setdefault("_layout", {}).setdefault(variant, {})
        adj = social.clean_adj(adj) if adj else {}
        for k in (social.SET_FORMATS if all_sizes else [fmt]):
            if adj:
                hand[k] = social.map_adj(adj, fmt, k)
            else:
                hand.pop(k, None)
        build_social_set(run, variant)
        return get_run(rid)


def social_lang_save(rid: str, lang: str, words: dict) -> dict:
    """Keep a language version's words (typed, or a translation a person has read) and lay out its three ads. Free."""
    if lang not in translate.LANGS:
        raise ValueError("Unknown language.")
    w = {k: str(words.get(k) or "").strip()[:200] for k in AD_FIELDS}
    if not w["ad_headline"]:
        raise ValueError("Write the headline in this language first.")
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "social_ads":
            raise ValueError("Languages are for social ad sets.")
        run["fields"].setdefault("_variants", {})[lang] = w
        build_social_set(run, lang)
        return get_run(rid)


def social_lang_drop(rid: str, lang: str) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        (run["fields"].get("_variants") or {}).pop(lang, None)
        (run["fields"].get("_layout") or {}).pop(lang, None)
        run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").endswith("_" + lang)]
        _save(run)
        return run


def social_translate(rid: str, langs: list[str]) -> dict:
    """Suggested words for each language, from Claude (costs a few cents; the page asks first). Nothing is saved:
    a person reads them, changes what they like, then saves each language."""
    run = get_run(rid)
    f = run["fields"]
    brand, _ = ACT["brand"](f.get("brand_kit"))
    return translate.translate(_ad_words(f, "a"), langs, brand.get("name") or "", f.get("product_name") or "",
                               social.guide(brand)["banned"])


def social_drop_variant(rid: str) -> dict:
    with _run_lock(rid):
        run = get_run(rid)
        (run["fields"].get("_variants") or {}).pop("b", None)       # only B: it used to drop every language's words
        (run["fields"].get("_layout") or {}).pop("b", None)
        run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").endswith("_b")]
        _save(run)
        return run


SCENE_SOURCES = {"amazon_listing": "Listing", "social_ads": "Social ad", "ad_batch": "Ad batch", "storyboard_film": "Storyboard"}


def _same_name(a: str | None, b: str | None) -> bool:
    norm = lambda x: re.sub(r"[^0-9a-z가-힣]+", " ", (x or "").lower()).strip()
    return bool(norm(a)) and norm(a) == norm(b)


def recent_scenes(limit: int = 36, product: str | None = None, card: str | None = None, name: str | None = None) -> list[dict]:
    """Pictures the studio already made, newest first, to reuse as an ad background: listing and ad scenes, storyboard
    keyframes (the picked one per shot), and pictures from New images. Storyboard keyframes and library pictures were
    never offered, so a seeded studio's batch said "No checked scenes yet" (2026-12-12).
    Given the ad's product (photo, card or name), each picture says whether it shows the same product ("same"),
    another one ("other") or nobody knows ("unknown"); another product's keyframe must not end up in this one's ads."""
    out, seen = [], set()

    def add(aid, run_id, source, prod, prod_card, prod_name):
        if not aid or aid in seen:
            return
        verdict = (review.get(aid) or {}).get("verdict")
        if verdict == "fail":                                   # never offer a failed picture
            return
        try:
            a = assets.get(aid)
        except Exception:  # noqa: BLE001
            return
        seen.add(aid)
        if not (product or card or name) or not (prod or prod_card or prod_name):
            match = "unknown"
        elif (product and prod == product) or (card and prod_card == card) or _same_name(name, prod_name):
            match = "same"
        else:
            match = "other"
        out.append({"asset": aid, "url": a["url"], "run": run_id, "box": review.marked_box(aid), "source": source,
                    "verdict": verdict, "match": match, "product_name": prod_name})

    with store.conn() as c:
        rows = c.execute("select id, recipe, fields, created_at from runs order by created_at desc limit 40").fetchall()
    in_runs = set()     # everything a run made or holds: a run offers its own pictures, never its copies or spare takes
    for r in rows:
        in_runs.update(re.findall(r"\b(?:as|job)_[0-9a-f]{12}\b", r["fields"] or ""))
        f = json.loads(r["fields"] or "{}")
        src = SCENE_SOURCES.get(r["recipe"], "Picture")
        shots = [sh.get("key") for sh in f.get("_shots") or [] if isinstance(sh, dict)]
        ids = [x["asset"] for x in reversed(f.get("_ad_scenes") or []) if not x.get("copy") and x.get("verdict") != "fail"] + \
            list((f.get("_scenes") or {}).values()) + shots + [f.get("_scene"), f.get("scene_photo"), f.get("lifestyle_photo")]
        for aid in ids:
            add(aid, r["id"], src, f.get("product_photo"), f.get("product_card"), f.get("product_name"))
    for j in store.list_jobs(80):
        p = j.get("params") or {}
        res = (j.get("inputs") or {}).get("result_asset") or {}
        if j["task_type"] != "image_gen" or j["status"] != "succeeded" or j["id"] in in_runs or res.get("id") in in_runs:
            continue                                            # a template's pictures are offered through its run
        refs = [r.get("asset") for r in p.get("user_refs") or [] if not r.get("person")]
        add(res.get("id"), None, "New images", product if product in refs else (refs[0] if refs else None), None, None)
    order = {"same": 0, "unknown": 1, "other": 2}
    out.sort(key=lambda x: order[x["match"]])                   # stable: newest first within each group
    return out[:limit]


# ---------------------------------------------------------------- ad batch

BATCH_MAX = 60
LOOK_OF = {"Editorial": "editorial", "Colour block": "colour_block", "Split": "split", "Promo sticker": "sticker"}
BATCH_LOOKS = {"Editorial": ["editorial"], "Editorial and colour block": ["editorial", "colour_block"],
               "All four looks": ["editorial", "colour_block", "split", "sticker"]}
BATCH_FORMATS = {"All three": ["feed_1x1", "feed_4x5", "story_9x16"], "Feed 1:1 + Story 9:16": ["feed_1x1", "story_9x16"],
                 "Feed 1:1 only": ["feed_1x1"], "Story 9:16 only": ["story_9x16"],
                 "Feed, story and Naver / Google wide": ["feed_1x1", "story_9x16", "wide_191"],
                 "Naver / Google 1.91:1 only": ["wide_191"], "YouTube / display 16:9 only": ["wide_16x9"]}


def _batch_scenes(f: dict) -> tuple[list[str], list[dict]]:
    """The scenes to use: never one that failed its check, never two near-identical ones."""
    keep, dropped = [], []
    for aid in [a for a in (f.get("scenes") or []) if a][:8]:
        if (review.get(aid) or {}).get("verdict") == "fail":
            dropped.append({"asset": aid, "why": "failed its picture check"})
            continue
        try:
            path = assets.get(aid)["path"]
        except Exception:  # noqa: BLE001
            dropped.append({"asset": aid, "why": "missing"})
            continue
        twin = next((k for k in keep if regions.near_copy(path, assets.get(k)["path"])), None)
        if twin:
            dropped.append({"asset": aid, "why": "almost the same as another scene"})
            continue
        keep.append(aid)
    return keep, dropped


def batch_hooks(f: dict) -> list[str]:
    return [h.strip() for h in _lines(f.get("hooks")) if h.strip()][:10]


def batch_size(f: dict) -> int:
    n_sc = len([a for a in (f.get("scenes") or []) if a][:8]) + (1 if f.get("include_plain") else 0)
    return min(BATCH_MAX, n_sc * len(batch_hooks(f)) * len(BATCH_FORMATS.get(f.get("formats") or "All three", [])))


def build_ad_batch(run: dict) -> dict:
    """Every scene x headline x format; only ads that pass every check go out, the rest are held with reasons. Local."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    product = Path(assets.get(f["product_photo"])["path"])
    hooks = batch_hooks(f)
    if not hooks:
        raise ValueError("Write at least one headline.")
    scenes, dropped = _batch_scenes(f)
    plan = [(aid, i) for i, aid in enumerate(scenes)] + ([(None, len(scenes))] if f.get("include_plain") else [])
    if not plan:
        raise ValueError("Pick at least one scene, or turn on the product on your brand colour.")
    fmts = BATCH_FORMATS.get(f.get("formats") or "All three", BATCH_FORMATS["All three"])
    looks = BATCH_LOOKS.get(f.get("looks") or "", ["editorial"])
    boxes = f.get("_boxes") or {}
    sub, offer = (f.get("ad_sub") or "").strip(), (f.get("ad_offer") or "").strip()
    cta = _batch_cta(f, " ".join(hooks) + " " + sub)
    base_words = _ad_checks([sub, offer], f)
    guide = social.guide(brand)
    run["outputs"] = [o for o in run["outputs"] if not (o.get("slot") or "").startswith("ad_")]
    held, n, tight = [], 0, []
    for aid, si in plan:
        scene = Path(assets.get(aid)["path"]) if aid else None
        box = tuple(boxes[aid]) if aid and boxes.get(aid) else None
        for hi, hook in enumerate(hooks):
            words = _ad_checks([hook], f) + [c for c in base_words]
            if len(hook.split()) > 9:
                words.append({"level": "warn", "text": "The headline is long for an ad; 3 to 7 words read at a glance."})
            for look, fmt in ((lk, fm) for lk in looks for fm in fmts):
                if n >= BATCH_MAX:
                    break
                n += 1
                slot = f"ad_{n:02d}"
                info = {}
                st.look = look
                img, checks = social.compose(fmt, scene, product, st, hook, sub, cta, offer, box,
                                             adj=(f.get("_layout_batch") or {}).get(slot), info=info)
                checks = checks + social.guide_checks(guide, [hook, sub, cta, offer], st, info)
                if box and any(c["text"].startswith("Layout: the whole photo") for c in checks) and si + 1 not in tight:
                    tight.append(si + 1)
                allc = checks + [c for c in words if c.get("level") != "ok"]
                reasons = [c["text"] for c in allc if c.get("level") in ("warn", "block")]
                label = (f"{'Scene ' + str(si + 1) if aid else 'Brand colour'} · Hook {hi + 1} · {social.FORMATS[fmt]['label']}"
                         + ("" if look == "editorial" else f" · {social.LOOKS[look].split(':')[0]}"))
                meta = {"scene": aid, "scene_n": si + 1, "hook_n": hi + 1, "hook": hook, "format": fmt, "look": look,
                        "ad_name": perf.ad_name(f.get("project_code", ""), run["id"], si + 1, hi + 1, fmt, look),
                        "guide_in": _guide_in([hook, sub, cta, offer], info)}
                if reasons:
                    fd, tmp = tempfile.mkstemp(suffix=".jpg")
                    os.close(fd)
                    img.save(tmp, quality=90)
                    a = assets.register(Path(tmp), origin=f"run:{run['id']}")
                    held.append({"slot": slot, "label": label, "asset": a["id"], "url": a["url"], "reasons": reasons, **meta})
                else:
                    e = _store_social(run, slot, label, img, allc)
                    e.update(meta)
    f["_held"] = held
    f["_dropped_scenes"] = dropped
    f["_tight"] = tight
    run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
    _save(run)
    return {"made": n, "passed": n - len(held), "held": len(held), "dropped": dropped, "tight": tight}


async def run_ad_batch(ctx: Ctx, f: dict) -> None:
    s = ctx.step("Check the scenes")
    scenes, dropped = _batch_scenes(f)
    ctx.done(s, f"{len(scenes)} scene(s)" + (": " + "; ".join(f"one {d['why']}" for d in dropped) + " (left out)" if dropped else ""))
    for a in scenes:            # free local match first; never over a person's mark
        if not review.marked_box(a):
            await asyncio.to_thread(recipes.auto_mark, a, f["product_photo"], f["product_name"].strip(), False)
    f["_boxes"] = {a: list(b) for a in scenes if (b := review.marked_box(a))}
    todo = [a for a in scenes if a not in f["_boxes"]]
    if todo and review.available() and recipes._auto_claude():        # paid: only with the kit's automatic checks on
        s = ctx.step(f"Find the product in {len(todo)} scene(s) (Claude, about ${len(todo) * review.USD_PER_LOCATE:.2f})")
        product = Path(assets.get(f["product_photo"])["path"])
        for aid in todo:
            b = await asyncio.to_thread(review.locate, Path(assets.get(aid)["path"]), product, f["product_name"].strip())
            if b:
                f["_boxes"][aid] = b
        ctx.done(s, f"Found it in {len(f['_boxes'])} of {len(scenes)}.")
    unknown = [i + 1 for i, a in enumerate(scenes) if a not in f["_boxes"]]
    if unknown:
        s = ctx.step("Product position")
        ctx.done(s, "Scene " + ", ".join(map(str, unknown)) + ": product not marked, so the whole photo is shown above the words. "
                 "Mark the product on a scene to let its photo fill the frame.")
    ctx.save()
    s = ctx.step("Lay out and check every ad")
    r = await asyncio.to_thread(build_ad_batch, ctx.run)
    ctx.done(s, f"{r['passed']} of {r['made']} passed every check" + (f"; {r['held']} held back with reasons" if r["held"] else ""))
    if r["tight"]:
        s = ctx.step("Full-frame ads")
        ctx.done(s, "Scene " + ", ".join(map(str, r["tight"])) + ": the product fills too much of the photo to fill the frame "
                 "without cutting it or covering it with words, so the whole photo is shown above the words. For full-frame "
                 "ads use a wider or taller shot with calm space above or below the product.")


def _batch_ad(run: dict, slot: str) -> dict:
    o = next((x for x in run["outputs"] if x.get("slot") == slot), None) or \
        next((x for x in run["fields"].get("_held") or [] if x["slot"] == slot), None)
    if not o or not o.get("format"):
        raise ValueError("No such ad.")
    return o


def _batch_cta(f: dict, text: str) -> str:
    """The button text: as written, else "Shop now" in the ad's language (a Korean ad had an English button)."""
    return f.get("ad_cta") or translate.DEFAULT_CTA.get(voice.lang_of(text), "Shop now")


def _batch_render(run: dict, meta: dict, adj: dict | None):
    """One batch ad again, from its scene, headline and size, with a hand layout. Returns (image, checks, reasons)."""
    f = run["fields"]
    brand, logo = ACT["brand"](f.get("brand_kit"))
    st = _style(brand, logo)
    st.look = meta.get("look") or "editorial"
    product = Path(assets.get(f["product_photo"])["path"])
    aid = meta.get("scene")
    scene = Path(assets.get(aid)["path"]) if aid else None
    box = tuple((f.get("_boxes") or {}).get(aid) or ()) or None if aid else None
    sub, offer = (f.get("ad_sub") or "").strip(), (f.get("ad_offer") or "").strip()
    cta = _batch_cta(f, meta["hook"] + " " + sub)
    img, checks = social.compose(meta["format"], scene, product, st, meta["hook"], sub, cta, offer, box, adj=adj, info=meta.setdefault("_info", {}))
    checks = checks + social.guide_checks(social.guide(brand), [meta["hook"], sub, cta, offer], st, meta["_info"])
    meta["guide_in"] = _guide_in([meta["hook"], sub, cta, offer], meta["_info"])
    words = _ad_checks([meta["hook"]], f) + _ad_checks([sub, offer], f)
    allc = checks + [c for c in words if c.get("level") != "ok"]
    return img, allc, [c["text"] for c in allc if c.get("level") in ("warn", "block")]


def batch_preview(rid: str, slot: str, adj: dict | None) -> dict:
    """One batch ad with these hand changes, not saved. Local, free."""
    import base64, io
    run = get_run(rid)
    meta = dict(_batch_ad(run, slot))
    img, checks, _ = _batch_render(run, meta, adj)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "info": meta["_info"],
            "checks": checks, "adj": social.clean_adj(adj)}


def batch_layout(rid: str, slot: str, adj: dict | None, all_sizes: bool = False) -> dict:
    """Keep a hand layout for one batch ad (or the same scene and headline in every size) and make it again. An ad that
    now passes every check goes into the set; one that doesn't waits under Held back with its reasons. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        f = run["fields"]
        me = _batch_ad(run, slot)
        hand = f.setdefault("_layout_batch", {})
        adj = social.clean_adj(adj) if adj else {}
        sib = [x for x in run["outputs"] + (f.get("_held") or []) if x.get("scene") == me.get("scene") and x.get("hook_n") == me.get("hook_n")] \
            if all_sizes else [me]
        keys = ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")
        for o in sib:
            a = social.map_adj(adj, me["format"], o["format"]) if adj else {}
            if a:
                hand[o["slot"]] = a
            else:
                hand.pop(o["slot"], None)
            meta = {k: o.get(k) for k in keys}
            m = dict(meta)
            img, allc, reasons = _batch_render(run, m, a or None)
            meta["guide_in"] = m.get("guide_in")
            run["outputs"] = [x for x in run["outputs"] if x.get("slot") != o["slot"]]
            f["_held"] = [x for x in f.get("_held") or [] if x["slot"] != o["slot"]]
            if reasons:
                fd, tmp = tempfile.mkstemp(suffix=".jpg")
                os.close(fd)
                img.save(tmp, quality=90)
                ra = assets.register(Path(tmp), origin=f"run:{run['id']}")
                f["_held"].append({"slot": o["slot"], "label": o["label"], "asset": ra["id"], "url": ra["url"], "reasons": reasons, **meta})
            else:
                e = _store_social(run, o["slot"], o["label"], img, allc)
                e.update(meta)
        run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
        _save(run)
        return get_run(rid)


def ad_batch_use(rid: str, slot: str) -> dict:
    """Put a held-back ad into the set anyway (the person decided). Free."""
    with _run_lock(rid):
        run = get_run(rid)
        held = run["fields"].get("_held") or []
        h = next((x for x in held if x["slot"] == slot), None)
        if not h:
            raise ValueError("That ad isn't held back.")
        run["fields"]["_held"] = [x for x in held if x["slot"] != slot]
        run["outputs"].append({"label": h["label"], "url": h["url"], "job": None, "slot": slot, "asset": h["asset"],
                               "checks": [{"level": "warn", "text": "Used although: " + r} for r in h["reasons"]],
                               **{k: h.get(k) for k in ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")}})
        run["outputs"] = sorted(run["outputs"], key=lambda o: o.get("slot") or "")
        _save(run)
    return get_run(rid)


def ad_batch_hold(rid: str, slot: str, why: str = "") -> dict:
    """Take an ad out of the set; it waits under Held back. Free."""
    with _run_lock(rid):
        run = get_run(rid)
        o = next((x for x in run["outputs"] if x.get("slot") == slot), None)
        if not o:
            raise ValueError("No such ad.")
        run["outputs"] = [x for x in run["outputs"] if x.get("slot") != slot]
        run["fields"].setdefault("_held", []).append({"slot": slot, "label": o["label"], "asset": o["asset"], "url": o["url"],
                                                      "reasons": [why or "Taken out by hand"],
                                                      **{k: o.get(k) for k in ("scene", "scene_n", "hook_n", "hook", "format", "ad_name")}})
        _save(run)
    return get_run(rid)


def batch_file(o: dict) -> str:
    """The file name of a batch ad in the ZIP: its ad name, so the platform report can be matched back."""
    return f"{o.get('ad_name') or o['slot']}.jpg"


def import_results(rid: str, text: str) -> dict:
    """Read an ad report (CSV from Meta, Google or TikTok), match it to this batch's ads and compare. Free."""
    rows, notes = perf.parse(text)
    with _run_lock(rid):
        run = get_run(rid)
        if run["recipe"] != "ad_batch":
            raise ValueError("Results go on an ad batch.")
        ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
        got, unmatched = perf.match(rows, rid, ads)
        if not got:
            raise ValueError("None of the rows match this batch. Name each ad (or its image) with the ad name from "
                             "ads.csv, e.g. " + (ads[0].get("ad_name") or "") + ".")
        run["fields"]["_perf"] = {"results": got, "rows": len(rows), "matched": len(got), "unmatched": unmatched[:20],
                                  "notes": notes}
        _save(run)
    return get_run(rid)


def perf_view(run: dict) -> dict | None:
    p = (run.get("fields") or {}).get("_perf")
    if not p:
        return None
    ads = [o for o in run["outputs"] if (o.get("slot") or "").startswith("ad_")]
    a = perf.analyse(p["results"], ads)
    return {**{k: p[k] for k in ("rows", "matched", "unmatched", "notes")}, **a, "next": perf.next_batch(a, run["fields"])}


def cell(v):
    """A spreadsheet cell that can't run as a formula: text starting = + - @ (or a tab) is opened by Excel as one, so a
    project code like =HYPERLINK(...) ran when someone opened the export (2026-12-11)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def ad_batch_manifest(run: dict) -> str:
    """CSV naming every ad in the ZIP: file, scene, headline, format. For ad-manager uploads and reports."""
    import csv
    import io as _io
    buf = _io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "ad_name", "scene", "hook", "headline", "format"])
    for o in run["outputs"]:
        if (o.get("slot") or "").startswith("ad_") and o.get("asset"):
            w.writerow([cell(x) for x in (batch_file(o), o.get("ad_name"), o.get("scene_n"), o.get("hook_n"), o.get("hook"),
                                         o.get("format"))])
    return buf.getvalue()
