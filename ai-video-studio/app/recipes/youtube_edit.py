"""YouTube edit (local, free): cuts, captions, faces, vertical clips."""
import asyncio
import re
import shutil
import subprocess
from pathlib import Path

from .. import assets, config, faces, youtube, finishing, media, voice, mosaic
from ..config import OUTPUTS
from .core import ACT, now, _save, Ctx, get_run


# ---------------------------------------------------------------- YouTube edit (local, free)

YT_CUTS_MAX = 600
YT_CAPTION_STYLES = {"Clean: white with an outline": "clean", "Word by word: the word being said lights up": "words",
                     "Brand box: text on your brand colour": "box"}
YT_LANGS = {"Detect it": None, "Korean": "ko", "English": "en", "Japanese": "ja", "Chinese": "zh", "Spanish": "es",
            "French": "fr", "German": "de"}


def _clock(text) -> float | None:
    """'1:05', '65' or '1:02:03' as seconds; None when empty or unreadable."""
    t = str(text or "").strip()
    if not t:
        return None
    try:
        n = [float(x) for x in t.split(":")]
    except ValueError:
        return None
    return sum(v * 60 ** i for i, v in enumerate(reversed(n)))


YT_FACES = {"Don't hide faces": None, "Hide everyone except the main speaker": "others", "Hide every face": "all"}
YT_FACE_STRENGTH = {"Strong (recommended)": "strong", "Medium": "normal", "Light (outline may stay recognisable)": "light"}


