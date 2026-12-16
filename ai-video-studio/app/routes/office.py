"""Office layout: a floor plan from a size, teams and rooms picked on the screen, with what was moved, named or renamed
on the drawing laid back over it. Free, on this computer; nothing is stored."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import officeplan

api = APIRouter()


class TeamIn(BaseModel):
    name: str = Field("", max_length=40)
    headcount: int = Field(0, ge=0, le=300)
    people: list[str] = Field(default_factory=list, max_length=300)


class RoomIn(BaseModel):
    kind: str = Field("other", max_length=20)
    seats: int = Field(6, ge=0, le=30)
    count: int = Field(1, ge=1, le=20)


class OfficeReq(BaseModel):
    width: float | None = Field(None, gt=0, le=200)
    depth: float | None = Field(None, gt=0, le=200)
    area: float | None = Field(None, gt=0, le=40000)
    unit: str = Field("py", pattern="^(m2|py)$")
    teams: list[TeamIn] = Field(default_factory=list, max_length=60)
    rooms: list[RoomIn] = Field(default_factory=list, max_length=40)
    desk: str = Field("1400", pattern="^(1200|1400|1600)$")
    entrance: str = Field("center", pattern="^(left|center|right)$")
    lang: str = Field("en", pattern="^(en|ko|es)$")
    title: str = Field("", max_length=80)
    moves: dict[str, list[float]] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)


@api.post("/api/office-plan")
def office_plan(req: OfficeReq):
    try:
        if req.width and req.depth:
            w, d = req.width, req.depth
        elif req.area:
            w, d = officeplan.size_from_area(req.area, req.unit)
        else:
            raise officeplan.PlanError("Give the office's size: its area, or its width and depth in metres.")
        plan = officeplan.layout(w, d, officeplan.teams_from([t.model_dump() for t in req.teams]),
                                 officeplan.rooms_from([r.model_dump() for r in req.rooms], req.lang), req.desk, req.entrance)
        plan = officeplan.adjust(plan, req.moves, req.names, req.labels)
    except officeplan.PlanError as e:
        raise HTTPException(400, str(e))
    return {"plan": plan, "svg": officeplan.svg(plan, req.lang, req.title.strip())}
