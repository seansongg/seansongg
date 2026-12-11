"""Measures a light-match run (scripts/light_match_check.js) and prints PASS/FAIL per scene. Free, offline.

    python scripts/light_match_measure.py <outdir> <studio data dir>

For each scene it compares the relit still with today's studio still (the light set's own renders, read from the data
dir) and the placed composites with and without the reflection:
  lean        brighter on the side the light comes from, by at least 0.15 of the mean
  lit/far     the lit third 0.3 to 2 stops above the far third
  brightness  the product's average within 3% of today's (colours kept, brightness as the studio still)
  shadows     the darkest 5% keep at least half of today's level
  colour      kept: hue within 1 degree and chroma within 5%; scene light: hue within 7 degrees
  shape       no pixel's coverage changed
  reflection  the faint reflection moves the surface under the foot by at least 3 L* levels
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import relight, scenelight  # noqa: E402


def lab_l(im):
    lin = relight.to_lin(np.asarray(im.convert("RGB"), float)) @ relight.Y
    return np.where(lin > 0.008856, 116 * np.cbrt(lin) - 16, 903.3 * lin)


def main(out: Path, data: Path):
    run = json.loads((out / "run.json").read_text())
    inputs = data / "inputs"
    ok_all = True
    for s in run["scenes"]:
        ls = s.get("lightset") or {}
        lid = ls.get("lightset")
        print(f"\n== {s['name']}: {s.get('light')}  [{s.get('camera')}]")
        if not lid:
            print("  FAIL no light set made:", s.get("msg"))
            ok_all = False
            continue
        meta = json.loads((inputs / "lightsets" / f"{lid}.json").read_text())
        part = lambda k: Image.open(next(inputs.glob(meta["parts"][k] + ".png")))
        today, key = part("today"), part("key")
        est = meta["est"]
        lt = scenelight.render_light(est, meta["choice"], "natural")
        rows = []
        for colour in ("off", "subtle"):
            lit, _, info = relight.relight(today, key, lt[2], colour, est, 0)
            c = relight.check(today, lit, lt[0])
            side = np.sign(np.sin(np.radians(lt[0])))
            rows.append((f"{colour}: lean {c['lean']:+.2f} on the light's side", np.sign(c["lean"]) == side and abs(c["lean"]) >= 0.15))
            rows.append((f"{colour}: lit/far {c['lit_far_stops']:.2f} stops", 0.3 <= c["lit_far_stops"] <= 2.0))
            rows.append((f"{colour}: brightness {c['mean_vs_today']:.3f} x today", 0.97 <= c["mean_vs_today"] <= 1.03 or colour == "subtle"))
            rows.append((f"{colour}: shadows p05 {c['p05_vs_today']:.2f} x today", c["p05_vs_today"] >= 0.5))
            if colour == "off":
                rows.append((f"off: hue {c['hue_deg']:.2f} deg, chroma {c['chroma_ratio']:.3f}", c["hue_deg"] <= 1 and 0.95 <= c["chroma_ratio"] <= 1.05))
            else:
                rows.append((f"subtle: hue {info['hue_deg']:.2f} deg against white light", info["hue_deg"] <= 7))
            rows.append((f"{colour}: shape {c['shape_px']} px changed", c["shape_px"] == 0))
        if s.get("reflect"):
            none, faint = Image.open(out / f"{s['name']}_after_off.jpg"), Image.open(out / f"{s['name']}_after_refl_faint.jpg")
            d = np.abs(lab_l(faint) - lab_l(none))
            H, W = d.shape
            fy, cx = int(s["y"] * H), int(s["x"] * W)
            ph = int(s["size"] * H)
            band = d[fy + int(0.03 * ph): fy + int(0.30 * ph), cx - ph // 4: cx + ph // 4]     # right under the product
            above = d[: max(1, fy - ph - 5)]
            rows.append((f"reflection: band dL* {band.mean():.1f}, above {above.mean():.2f}", band.mean() >= 3 and above.mean() < 0.5))
        for text, ok in rows:
            print(f"  {'PASS' if ok else 'FAIL'} {text}")
            ok_all &= bool(ok)
    print("\nforeign requests:", len(run["foreign"]), "page errors:", len(run["errors"]))
    ok_all &= not run["foreign"] and not run["errors"]
    print("ALL PASS" if ok_all else "SOME FAILED")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
