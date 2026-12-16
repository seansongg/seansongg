"""Office layout: who sits where, what rooms there are and how big the office is, drawn to scale in seconds.

A floor plan for planning and sharing, not a CAD drawing: the office is a rectangle, rooms line the back wall, desks
stand in pods of back-to-back rows with walkways, and a corridor runs from the entrance to the main aisle. Everything
is in metres; the drawing is SVG. All on this computer and free.

Teams (a name and how many people, optionally their names) and rooms (a kind, seats for a meeting room, how many)
come from big buttons on the screen; what a person then moves, names or renames on the drawing is laid back over each
new layout. Names stay in the browser and in a plan file the person saves; nothing is stored here.
"""
import html
import math

PYEONG = 3.305785          # square metres in one pyeong (평)

# space rules of thumb for a schematic plan (metres)
WALL = 0.6                 # desks keep this far from a wall, beyond their chairs
AISLE = 1.2                # main aisle along the rooms, and the corridor from the entrance
CHAIR = 1.0                # room for a chair behind a desk
WALKWAY = 0.8              # between the chairs of two pods back to back
POD_GAP = 1.2              # between pods side by side
POD_WIDE = 4               # at most this many desks along one side of a pod
DESKS = {"1200": (1.2, 0.7), "1400": (1.4, 0.7), "1600": (1.6, 0.8)}
DOOR = 1.0                 # the entrance opening

# rooms: (width, depth) by kind; a meeting room grows with its seats
ROOM_SIZE = {"phone": (1.2, 1.2), "kitchen": (3.0, 3.5), "reception": (3.0, 3.0), "storage": (2.0, 2.0),
             "focus": (2.0, 2.0), "server": (2.0, 2.5), "lounge": (4.0, 3.5), "other": (3.0, 3.0)}

TEAM_COLOURS = ["#7aa6c2", "#d9a066", "#8fb996", "#c792b8", "#e0c060", "#9a9ad6", "#d98c8c", "#7fbfb5"]

LABELS = {
    "en": {"entrance": "Entrance", "free": "free", "seats": "seats", "area": "Area", "people": "People",
           "desks": "Desks", "meeting": "Meeting seats", "per": "per person", "py": "pyeong", "scale": "5 m"},
    "ko": {"entrance": "입구", "free": "빈자리", "seats": "인", "area": "면적", "people": "인원",
           "desks": "책상", "meeting": "회의 좌석", "per": "1인당", "py": "평", "scale": "5 m"},
    "es": {"entrance": "Entrada", "free": "libre", "seats": "plazas", "area": "Superficie", "people": "Personas",
           "desks": "Mesas", "meeting": "Plazas de reunión", "per": "por persona", "py": "pyeong", "scale": "5 m"},
}


ROOM_NAMES = {
    "en": {"meeting": "Meeting room", "phone": "Phone booth", "kitchen": "Kitchen", "reception": "Reception",
           "storage": "Storage", "focus": "Focus room", "server": "Server room", "lounge": "Lounge", "other": "Room"},
    "ko": {"meeting": "회의실", "phone": "폰부스", "kitchen": "탕비실", "reception": "리셉션", "storage": "창고",
           "focus": "집중실", "server": "서버실", "lounge": "라운지", "other": "방"},
    "es": {"meeting": "Sala de reuniones", "phone": "Cabina", "kitchen": "Cocina", "reception": "Recepción",
           "storage": "Almacén", "focus": "Sala de concentración", "server": "Sala de servidores", "lounge": "Zona de descanso",
           "other": "Sala"},
}


class PlanError(ValueError):
    pass


def rooms_from(items: list[dict], lang: str = "en") -> list[dict]:
    """Rooms picked on the screen ({kind, seats, count}) as rooms with names in the screen's language."""
    names = ROOM_NAMES.get(lang, ROOM_NAMES["en"])
    out = []
    for it in items:
        kind = it.get("kind") if it.get("kind") in names else "other"
        count = int(it.get("count") or 1)
        if not 1 <= count <= 20:
            raise PlanError("At most 20 rooms of one kind.")
        seats = max(2, min(int(it.get("seats") or 6), 30)) if kind == "meeting" else 0
        base = names[kind] + ((f" {seats}인" if lang == "ko" else f" ({seats})") if kind == "meeting" else "")
        for i in range(count):
            out.append({"kind": kind, "name": base if count == 1 else f"{base} {chr(65 + i) if i < 26 else i + 1}", "seats": seats})
    return out


