"""Fill an offline demo studio with example work: three made-up products, a storyboard for each, a social ad set and a
listing, and one piece of work already through the art director and waiting on the client with a comment.

Free by design: it stops unless the studio it talks to runs offline (no Runway key, no Claude review), so nothing is
ever sent out or paid for. Start the studio offline first (start-mac.command, Enter at the key question), then:

    python scripts/demo_seed.py                      # the studio at http://localhost:8000
    python scripts/demo_seed.py http://localhost:8766

The product pictures are drawn by scripts/demo_products.py; no real brand, photo or person is used.
"""
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import demo_products  # noqa: E402

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")


def call(method: str, path: str, body=None, raw: bytes | None = None, ctype: str = "application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": ctype} if data is not None else {})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read() or b"null")


def upload(p: Path) -> str:
    edge = "----aurumdemo"
    body = (f"--{edge}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{p.name}\"\r\n"
            "Content-Type: image/png\r\n\r\n").encode() + p.read_bytes() + f"\r\n--{edge}--\r\n".encode()
    return call("POST", "/api/assets", raw=body, ctype=f"multipart/form-data; boundary={edge}")["id"]


def wait(rid: str, limit: float = 600) -> dict:
    end = time.time() + limit
    while time.time() < end:
        r = call("GET", f"/api/runs/{rid}")
        if r["status"] != "running":
            return r
        time.sleep(3)
    raise TimeoutError(rid)


SHOTS = {
    "mug": "Wide shot: the mug on a kitchen table, soft window light from the side // Push in\n"
           "Macro detail: extreme close-up of the gold rim, shallow depth of field // Static\n"
           "Hero shot: the mug centred and large, background in soft shadow // Pull back",
    "serum": "Medium shot: the bottle on a marble vanity, morning light // Push in\n"
             "Close-up: the dropper and the label, crisp // Static\n"
             "Hero shot: the bottle centred, warm glow behind // Pull back",
    "candle": "Wide shot: the candle tin on a wooden shelf at dusk // Push in\n"
              "Close-up: the linen label and the wick // Static\n"
              "Hero shot: the tin centred, lid beside it // Orbit left",
}


def main() -> None:
    h = call("GET", "/api/health")
    if h.get("runway_key") or h.get("claude"):
        sys.exit("This studio can spend money (a Runway key or Claude review is set). Start it offline and run again.")
    folder = Path(tempfile.mkdtemp(prefix="aurum_demo_"))
    made = demo_products.make(folder)
    ids = {k: upload(p) for k, (p, _) in made.items()}
    names = {k: n for k, (_, n) in made.items()}
    print("products uploaded:", ", ".join(ids))

    runs = {}
    for k in ids:
        r = call("POST", "/api/templates/storyboard_film/run",
                 {"fields": {"product_photo": ids[k], "product_name": names[k], "shots": SHOTS[k], "ratio": "9:16"}})
        runs[f"storyboard:{k}"] = r["id"]
    r = call("POST", "/api/templates/social_ads/run",
             {"fields": {"product_photo": ids["serum"], "product_name": names["serum"],
                         "ad_headline": "Ten drops, every morning", "ad_cta": "Shop now"}})
    runs["ads:serum"] = r["id"]
    r = call("POST", "/api/templates/amazon_listing/run",
             {"fields": {"product_photo": ids["candle"], "product_name": names["candle"],
                         "features": "Linen label: hand-tied\nBrushed tin: travels without a lid crack",
                         "life_headline": "A slower evening, anywhere.", "size": "8 x 8 x 5 cm"}})
    runs["listing:candle"] = r["id"]
    for name, rid in runs.items():
        r = wait(rid)
        print(f"{name}: {r['status']}" + (f" ({r['error']})" if r.get("error") else ""))

    # the mug storyboard taken all the way: stills approved, turned into clips (free here), cut on the timeline with
    # music and captions, so the timeline in a demo isn't an empty screen
    sb = runs["storyboard:mug"]
    shots = call("GET", f"/api/runs/{sb}")["fields"].get("_shots") or []
    for i in range(len(shots)):
        call("POST", f"/api/runs/{sb}/shots/{i}", {"approve": True})
    call("POST", f"/api/runs/{sb}/animate", {"takes": 1})
    clips, end = [], time.time() + 300
    while time.time() < end:
        sh = call("GET", f"/api/runs/{sb}")["fields"].get("_shots") or []
        jobs = [v["job"] for s_ in sh for v in s_.get("videos") or []]
        if jobs and all(call("GET", f"/api/jobs/{j}")["status"] in ("succeeded", "failed") for j in jobs):
            clips = [j for j in jobs if call("GET", f"/api/jobs/{j}")["status"] == "succeeded"]
            break
        time.sleep(3)
    if clips:
        music = folder / "demo_music.wav"
        import subprocess
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.05:duration=14",
                        *[a for fq in (220, 277, 330) for a in ("-f", "lavfi", "-i", f"sine=frequency={fq}:duration=14")],
                        "-filter_complex", "[1][2][3]amix=inputs=3,volume=0.5[ch];[0][ch]amix=inputs=2,afade=t=in:d=0.5,afade=t=out:st=12.5:d=1.5",
                        str(music)], check=True, timeout=60)
        edge = "----aurummusic"
        body = (f"--{edge}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"demo_music.wav\"\r\n"
                "Content-Type: audio/wav\r\n\r\n").encode() + music.read_bytes() + f"\r\n--{edge}--\r\n".encode()
        mid = call("POST", "/api/assets", raw=body, ctype=f"multipart/form-data; boundary={edge}")["id"]
        tl = call("POST", "/api/timelines", {"name": "Demo: teal mug, 9:16"})
        doc = {"format": "9:16", "crossfade": 0.4, "keep_sound": False, "transition": "fade", "cap_style": "box",
               "clips": [{"source": j, "in": 0, "out": 3.5, "label": f"Shot {n + 1}"} for n, j in enumerate(clips)],
               "music": {"asset": mid, "volume": 0.5, "label": "Demo music"},
               "captions": [{"start": 0.2, "end": 3.2, "text": "A slower morning."},
                            {"start": 3.4, "end": 6.6, "text": "A thin gold rim."},
                            {"start": 6.8, "end": 10.0, "text": "Made to be held."}]}
        call("PUT", f"/api/timelines/{tl['id']}", {"rev": tl.get("rev", 0), "doc": doc})
        print(f"timeline: {len(clips)} clips with music and captions")

    # one piece of work already through the art director, waiting on the client, with a client comment
    rid = runs["ads:serum"]
    base = f"/api/runs/{rid}/approval"
    tok = call("GET", base)["approval"]["token"]
    call("POST", base, {"action": "submit", "who": "Demo Maker", "role": "maker"})
    call("POST", base, {"action": "ad_approve", "who": "Demo AD", "role": "ad"})
    call("POST", f"/api/review/{tok}/comments", {"who": "Demo Client", "text": "Could the headline sit a little higher?"})
    print("ad set waiting for the client; its link:", f"{BASE}/review/{tok}")


if __name__ == "__main__":
    main()