async def run_youtube_edit(ctx: Ctx, f: dict) -> None:
    on = lambda k, d=True: bool(f.get(k, d))
    src = Path(assets.get(f["video"])["path"])
    rid = ctx.run["id"]
    d = OUTPUTS / "yt" / rid
    d.mkdir(parents=True, exist_ok=True)
    url = lambda p: f"/files/outputs/yt/{rid}/{p.name}"
    total = youtube.seconds(src)
    if total <= 0:
        raise ValueError("Couldn't read the video's length: is it a video file?")
    cur, parts = src, [(0.0, total)]
    lang = YT_LANGS.get(f.get("cap_lang") or "Detect it")
    listen = youtube.can_transcribe()

    # the speech is recognised once, on the recording as it came: filler words are found in it, and the captions
    # are the same words moved onto the cut video (recognising the cut video again took as long a second time)
    said, hot = None, []
    if (on("captions") or on("fillers")) and listen:
        s = ctx.step("Recognise the speech (on this computer)")
        brand0, _ = ctx.act["brand"](f.get("brand_kit"))
        hot = [config.BRAND.get("name"), config.BRAND.get("name_ko"), brand0.get("name")]
        hot += [ln.split("=")[0] for ln in (brand0.get("pronunciations") or "").splitlines() if ln.strip()]
        hot += brand0.get("words") or []                 # learned from corrected captions
        hot += re.split(r"[,\n]", f.get("hotwords") or "")
        said = await asyncio.to_thread(youtube.transcribe, src, lang, None, hot)
        ctx.done(s, f"{sum(len(x.get('words') or []) for x in said)} words." if said else "No speech found.")

    cuts, notes = [], []
    if on("cut_silence"):
        gap = youtube.GAPS.get(f.get("gap") or "", 0.7)
        quiet = await asyncio.to_thread(youtube.silences, src, gap)
        cuts += quiet
        notes.append(f"{len(quiet)} silence(s) of {gap} s or longer" if quiet else f"no silences of {gap} s or longer")
    if on("fillers"):
        if not listen:
            notes.append("filler words not found: speech recognition isn't installed")
        else:
            fl = youtube.fillers(said or [])
            cuts += fl
            notes.append(f"{len(fl)} filler word(s)" if fl else "no filler words")
    if on("cut_silence") or on("fillers"):
        s = ctx.step("Cut the silences and filler words")
        kept = youtube.keep(total, cuts)
        if kept == [(0.0, round(total, 3))]:
            ctx.done(s, "Nothing to cut: " + "; ".join(notes) + ".")
        else:
            out = d / "cut.mp4"
            await asyncio.to_thread(youtube.cut, src, kept, out, on("zoom_cuts", False))
            cur, parts = out, kept
            new = youtube.seconds(out)
            ctx.done(s, f"{total - new:.1f} s cut ({'; '.join(notes)}): {youtube.stamp(total)} → {youtube.stamp(new)}."
                     + (" Every other stretch is framed closer, so the jump cuts read as edits." if on("zoom_cuts", False) else ""))

    if on("level"):
        s = ctx.step("Level the sound for YouTube")
        out = d / "level.mp4"
        try:
            lv = await asyncio.to_thread(voice.normalise, cur, out)
            cur = out
            ctx.done(s, voice.loudness_check(lv)["text"])
        except (RuntimeError, subprocess.CalledProcessError) as e:
            ctx.done(s, f"Not levelled: {e}")

    hide = YT_FACES.get(f.get("faces") or "")
    if hide:
        s = ctx.step("Hide faces (on this computer)")
        out = d / "faces.mp4"
        style = "mosaic" if (f.get("face_style") or "").startswith("Mosaic") else "blur"
        strength = YT_FACE_STRENGTH.get(f.get("face_strength") or "", "strong")
        try:
            info = await asyncio.to_thread(mosaic.hide, cur, out, hide, style, strength)
            cur = out
            ctx.done(s, f"{info['hidden']} of {info['people']} face(s) hidden"
                     + (" (the main person kept)" if info["kept_main"] else "") + ". " + info["note"])
        except ValueError as e:
            ctx.done(s, str(e))

    final = d / "edited.mp4"
    shutil.copyfile(cur, final)
    ctx.output("Edited video", url(final))
    length = youtube.seconds(final)

    segs = youtube.remap(said, parts) if said else None
    if on("captions"):
        s = ctx.step("Captions")
        if not listen:
            ctx.done(s, "Speech recognition isn't installed on this computer. Run: pip install -r requirements-youtube.txt, "
                        "then run the template again (free; the model downloads once).")
        else:
            lines = youtube.caption_lines(segs or [])
            srt = d / "captions.srt"
            srt.write_text(voice.srt(lines), encoding="utf-8")
            ctx.output("Captions (SRT: upload in YouTube Studio > Subtitles)", url(srt))
            note = f"{len(lines)} captions."
            if lines and on("burn", False):
                text = " ".join(t for _, _, t in lines)
                font, why = voice.caption_font(text, Path(finishing.font_path()), lang)
                meta = media.probe(final)
                burned = d / "edited_captions.mp4"
                if font and await asyncio.to_thread(voice.burn, final, lines, burned, (meta["width"], meta["height"]), font):
                    ctx.output("Edited video with captions burned in", url(burned))
                else:
                    note += " " + (why or "This computer's ffmpeg can't draw captions; upload the SRT instead.")
            ctx.done(s, note if lines else "No speech found.")

    if on("chapters"):
        s = ctx.step("Chapters for the description")
        cuts = []
        if length <= YT_CUTS_MAX:      # picture cuts read every frame: kept for shorter videos
            try:
                a = await asyncio.to_thread(structure_analyse, final)
                cuts = [sh["start"] for sh in a.get("shots", [])[1:]]
            except Exception:  # noqa: BLE001 - chapters still come from speech or evenly
                cuts = []
        ch = youtube.chapters(length, cuts, segs)
        if not ch:
            ctx.done(s, "Too short for chapters: YouTube needs at least three of 10 s or more.")
        else:
            txt = d / "chapters.txt"
            txt.write_text(youtube.chapter_text(ch) + "\n", encoding="utf-8")
            ctx.output("Chapters (paste into the description)", url(txt))
            ctx.done(s, youtube.chapter_text(ch).replace("\n", " | ")
                     + ("" if segs else " (titles are placeholders: rename them; with captions on they come from the speech)"))

    if on("thumbnails"):
        s = ctx.step("Thumbnail candidates")
        title = (f.get("thumb_title") or "").strip()
        font = voice.caption_font(title, Path(finishing.font_path()))[0] if title else None
        brand, _ = ctx.act["brand"](f.get("brand_kit"))
        frames = await asyncio.to_thread(youtube.thumb_frames, final, 3, True)
        for i, (t, fr, face) in enumerate(frames, 1):
            out = d / f"thumbnail_{i}.jpg"
            await asyncio.to_thread(youtube.thumbnail, fr, title, out, str(font) if font else None,
                                    brand.get("accent") or "#ffd400", face)
            ctx.output(f"Thumbnail {i} (frame at {youtube.stamp(t)})", url(out))
        ctx.done(s, f"{len(frames)} frames picked for sharpness, light and colour" + (f", titled \"{title}\"." if title else "."))

    fit = "fill" if (f.get("short_fit") or "").startswith("Whole") else "crop"
    secs = float(f.get("short_length") or 30)
    brand, _ = ctx.act["brand"](f.get("brand_kit"))
    clips = []                                  # every vertical clip made, for the post text
    # what the captions can be corrected and the clips made again from, without recognising or cutting again
    f["_yt"] = {"segs": segs or [], "lang": lang, "fit": fit, "style": YT_CAPTION_STYLES.get(f.get("caption_style") or "", "clean"),
                "social": on("social_captions"), "insta": on("insta"), "burn": on("burn", False), "clips": [], "faces": {}}
    yc = YtClips(f, d, brand)

    async def framed(at: float, length: float, out: Path, size: tuple[int, int], name: str) -> float:
        return await yc.frame(segs, at, length, out, size, name)

    async def make_short(at: float, length: float, name: str, label: str, first: str = "", sentence: str = "") -> float:
        out = d / f"{name}.mp4"
        got = await framed(at, length, out, youtube.SHORT, name)
        ctx.output(f"{label} · Shorts, TikTok, Reels 9:16", url(out))
        if on("insta"):
            feed = d / f"{name}_feed.mp4"
            await framed(at, got, feed, youtube.FEED, f"{name}_feed")
            ctx.output(f"{label} · Instagram feed 4:5", url(feed))
            fr = await asyncio.to_thread(youtube.best_frame, final, at, at + got)
            cover_face = (await asyncio.to_thread(faces.detect, fr) or [None])[0] if fr is not None else None
            if fr is not None:
                cv = d / f"{name}_cover.jpg"
                title = (f.get("thumb_title") or "").strip() or first
                font = voice.caption_font(title, Path(finishing.font_path()), lang)[0] if title else None
                await asyncio.to_thread(youtube.cover, fr, title, cv, str(font) if font else None,
                                        brand.get("accent") or "#ffd400", cover_face[:4] if cover_face else None)
                ctx.output(f"{label} · Reels cover", url(cv))
        clips.append({"start": at, "end": at + got, "first": first, "sentence": sentence or first})
        f["_yt"]["clips"].append({"name": name, "at": at, "length": got})
        ctx.save()
        return got

    start = _clock(f.get("short_start"))
    if start is not None:
        s = ctx.step("Short (9:16)")
        at = youtube.map_time(start, parts)               # the time in the original, found in the edited video
        first = next((t for a, b, t in youtube.caption_lines(segs or []) if a >= at - 0.05), "").replace("\n", " ")
        got = await make_short(at, secs, "short", "Your clip", first)
        ctx.done(s, f"{got:.0f} s from {youtube.stamp(start)} of the original.")

    if on("suggest_shorts"):
        s = ctx.step("Shorts from the best moments")
        picks = await asyncio.to_thread(youtube.highlights, final, segs, secs)
        if not picks:
            ctx.done(s, f"The video is too short to pick {secs:.0f} s moments from.")
        else:
            for k, h in enumerate(picks, 1):
                got = await make_short(h["start"], h["end"] - h["start"], f"short_best_{k}",
                                       f"Best moment {k} ({youtube.stamp(h['start'])}–{youtube.stamp(h['start'] + h['end'] - h['start'])})",
                                       h["first"], h.get("sentence", ""))
            ctx.done(s, " | ".join(f"{youtube.stamp(h['start'])}: {', '.join(h['why'])}" + (f" · “{h['first']}”" if h["first"] else "")
                                   for h in picks))

    if clips and on("post_text"):
        s = ctx.step("Post text for TikTok and Instagram")
        tags = youtube.keywords(said, names=[t for t in (hot if said else []) if t])
        txt = d / "post_text.txt"
        txt.write_text(youtube.post_text(clips, tags), encoding="utf-8")
        ctx.output("Post text (caption and hashtags for each clip)", url(txt))
        ctx.done(s, (" ".join("#" + t for t in tags) + " — edit before posting.") if tags else
                 "A caption for each clip; no word came up often enough for hashtags.")