def teams_from(items: list[dict]) -> list[dict]:
    """Teams set on the screen ({name, headcount, people}); names typed for a team fill its first desks."""
    out = []
    for i, it in enumerate(items):
        people = [str(p).strip()[:30] for p in (it.get("people") or []) if str(p).strip()]
        n = max(int(it.get("headcount") or 0), len(people))
        if n <= 0:
            continue                                   # a team with nobody in it is simply not drawn
        if n > 300:
            raise PlanError("At most 300 people in one team.")
        out.append({"name": (str(it.get("name") or "").strip() or f"Team {i + 1}")[:40], "headcount": n, "people": people[:n]})
    return out


# ---------------------------------------------------------------- sizes
def size_from_area(area: float, unit: str = "m2", ratio: float = 1.5) -> tuple[float, float]:
    """Width and depth for an area in m² or pyeong, as a rectangle `ratio` times wider than deep."""
    m2 = area * (PYEONG if unit == "py" else 1.0)
    width = round((m2 * ratio) ** 0.5, 1)
    return width, round(m2 / width, 2)            # the area as given: 30 pyeong reads back as 30, not 29.9


def _room_size(r: dict) -> tuple[float, float]:
    if r["kind"] == "meeting":
        s = r["seats"]
        if s <= 4:
            return 3.0, 3.0
        if s <= 6:
            return 3.6, 3.6
        if s <= 8:
            return 4.2, 4.0
        if s <= 12:
            return 5.4, 4.2
        return round(5.4 + (s - 12) * 0.35, 1), 4.8
    return ROOM_SIZE[r["kind"]]


