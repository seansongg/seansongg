"""Shared setup: a throwaway data folder, synthetic photos (never real product or family photos), the
offline mock provider only, no Claude, and fast polling so the whole suite runs in a minute or two."""
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

DATA = Path(tempfile.mkdtemp(prefix="studio-test-"))
os.environ["STUDIO_DATA_DIR"] = str(DATA)
for k in ("RUNWAYML_API_SECRET", "RUNWAY_KEY_FROM_PROXY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(k, None)
os.environ["STUDIO_REVIEW"] = "off"          # no Claude calls from tests, even on a machine that has it
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

import app.main as main  # noqa: E402
from app import recipes, worker  # noqa: E402
from app.providers import mock  # noqa: E402

mock.RENDER_SECONDS = 0.2
worker.POLL_SECONDS = 0.2
recipes.POLL = 0.2


def _product(path: Path) -> Path:
    """A grey box with a dark opening and a small silver latch, on a white studio background."""
    im = Image.new("RGB", (1200, 1000), (250, 250, 250))
    d = ImageDraw.Draw(im)
    d.rectangle([250, 380, 950, 760], fill=(140, 140, 145))
    d.rectangle([290, 400, 910, 520], fill=(20, 20, 30))
    d.rectangle([250, 180, 950, 390], fill=(150, 150, 155))
    d.rectangle([570, 640, 630, 700], fill=(200, 200, 205))
    im.save(path)
    return path


def _scene(path: Path, size=(1024, 1024), box=(300, 260, 720, 560)) -> Path:
    """A room: warm wall, wooden table, the grey box where `box` says."""
    im = Image.new("RGB", size, (232, 224, 210))
    d = ImageDraw.Draw(im)
    d.rectangle([0, int(size[1] * 0.62), size[0], size[1]], fill=(170, 130, 90))
    d.rectangle(box, fill=(140, 140, 145))
    d.rectangle([box[0] + 20, box[1] + 15, box[2] - 20, box[1] + 70], fill=(20, 20, 30))
    im.save(path)
    return path


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        yield c


@pytest.fixture(scope="session")
def photos(client, tmp_path_factory):
    d = tmp_path_factory.mktemp("photos")
    out = {}
    for name, path in (("product", _product(d / "product.png")),
                       ("scene", _scene(d / "scene.png")),
                       ("tall", _scene(d / "tall.png", (576, 1024), (180, 160, 400, 380))),
                       ("step0", _scene(d / "s0.png")), ("step1", _scene(d / "s1.png")), ("step2", _scene(d / "s2.png"))):
        with open(path, "rb") as fh:
            r = client.post("/api/assets", files={"file": (path.name, fh, "image/png")})
        assert r.status_code == 200, r.text
        from app import assets
        out[name] = assets.get(r.json()["id"])
    return out


def wait_run(client, rid: str, timeout: float = 120) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/runs/{rid}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.3)
    raise AssertionError(f"run {rid} did not finish")


def wait_until(fn, timeout: float = 60):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.3)
    raise AssertionError("condition not met in time")