class YtClips:
    """Vertical clips of a YouTube edit: cut, framed on the face and captioned in the brand's look, in one encode.
    Used when the edit is made and again when its captions are corrected."""

    def __init__(self, f: dict, d: Path, brand: dict):
        self.y, self.d, self.brand = f["_yt"], d, brand
        self.final = d / "edited.mp4"
        meta = media.probe(self.final)
        self.src = (meta.get("width") or 1920, meta.get("height") or 1080)
        self.length = youtube.seconds(self.final)
        self.font = Path(finishing.font_path())          # the brand kit's text font when it has one
        if brand.get("font_text"):
            try:
                self.font = Path(assets.get(brand["font_text"])["path"])
            except Exception:  # noqa: BLE001 - a deleted font falls back to the studio's
                pass

    async def face(self, at: float, length: float):
        key = f"{at:.2f}"
        if key not in self.y["faces"]:
            self.y["faces"][key] = await asyncio.to_thread(faces.in_video, self.final, at, at + length)
        return self.y["faces"][key]

    def captions(self, segs, at: float, length: float, size: tuple[int, int], name: str, avoid=None) -> str | None:
        """The filter drawing this clip's captions in the brand's font and colours, kept clear of TikTok's and
        Reels' own buttons and of the face; word by word when the style asks and the words have times."""
        if not (segs and self.y["social"]):
            return None
        style = self.y["style"]
        groups = youtube.word_groups(segs, at, length) if style == "words" else []
        if groups:
            cs, text = groups, " ".join(w for _, _, ws in groups for _, _, w in ws)
        else:
            cs = [(max(0.0, a - at), b - at, t) for a, b, t in youtube.caption_lines(segs, width=22) if b > at and a < at + length]
            text = " ".join(t for _, _, t in cs)
        font = voice.caption_font(text, self.font, self.y["lang"])[0]
        if not (cs and font):
            return None
        return voice.caption_filter(cs, self.d / f"{name}.ass", size, font, box=self.brand.get("primary") or "#000000",
                                    safe=youtube.SAFE_VERTICAL, style=style if (style != "words" or groups) else "clean",
                                    accent=self.brand.get("accent") or "#ffd400", avoid=avoid)

    async def frame(self, segs, at: float, length: float, out: Path, size: tuple[int, int], name: str) -> float:
        """Cut, framed and captioned in one encode; without captions if this ffmpeg can't draw them."""
        fit = self.y["fit"]
        length = min(length, youtube.SHORT_MAX, max(1.0, self.length - at))
        face = await self.face(at, length)
        centre = faces.crop_centre(face, self.src, size) if fit == "crop" else (0.5, 0.5)
        box = faces.through_crop(face, self.src, size, *centre) if fit == "crop" else None
        vf = self.captions(segs, at, length, size, name, (box[1], box[1] + box[3]) if box else None)
        try:
            return await asyncio.to_thread(youtube.short, self.final, at, length, out, fit, size, vf, centre)
        except RuntimeError:
            if not vf:
                raise
            return await asyncio.to_thread(youtube.short, self.final, at, length, out, fit, size, None, centre)