# ---------------------------------------------------------------- laying it out
def layout(width: float, depth: float, teams: list[dict], rooms: list[dict], desk: str = "1400",
           entrance: str = "center") -> dict:
    """Rooms along the back wall, then the main aisle, then pods of desks; a corridor from the entrance to the aisle."""
    if not (3 <= width <= 200 and 3 <= depth <= 200):
        raise PlanError("The office should be between 3 and 200 metres on each side.")
    if desk not in DESKS:
        raise PlanError("Desk size: 1200, 1400 or 1600 mm.")
    dw, dd = DESKS[desk]
    notes = []

    # rooms along the back wall, left to right; those that don't fit there go down the left wall
    placed, x, strip = [], 0.0, 0.0
    side = []
    for i, r in enumerate(rooms):
        w, d = _room_size(r)
        if min(w, d) > min(width, depth) or max(w, d) > max(width, depth):
            raise PlanError(f'"{r["name"]}" ({w:g} × {d:g} m) is bigger than the office.')
        if x + w <= width + 1e-6:
            placed.append({"id": f"r{i}", **r, "x": round(x, 2), "y": 0.0, "w": w, "d": d})
            x += w
            strip = max(strip, d)
        else:
            side.append((i, r, w, d))
    y = strip
    for i, r, w, d in side:
        w, d = (d, w) if w > d else (w, d)          # turned to stand along the wall
        if y + d > depth + 1e-6:
            raise PlanError(f"The rooms don't fit along the back and left walls of a {width:g} × {depth:g} m office. "
                            "Fewer or smaller rooms, or a bigger office.")
        placed.append({"id": f"r{i}", **r, "x": 0.0, "y": round(y, 2), "w": w, "d": d})
        y += d
    if strip > depth * 0.5:
        notes.append({"level": "warn", "text": f"The rooms take {strip:.1f} m of the office's {depth:g} m depth: few desks fit. "
                                               "Fewer or smaller rooms, or a deeper office."})

    # pods fill every part of the floor the rooms leave free (with an aisle in front of each room), never the corridor
    # that runs from the entrance to the back wall
    door_x = {"left": 2.0, "center": width / 2, "right": width - 2.0}.get(entrance, width / 2)
    door_x = min(max(door_x, AISLE), width - AISLE)
    blocked = [(r["x"] - AISLE, r["y"] - AISLE, r["x"] + r["w"] + AISLE, r["y"] + r["d"] + AISLE) for r in placed]
    blocked.append((door_x - AISLE / 2, -1.0, door_x + AISLE / 2, depth + 1.0))
    # rows of pods across the office, or columns of pods running back to front: whichever seats more
    pods = max((_pods(WALL, WALL, width - WALL, depth - WALL, blocked, dw, dd, along) for along in (True, False)),
               key=lambda ps: sum(len(p["desks"]) for p in ps))
    slots = [d for p in pods for d in p["desks"]]

    # teams in order: a team starts on a fresh pod whenever the pods left still seat everyone after it, so teams sit
    # together and share a pod only when space is short. Inside a pod, desks fill in facing pairs.
    need = sum(t["headcount"] for t in teams)
    order = []                                   # (pod index, desk) in seating order
    for pi, p in enumerate(pods):
        rows = [[d for d in p["desks"] if d["id"][len(p["id"]) + 1] == str(r)] for r in (0, 1)]
        for k in range(max(len(rows[0]), len(rows[1]))):
            order += [(pi, r[k]) for r in rows if k < len(r)]
    i, left_people = 0, need
    for ti, t in enumerate(teams):
        t["colour"] = TEAM_COLOURS[ti % len(TEAM_COLOURS)]
        if 0 < i < len(order) and order[i][0] == order[i - 1][0]:          # the pod in hand is partly used
            nxt = next((j for j in range(i, len(order)) if order[j][0] != order[i][0]), len(order))
            if len(order) - nxt >= left_people:
                i = nxt
        mine = [d for _, d in order[i:i + t["headcount"]]]
        for j, d in enumerate(mine):
            d["team"] = ti
            d["person"] = t["people"][j] if j < len(t["people"]) else ""
        t["seated"] = len(mine)
        i += len(mine)
        left_people -= t["headcount"]
    short = max(0, need - len(slots))
    if short:
        per_desk = (dw + POD_GAP / (2 * POD_WIDE)) * (2 * CHAIR + 2 * dd + WALKWAY) / 2
        notes.append({"level": "warn", "text": f"{short} desk(s) short: {len(slots)} fit for {need} people. "
                                               f"About {short * per_desk:.0f} m² more, or fewer or smaller rooms."})

    area = width * depth
    meet = sum(r["seats"] for r in placed if r["kind"] == "meeting")
    summary = {"area_m2": round(area, 1), "area_py": round(area / PYEONG, 1), "people": need, "desks": len(slots),
               "free": max(0, len(slots) - need), "meeting_rooms": sum(1 for r in placed if r["kind"] == "meeting"),
               "meeting_seats": meet, "m2_per_person": round(area / need, 1) if need else None}
    if need and summary["m2_per_person"] < 6:
        notes.append({"level": "warn", "text": f"About {summary['m2_per_person']:g} m² a person: very tight. "
                                               "Open-plan offices are often planned at about 8-12 m² a person."})
    return {"width": round(width, 2), "depth": round(depth, 2), "desk": desk, "entrance": round(door_x, 2),
            "rooms": placed, "pods": pods, "teams": teams, "summary": summary, "notes": notes}


