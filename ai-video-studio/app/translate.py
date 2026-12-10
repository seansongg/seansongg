"""Ad copy in other languages, for one ad set in several markets.

A translation is a suggestion: Claude writes it (a few cents, asked first), a person reads and can change every
line, and only then is it laid out. Laying it out is free. Brand names stay as they are, and the brand's
do-not-use words are passed along so a translation doesn't bring one back in.
"""
import json
import os

from . import egress, review

# the languages an ad set can be made in, and the button text each gets when none is written
LANGS = {"en": "English", "ko": "Korean", "ja": "Japanese", "zh": "Chinese (Simplified)", "es": "Spanish",
         "fr": "French", "de": "German"}
DEFAULT_CTA = {"en": "Shop now", "ko": "지금 구매", "ja": "今すぐ購入", "zh": "立即购买", "es": "Comprar ahora",
               "fr": "Acheter", "de": "Jetzt kaufen"}
FIELDS = ("ad_headline", "ad_sub", "ad_cta", "ad_offer")
# Claude Opus 5.5 at $4 / $20 per MTok, low effort: ~1.5k tokens in, ~1-2k out (thinking included) for a set of
# languages. An estimate shown before it runs, not a measured price.
USD_PER_TRANSLATION = 0.05


def available() -> bool:
    return review.available()


def _schema(langs: list[str]) -> dict:
    words = {"type": "object", "additionalProperties": False, "required": list(FIELDS),
             "properties": {k: {"type": "string"} for k in FIELDS}}
    return {"type": "object", "additionalProperties": False, "required": langs, "properties": {l: words for l in langs}}


def translate(words: dict, langs: list[str], brand_name: str = "", product_name: str = "",
              avoid: list[str] | None = None) -> dict:
    """{lang: {ad_headline, ad_sub, ad_cta, ad_offer}} for each language asked. Raises RuntimeError when Claude
    isn't set up or declines."""
    langs = [l for l in dict.fromkeys(langs) if l in LANGS]
    if not langs:
        raise RuntimeError("Choose at least one language.")
    if not egress.claude_allowed():
        raise RuntimeError("Claude is turned off in the studio's rules, so nothing was sent. Type each language yourself.")
    if not available():
        raise RuntimeError('Translation needs Claude on this computer: run "ant auth login" (or set ANTHROPIC_API_KEY) '
                           "and restart the studio. You can still type each language yourself.")
    import anthropic

    src = {k: (words.get(k) or "").strip() for k in FIELDS}
    keep = [x for x in (brand_name, product_name) if x]
    prompt = (
        "Translate this social media ad copy for each language listed. Write it the way a local copywriter would: "
        "natural, short and punchy, the same tone and meaning, not word for word. Keep each line about as short as "
        "the original (a headline reads at a glance: 3 to 7 words, or up to about 14 characters in Korean, Japanese "
        "or Chinese). Keep empty fields empty. Prices, numbers and percentages stay exactly as they are."
        + (f" Leave these names untranslated: {', '.join(keep)}." if keep else "")
        + (f" Never use these words or their translations: {', '.join(avoid)}." if avoid else "")
        + f"\n\nLanguages: {', '.join(f'{l} ({LANGS[l]})' for l in langs)}\n\nAd copy (JSON):\n{json.dumps(src, ensure_ascii=False)}")
    try:
        client = egress.claude("ad copy translation", chars=len(prompt))
    except egress.Blocked as e:
        raise RuntimeError(str(e)) from e
    try:
        resp = client.beta.messages.create(
            model=review.MODEL, max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": _schema(langs)}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as e:
        raise RuntimeError(f"Translation failed: {getattr(e, 'message', e)}") from e
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined to translate this copy. Type the languages yourself.")
    d = json.loads(next((b.text for b in resp.content if b.type == "text"), "{}"))
    out = {}
    for l in langs:
        w = d.get(l) or {}
        out[l] = {k: str(w.get(k) or "").strip()[:200] for k in FIELDS}
        for k in FIELDS:                       # a field left empty in the source stays empty
            if not src[k]:
                out[l][k] = ""
        out[l]["ad_cta"] = out[l]["ad_cta"] or DEFAULT_CTA[l]
    return out