def yt_captions(rid: str) -> list[dict]:
    """A YouTube edit's captions as they are now, for correcting: [{start, end, text}]."""
    run = get_run(rid)
    y = (run["fields"] or {}).get("_yt")
    if not y or not y.get("segs"):
        raise ValueError("This run has no captions to correct.")
    return [{"start": a, "end": b, "text": t} for a, b, t in youtube.caption_lines(y["segs"])]


async def yt_fix_captions(rid: str, lines: list[dict]) -> dict:
    """Corrected caption lines: the words in each line's time are replaced, then the SRT, the video with captions
    burned in and every vertical clip are made again from them. Recognition and cutting are not repeated. Words the
    correction brought in are added to the brand kit's words to hear, so the next recording gets them right."""
    run = get_run(rid)
    f = run["fields"]
    y = f.get("_yt")
    if not y or not y.get("segs"):
        raise ValueError("This run has no captions to correct.")
    before = {(round(a, 2), round(b, 2)): t for a, b, t in youtube.caption_lines(y["segs"])}
    segs, learned, changed = y["segs"], [], 0
    for ln in lines:
        key = (round(float(ln["start"]), 2), round(float(ln["end"]), 2))
        old, new = before.get(key), " ".join(str(ln.get("text") or "").split())
        if old is None or " ".join(old.split()) == new:
            continue
        segs = youtube.edit_segs(segs, key[0], key[1], new)
        learned += youtube.new_words(old, new)
        changed += 1
    if segs is y["segs"]:
        return {"changed": 0, "learned": []}
    y["segs"] = segs
    d = OUTPUTS / "yt" / rid
    (d / "captions.srt").write_text(voice.srt(youtube.caption_lines(segs)), encoding="utf-8")
    brand, _ = ACT["brand"](f.get("brand_kit"))
    yc = YtClips(f, d, brand)
    if y.get("burn") and (d / "edited_captions.mp4").exists():
        lines_ = youtube.caption_lines(segs)
        font = voice.caption_font(" ".join(t for _, _, t in lines_), Path(finishing.font_path()), y["lang"])[0]
        if font:
            await asyncio.to_thread(voice.burn, yc.final, lines_, d / "edited_captions.mp4", yc.src, font)
    for c in y["clips"]:
        size = youtube.FEED if c["name"].endswith("_feed") else youtube.SHORT
        await yc.frame(segs, c["at"], c["length"], d / f"{c['name']}.mp4", size, c["name"])
        if y.get("insta") and not c["name"].endswith("_feed"):
            await yc.frame(segs, c["at"], c["length"], d / f"{c['name']}_feed.mp4", youtube.FEED, f"{c['name']}_feed")
    if learned and "learn_words" in ACT:
        ACT["learn_words"](f.get("brand_kit"), learned)
    run["updated_at"] = now()
    _save(run)
    return {"changed": changed, "learned": learned}


def structure_analyse(video: Path) -> dict:
    from .. import structure
    return structure.analyse(video)