def _free(lo: float, hi: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The parts of lo..hi that no cut covers."""
    out, at = [], lo
    for a, b in sorted(cuts):
        if b <= at:
            continue
        if a > at:
            out.append((at, min(a, hi)))
        at = max(at, b)
        if at >= hi:
            break
    if at < hi:
        out.append((at, hi))
    return [(a, b) for a, b in out if b > a]


def _pods(x0: float, y0: float, x1: float, y1: float, blocked: list[tuple], dw: float, dd: float, along: bool) -> list[dict]:
    """Pods in the rectangle (x0, y0)-(x1, y1), clear of every blocked rectangle (rooms with their aisle, the
    corridor). along: bands of two back-to-back rows run across the office (chairs face the back wall and the
    entrance); else they run back to front (chairs face the side walls)."""
    band = 2 * CHAIR + 2 * dd
    pods = []

    def pod(px, py, n, rows=(0, 1)):
        pid = f"p{len(pods)}"
        deep = CHAIR * len(rows) + dd * len(rows)
        if along:
            p = {"id": pid, "x": round(px, 2), "y": round(py, 2), "w": round(n * dw, 2), "d": round(deep, 2), "desks": []}
            for row in rows:
                for k in range(n):
                    p["desks"].append({"id": f"{pid}d{row}{k}", "x": round(px + k * dw, 2), "y": round(py + CHAIR + row * dd, 2),
                                       "w": dw, "d": dd, "facing": "up" if row == 0 else "down", "team": None, "person": ""})
        else:
            p = {"id": pid, "x": round(px, 2), "y": round(py, 2), "w": round(deep, 2), "d": round(n * dw, 2), "desks": []}
            for row in rows:
                for k in range(n):
                    p["desks"].append({"id": f"{pid}d{row}{k}", "x": round(px + CHAIR + row * dd, 2), "y": round(py + k * dw, 2),
                                       "w": dd, "d": dw, "facing": "left" if row == 0 else "right", "team": None, "person": ""})
        pods.append(p)

    def run(lo, hi, place):                      # pods side by side along one free stretch
        at = lo
        while at + dw <= hi + 1e-6:
            n = min(POD_WIDE, int((hi - at + 1e-6) // dw))
            place(at, n)
            at += n * dw + POD_GAP

    if along:
        by = y0
        while by + band <= y1 + 1e-6:
            cuts = [(b[0], b[2]) for b in blocked if b[1] < by + band and b[3] > by]
            for lo, hi in _free(x0, x1, cuts):
                run(lo, hi, lambda at, n: pod(at, by, n))
            by += band + WALKWAY
        if y1 - by >= CHAIR + dd - 1e-6:           # room left for one row of desks against the front wall
            cuts = [(b[0], b[2]) for b in blocked if b[1] < y1 and b[3] > by]
            for lo, hi in _free(x0, x1, cuts):
                run(lo, hi, lambda at, n: pod(at, y1 - CHAIR - dd, n, (0,)))
    else:
        bx = x0
        while bx + band <= x1 + 1e-6:
            cuts = [(b[1], b[3]) for b in blocked if b[0] < bx + band and b[2] > bx]
            for lo, hi in _free(y0, y1, cuts):
                run(lo, hi, lambda at, n: pod(bx, at, n))
            bx += band + WALKWAY
        if x1 - bx >= CHAIR + dd - 1e-6:           # room left for one column of desks against the side wall
            cuts = [(b[1], b[3]) for b in blocked if b[0] < x1 and b[2] > bx]
            for lo, hi in _free(y0, y1, cuts):
                run(lo, hi, lambda at, n: pod(x1 - CHAIR - dd, at, n, (0,)))
    return pods

# ---------------------------------------------------------------- moving things by hand
def _boxes(plan: dict) -> list[tuple[str, float, float, float, float, str]]:
    return ([(r["id"], r["x"], r["y"], r["w"], r["d"], r["name"]) for r in plan["rooms"]]
            + [(p["id"], p["x"], p["y"], p["w"], p["d"], "desks") for p in plan["pods"]])


def move(plan: dict, item: str, x: float, y: float) -> dict:
    """Move a room or a pod (its desks with it), kept inside the walls and on a 10 cm grid."""
    for kind in ("rooms", "pods"):
        for it in plan[kind]:
            if it["id"] != item:
                continue
            top = lambda room: math.floor(room * 10 + 1e-9) / 10           # the last grid line still inside the wall
            nx = min(round(max(x, 0.0), 1), top(plan["width"] - it["w"]))
            ny = min(round(max(y, 0.0), 1), top(plan["depth"] - it["d"]))
            dx, dy = nx - it["x"], ny - it["y"]
            it["x"], it["y"] = nx, ny
            for d in it.get("desks", []):
                d["x"], d["y"] = round(d["x"] + dx, 2), round(d["y"] + dy, 2)
            return plan
    raise PlanError("There's nothing with that id on the plan.")



def adjust(plan: dict, moves: dict | None = None, names: dict | None = None, labels: dict | None = None) -> dict:
    """What a person changed on the drawing, laid back over a fresh layout: rooms and pods moved, names written on
    desks, rooms renamed. Changes to things the new layout no longer has are dropped; overlaps are noted."""
    ids = {it["id"] for k in ("rooms", "pods") for it in plan[k]}
    for item, xy in (moves or {}).items():
        if item in ids and isinstance(xy, (list, tuple)) and len(xy) == 2:
            move(plan, item, float(xy[0]), float(xy[1]))
    desks = {d["id"]: d for p in plan["pods"] for d in p["desks"]}
    for did, name in (names or {}).items():
        if did in desks:
            desks[did]["person"] = str(name).strip()[:30]
    rooms = {r["id"]: r for r in plan["rooms"]}
    for rid, name in (labels or {}).items():
        if rid in rooms and str(name).strip():
            rooms[rid]["name"] = str(name).strip()[:40]
    plan["notes"] = [n for n in plan["notes"] if " overlap." not in n["text"]] + overlaps(plan)
    return plan

def overlaps(plan: dict) -> list[dict]:
    """Rooms and pods drawn on top of each other after a move."""
    out, bx = [], _boxes(plan)
    for i in range(len(bx)):
        for j in range(i + 1, len(bx)):
            a, b = bx[i], bx[j]
            if a[1] < b[1] + b[3] - 0.05 and b[1] < a[1] + a[3] - 0.05 and a[2] < b[2] + b[4] - 0.05 and b[2] < a[2] + a[4] - 0.05:
                out.append({"level": "warn", "text": f'"{a[5]}" and "{b[5]}" overlap.'})
    return out


# ---------------------------------------------------------------- drawing
def svg(plan: dict, lang: str = "en", title: str = "") -> str:
    """The plan drawn to scale: walls, the entrance, rooms with their names, desks coloured by team with names, a
    legend, the totals and a 5 m scale bar. Every room and pod carries data-id so the screen can drag it."""
    L = LABELS.get(lang, LABELS["en"])
    W, D = plan["width"], plan["depth"]
    px = max(24.0, min(90.0, 1500.0 / max(W, D * 1.3)))     # pixels per metre
    pad, head = 40.0, 70.0 if title else 30.0
    teams = plan["teams"]
    legend_h = 36.0 * (len(teams) + 4) + 30
    vw, vh = W * px + 2 * pad, D * px + pad + head + legend_h
    e = html.escape
    X = lambda m: pad + m * px
    Y = lambda m: head + m * px
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:.0f} {vh:.0f}" width="{vw:.0f}" height="{vh:.0f}" '
           f'font-family="Pretendard, Jost, Helvetica, Arial, sans-serif" data-px="{px:.4f}" data-pad="{pad:.1f}" data-head="{head:.1f}">',
           '<rect width="100%" height="100%" fill="#ffffff"/>']
    if title:
        out.append(f'<text x="{pad}" y="{head - 28}" font-size="26" font-weight="600" fill="#26272a">{e(title)}</text>')
    out.append(f'<rect x="{X(0)}" y="{Y(0)}" width="{W * px:.1f}" height="{D * px:.1f}" fill="#fafaf8" stroke="#26272a" stroke-width="5"/>')
    dx = plan["entrance"]
    out.append(f'<line x1="{X(dx - DOOR / 2):.1f}" y1="{Y(D):.1f}" x2="{X(dx + DOOR / 2):.1f}" y2="{Y(D):.1f}" stroke="#fafaf8" stroke-width="8"/>')
    out.append(f'<path d="M{X(dx - DOOR / 2):.1f} {Y(D):.1f} A{DOOR * px:.1f} {DOOR * px:.1f} 0 0 1 {X(dx + DOOR / 2):.1f} {Y(D) - DOOR * px:.1f}" '
               f'fill="none" stroke="#9a9a9a" stroke-width="1.5" stroke-dasharray="4 3"/>')
    out.append(f'<text x="{X(dx):.1f}" y="{Y(D) + 22:.1f}" font-size="15" text-anchor="middle" fill="#45484c">{e(L["entrance"])}</text>')
    fs = max(11.0, min(16.0, px * 0.22))
    for r in plan["rooms"]:
        x, y, w, d = X(r["x"]), Y(r["y"]), r["w"] * px, r["d"] * px
        fill = "#eef1f4" if r["kind"] == "meeting" else "#f2efe9"
        out.append(f'<g data-id="{r["id"]}" class="op-item"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{d:.1f}" fill="{fill}" '
                   f'stroke="#26272a" stroke-width="2.5"/>')
        out.append(f'<text x="{x + w / 2:.1f}" y="{y + d / 2 - 2:.1f}" font-size="{fs:.0f}" text-anchor="middle" fill="#26272a" font-weight="600">{e(r["name"])}</text>')
        sub = f'{r["seats"]}{L["seats"] if lang == "ko" else " " + L["seats"]} · ' if r["kind"] == "meeting" else ""
        out.append(f'<text x="{x + w / 2:.1f}" y="{y + d / 2 + fs + 2:.1f}" font-size="{fs * 0.85:.0f}" text-anchor="middle" fill="#45484c">'
                   f'{e(sub)}{r["w"]:g}×{r["d"]:g} m</text></g>')
    nf = max(8.0, min(13.0, px * 0.16))
    for p in plan["pods"]:
        out.append(f'<g data-id="{p["id"]}" class="op-item"><rect x="{X(p["x"]):.1f}" y="{Y(p["y"]):.1f}" width="{p["w"] * px:.1f}" '
                   f'height="{p["d"] * px:.1f}" fill="transparent"/>')
        for dk in p["desks"]:
            x, y, w, d = X(dk["x"]), Y(dk["y"]), dk["w"] * px, dk["d"] * px
            colour = teams[dk["team"]]["colour"] if dk["team"] is not None else "#ffffff"
            out.append(f'<rect data-desk="{dk["id"]}" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{d:.1f}" fill="{colour}" stroke="#26272a" stroke-width="1.2"/>')
            off = CHAIR * px * 0.45
            cx, cy = {"up": (x + w / 2, y - off), "down": (x + w / 2, y + d + off),
                      "left": (x - off, y + d / 2), "right": (x + w + off, y + d / 2)}[dk["facing"]]
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{CHAIR * px * 0.22:.1f}" fill="none" stroke="#9a9a9a" stroke-width="1.2"/>')
            label = dk["person"] or ("" if dk["team"] is not None or nf < 10 else L["free"])
            if label:
                turn = f' transform="rotate(-90 {x + w / 2:.1f} {y + d / 2:.1f})"' if d > w else ""
                out.append(f'<text x="{x + w / 2:.1f}" y="{y + d / 2 + nf * 0.35:.1f}" font-size="{nf:.0f}" text-anchor="middle" '
                           f'fill="#26272a" pointer-events="none"{turn}>{e(label[:14])}</text>')
        out.append('</g>')
    # scale bar: 5 m
    sy = Y(D) + 44
    out.append(f'<line x1="{X(0):.1f}" y1="{sy:.1f}" x2="{X(5):.1f}" y2="{sy:.1f}" stroke="#26272a" stroke-width="3"/>')
    for m in (0, 5):
        out.append(f'<line x1="{X(m):.1f}" y1="{sy - 6:.1f}" x2="{X(m):.1f}" y2="{sy + 6:.1f}" stroke="#26272a" stroke-width="2"/>')
    out.append(f'<text x="{X(5) + 10:.1f}" y="{sy + 5:.1f}" font-size="14" fill="#26272a">{L["scale"]}</text>')
    # legend and totals
    s = plan["summary"]
    ly = sy + 40
    for t in teams:
        out.append(f'<rect x="{pad}" y="{ly - 13:.1f}" width="22" height="16" fill="{t["colour"]}" stroke="#26272a" stroke-width="1"/>')
        short = f' ({t["seated"]}/{t["headcount"]})' if t["seated"] < t["headcount"] else ""
        out.append(f'<text x="{pad + 32}" y="{ly:.1f}" font-size="16" fill="#26272a">{e(t["name"])} · {t["headcount"]}{e(short)}</text>')
        ly += 36
    if s["free"]:
        out.append(f'<rect x="{pad}" y="{ly - 13:.1f}" width="22" height="16" fill="#ffffff" stroke="#26272a" stroke-width="1"/>')
        out.append(f'<text x="{pad + 32}" y="{ly:.1f}" font-size="16" fill="#26272a">{L["free"]} · {s["free"]}</text>')
        ly += 36
    per = (f' · {L["per"]} {s["m2_per_person"]:g} m²' if lang == "ko" else f' · {s["m2_per_person"]:g} m² {L["per"]}') if s["m2_per_person"] else ""
    out.append(f'<text x="{pad}" y="{ly + 6:.1f}" font-size="16" fill="#26272a">{L["area"]} {W:g} × {D:g} m = {s["area_m2"]:g} m² '
               f'({s["area_py"]:g} {L["py"]}){per}</text>')
    out.append(f'<text x="{pad}" y="{ly + 40:.1f}" font-size="16" fill="#26272a">{L["people"]} {s["people"]} · {L["desks"]} {s["desks"]} '
               f'({L["free"]} {s["free"]}) · {L["meeting"]} {s["meeting_seats"]}</text>')
    out.append("</svg>")
    return "\n".join(out)
