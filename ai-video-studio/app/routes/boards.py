"""Moodboards."""
import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import assets, boards, store
from ..config import OUTPUTS

api = APIRouter()


class BoardReq(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    project_code: str | None = Field(None, max_length=40)
    notes: str | None = Field(None, max_length=600)
    items: list[dict] | None = None   # [{asset, role}]


class BoardAddReq(BaseModel):
    asset: str | None = None
    job: str | None = None            # add a finished image from the library
    role: str = "style"



# ---------- moodboards ----------
@api.get("/api/boards")
def list_boards():
    return boards.all_boards()


@api.post("/api/boards")
def new_board(req: BoardReq):
    if not req.name:
        raise HTTPException(400, "Give the board a name.")
    return boards.create(req.name, req.project_code or "", req.notes or "")


@api.put("/api/boards/{bid}")
def edit_board(bid: str, req: BoardReq):
    return boards.update(bid, **req.model_dump())


@api.delete("/api/boards/{bid}")
def remove_board(bid: str):
    boards.delete(bid)
    return {"ok": True}


@api.post("/api/boards/{bid}/items")
def add_to_board(bid: str, req: BoardAddReq):
    aid = req.asset
    if req.job:
        j = store.get_job(req.job)
        aid = ((j or {}).get("inputs", {}).get("result_asset") or {}).get("id")
        if not aid and j and j["status"] == "succeeded" and j.get("inputs", {}).get("thumb"):
            # a video: keep its poster frame as the reference
            src = OUTPUTS / j["inputs"]["thumb"]
            copy = OUTPUTS / f"board_{uuid.uuid4().hex[:8]}.jpg"
            copy.write_bytes(src.read_bytes())
            aid = assets.register(copy, origin=req.job)["id"]
    if not aid:
        raise HTTPException(400, "Nothing to add.")
    return boards.add_item(bid, aid, req.role)
