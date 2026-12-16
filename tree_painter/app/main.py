"""Tree Painter: paint on an 'unrolled' canvas, stream the spiral pixels to WLED."""
import asyncio
import colorsys
import json
import math
import os
import re
import secrets
import socket
import time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

OPTIONS_PATH = Path(os.environ.get("OPTIONS_PATH", "/data/options.json"))
LAYOUT_PATH = Path(os.environ.get("LAYOUT_PATH", "/data/layout.json"))
SETTINGS_PATH = Path(os.environ.get("SETTINGS_PATH", "/data/settings.json"))
DEFAULTS = {
    "wled_host": "192.168.1.50",
    "protocol": "ddp",
    "pixel_count": 350,
    "turns": 12,
    "tree_height_m": 2.0,
    "fps": 30,
    "brightness": 255,
    "sacn_start_universe": 1,
    "idle_release_minutes": 0,
}


def load_options() -> dict:
    opts = dict(DEFAULTS)
    if OPTIONS_PATH.exists():
        opts.update(json.loads(OPTIONS_PATH.read_text()))
    return opts


OPT = load_options()
N = int(OPT["pixel_count"])
GW, GH = 96, 128  # painting grid: angle x height


# ---------------------------------------------------------------- layout
class Layout:
    """Where each pixel sits on the tree.

    turns   number of wraps between first and last pixel
    phase   rotation of the whole spiral, 0..1 of a turn (moves the canvas seam)
    bottom  height of the first pixel above the tree bottom (0..1)
    top     gap between the last pixel and the tree top (0..1)
    taper   0 = cylinder, 0.9 = cone whose top radius is 10% of the bottom
    reverse spiral winds the other way round
    flip_v  strip starts at the top instead of the bottom
    """

    LIMITS = {
        "turns": (0.5, 60.0),
        "phase": (0.0, 1.0),
        "bottom": (0.0, 0.5),
        "top": (0.0, 0.5),
        "taper": (0.0, 0.95),
    }

    def __init__(self):
        self.p = {
            "turns": float(OPT["turns"]),
            "phase": 0.0,
            "bottom": 0.0,
            "top": 0.0,
            "taper": 0.0,
            "reverse": False,
            "flip_v": False,
        }
        self.defaults = dict(self.p)
        try:
            if LAYOUT_PATH.exists():
                self.update(json.loads(LAYOUT_PATH.read_text()), save=False)
        except (OSError, ValueError):
            pass
        self.compute()

    def update(self, changes: dict, save: bool = True) -> None:
        for k, v in changes.items():
            if k in self.LIMITS:
                lo, hi = self.LIMITS[k]
                self.p[k] = min(hi, max(lo, float(v)))
            elif k in ("reverse", "flip_v"):
                self.p[k] = bool(v)
        if self.p["bottom"] + self.p["top"] > 0.9:
            self.p["top"] = 0.9 - self.p["bottom"]
        self.compute()
        if save:
            try:
                LAYOUT_PATH.parent.mkdir(parents=True, exist_ok=True)
                LAYOUT_PATH.write_text(json.dumps(self.p))
            except OSError:
                pass

    def reset(self) -> None:
        self.update(self.defaults)

    def compute(self) -> None:
        p = self.p
        a = p["taper"]
        sign = -1.0 if p["reverse"] else 1.0
        uv = []
        for i in range(N):
            s = i / (N - 1) if N > 1 else 0.0
            if p["flip_v"]:
                s = 1.0 - s
            # With constant pitch the wire is longer near the wide bottom, so
            # equal pixel spacing along the wire means unequal spacing in height.
            if a < 1e-6:
                h = s
            else:
                h = (1.0 - math.sqrt(max(0.0, 1.0 - 2.0 * a * s * (1.0 - a / 2.0)))) / a
            u = (p["phase"] + sign * p["turns"] * h) % 1.0
            v = p["bottom"] + h * (1.0 - p["bottom"] - p["top"])
            uv.append((u, v))
        self.uv = uv
        # canvas y=0 is the top of the tree
        self.offsets = [
            (min(GH - 1, int((1 - v) * (GH - 1) + 0.5)) * GW + min(GW - 1, int(u * GW))) * 3
            for u, v in uv
        ]


layout = Layout()


# ---------------------------------------------------------------- global colour adjust
class Adjust:
    """Applied to the painted image on its way to the tree (not to test patterns)."""

    def __init__(self):
        self.p = {"saturation": 1.0, "brightness": 1.0}
        try:
            if SETTINGS_PATH.exists():
                self.update(json.loads(SETTINGS_PATH.read_text()), save=False)
        except (OSError, ValueError):
            pass

    def update(self, changes: dict, save: bool = True) -> None:
        if "saturation" in changes:
            self.p["saturation"] = min(2.0, max(0.0, float(changes["saturation"])))
        if "brightness" in changes:
            self.p["brightness"] = min(1.0, max(0.0, float(changes["brightness"])))
        if save:
            try:
                SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
                SETTINGS_PATH.write_text(json.dumps(self.p))
            except OSError:
                pass


adjust = Adjust()


@lru_cache(maxsize=8192)
def _adj(r: int, g: int, b: int, sat: float, bri: float) -> bytes:
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    r2, g2, b2 = colorsys.hsv_to_rgb(h, min(1.0, s * sat), min(1.0, v * bri))
    return bytes((round(r2 * 255), round(g2 * 255), round(b2 * 255)))


def adjust_frame(raw: bytes) -> bytes:
    sat, bri = round(adjust.p["saturation"], 2), round(adjust.p["brightness"], 2)
    if sat == 1.0 and bri == 1.0:
        return raw
    out = bytearray(len(raw))
    for i in range(0, len(raw), 3):
        out[i : i + 3] = _adj(raw[i], raw[i + 1], raw[i + 2], sat, bri)
    return bytes(out)


# ---------------------------------------------------------------- test patterns
def _hsv(h: float, s: float = 1.0, v: float = 1.0) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def _circ(a: float, b: float) -> float:
    d = abs(a - b) % 1.0
    return min(d, 1.0 - d)


class TestPattern:
    MODES = ("off", "spokes", "rings", "rainbow", "ends", "pixel")

    def __init__(self):
        self.mode = "off"
        self.index = 0

    def frame(self) -> bytes:
        out = bytearray(N * 3)
        for i, (u, v) in enumerate(layout.uv):
            c = (0, 0, 0)
            if self.mode == "spokes":
                # white seam at the canvas edge (u=0), then red / green / blue quarter spokes
                for pos, col in ((0.0, (255, 255, 255)), (0.25, (255, 0, 0)),
                                 (0.5, (0, 255, 0)), (0.75, (0, 0, 255))):
                    if _circ(u, pos) < 0.02:
                        c = col
            elif self.mode == "rings":
                k = round(v * 10)
                if abs(v * 10 - k) < 0.12:
                    c = (255, 255, 255) if k in (0, 10) else ((255, 200, 0) if k % 2 else (0, 220, 255))
            elif self.mode == "rainbow":
                c = _hsv(i / max(1, N - 1) * 0.85)
            elif self.mode == "ends":
                if i < 5:
                    c = (0, 255, 0)
                elif i >= N - 5:
                    c = (255, 0, 0)
                elif i % 50 == 0:
                    c = (0, 0, 255)
            elif self.mode == "pixel":
                if i == self.index:
                    c = (255, 255, 255)
            out[i * 3 : i * 3 + 3] = bytes(c)
        return bytes(out)


test = TestPattern()


# ---------------------------------------------------------------- outputs
class DDPOutput:
    def __init__(self, host: str):
        self.addr = (host, 4048)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seq = 0

    def send(self, rgb: bytes) -> None:
        # DDP header: flags(V1|PUSH), seq, type, id, offset(4), length(2)
        chunk = 1440
        for off in range(0, len(rgb), chunk):
            part = rgb[off : off + chunk]
            last = off + chunk >= len(rgb)
            self.seq = self.seq % 15 + 1
            hdr = bytes([0x41 if last else 0x40, self.seq, 0x01, 0x01])
            hdr += off.to_bytes(4, "big") + len(part).to_bytes(2, "big")
            self.sock.sendto(hdr + part, self.addr)

    def close(self) -> None:
        self.sock.close()


class SACNOutput:
    PIXELS_PER_UNIVERSE = 170  # 510 channels, whole pixels only

    def __init__(self, host: str, start_universe: int, fps: int):
        import sacn

        self.start = start_universe
        self.sender = sacn.sACNsender(
            fps=fps,
            source_name="TreePainter",
            bind_address=os.environ.get("SACN_BIND_ADDRESS", "0.0.0.0"),
        )
        self.sender.start()
        self.universes = math.ceil(N / self.PIXELS_PER_UNIVERSE)
        for k in range(self.universes):
            u = self.start + k
            self.sender.activate_output(u)
            self.sender[u].multicast = False
            self.sender[u].destination = host

    def send(self, rgb: bytes) -> None:
        step = self.PIXELS_PER_UNIVERSE * 3
        for k in range(self.universes):
            self.sender[self.start + k].dmx_data = tuple(rgb[k * step : (k + 1) * step])

    def close(self) -> None:
        self.sender.stop()


def make_output():
    if OPT["protocol"] == "sacn":
        return SACNOutput(OPT["wled_host"], int(OPT["sacn_start_universe"]), int(OPT["fps"]))
    return DDPOutput(OPT["wled_host"])


# ---------------------------------------------------------------- state
class Tree:
    def __init__(self):
        self.grid = bytearray(GW * GH * 3)
        self.active = True
        self.last_paint = time.time()

    def fill(self, rgb: tuple[int, int, int]) -> None:
        self.grid[:] = bytes(rgb) * (GW * GH)
        self.touch()

    def touch(self) -> None:
        self.last_paint = time.time()
        self.active = True

    def stamp(self, cx: float, cy: float, r: float, rgb: tuple[int, int, int]) -> None:
        ri = int(math.ceil(r))
        x0, y0 = int(round(cx)), int(round(cy))
        col = bytes(rgb)
        for dy in range(-ri, ri + 1):
            y = y0 + dy
            if not 0 <= y < GH:
                continue
            for dx in range(-ri, ri + 1):
                if dx * dx + dy * dy <= r * r:
                    x = (x0 + dx) % GW  # wrap around the tree
                    o = (y * GW + x) * 3
                    self.grid[o : o + 3] = col

    def stroke(self, x0, y0, x1, y1, r, rgb) -> None:
        dx = x1 - x0
        if dx > 0.5:
            dx -= 1
        elif dx < -0.5:
            dx += 1
        gx0, gy0 = x0 * GW, y0 * (GH - 1)
        gdx, gdy = dx * GW, (y1 - y0) * (GH - 1)
        steps = max(1, int(math.hypot(gdx, gdy)))
        for s in range(steps + 1):
            f = s / steps
            self.stamp(gx0 + gdx * f, gy0 + gdy * f, r, rgb)
        self.touch()

    def frame(self) -> bytes:
        g = self.grid
        out = bytearray(N * 3)
        for i, o in enumerate(layout.offsets):
            out[i * 3 : i * 3 + 3] = g[o : o + 3]
        return bytes(out)


tree = Tree()


def current_frame() -> bytes:
    return test.frame() if test.mode != "off" else adjust_frame(tree.frame())


def apply_brightness(rgb: bytes) -> bytes:
    b = int(OPT["brightness"])
    if b >= 255:
        return rgb
    return bytes(c * b // 255 for c in rgb)


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


async def stream_loop(output) -> None:
    period = 1.0 / int(OPT["fps"])
    idle = float(OPT["idle_release_minutes"]) * 60
    while True:
        if tree.active and idle and test.mode == "off" and time.time() - tree.last_paint > idle:
            tree.active = False  # stop sending -> WLED returns to its own state
        if tree.active:
            try:
                output.send(apply_brightness(current_frame()))
            except OSError:
                pass
        await asyncio.sleep(period)


@asynccontextmanager
async def lifespan(app: FastAPI):
    output = make_output()
    task = asyncio.create_task(stream_loop(output))
    yield
    task.cancel()
    output.close()


app = FastAPI(lifespan=lifespan)
STATIC = Path(__file__).parent / "static"


# ---------------------------------------------------------------- collaboration hub
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class Hub:
    """All connected browsers. Every change is applied once on the server, then
    forwarded to everyone except the sender (who already drew it locally)."""

    def __init__(self):
        self.clients: dict[str, WebSocket] = {}

    async def broadcast(self, msg: dict, exclude: Optional[str] = None) -> None:
        data = json.dumps(msg)
        for cid, sock in list(self.clients.items()):
            if cid == exclude:
                continue
            try:
                await sock.send_text(data)
            except Exception:
                self.clients.pop(cid, None)


hub = Hub()


# ---------------------------------------------------------------- API
def layout_payload() -> dict:
    return {
        "params": layout.p,
        "layout": [[round(u, 4), round(v, 4)] for u, v in layout.uv],
    }


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
def config():
    return {
        "grid": [GW, GH],
        "pixels": N,
        "active": tree.active,
        "test": {"mode": test.mode, "index": test.index},
        "adjust": adjust.p,
        **layout_payload(),
    }


@app.get("/api/grid")
def get_grid():
    return Response(bytes(tree.grid), media_type="application/octet-stream")


@app.get("/api/frame")
def get_frame():
    """The RGB values currently being sent (before the add-on's brightness cap)."""
    return Response(current_frame(), media_type="application/octet-stream")


class Src(BaseModel):
    src: Optional[str] = None  # id of the calling browser, so it is not sent its own change back


class LayoutUpdate(Src):
    turns: Optional[float] = None
    phase: Optional[float] = None
    bottom: Optional[float] = None
    top: Optional[float] = None
    taper: Optional[float] = None
    reverse: Optional[bool] = None
    flip_v: Optional[bool] = None


@app.post("/api/layout")
async def post_layout(body: LayoutUpdate):
    changes = body.model_dump(exclude_none=True)
    changes.pop("src", None)
    layout.update(changes)
    payload = layout_payload()
    await hub.broadcast({"type": "layout", **payload}, exclude=body.src)
    return payload


@app.post("/api/layout/reset")
async def post_layout_reset(body: Src):
    layout.reset()
    payload = layout_payload()
    await hub.broadcast({"type": "layout", **payload}, exclude=body.src)
    return payload


class TestUpdate(Src):
    mode: str = "off"
    index: int = 0


@app.post("/api/test")
async def post_test(body: TestUpdate):
    test.mode = body.mode if body.mode in TestPattern.MODES else "off"
    test.index = max(0, min(N - 1, body.index))
    if test.mode != "off":
        tree.touch()
    msg = {"mode": test.mode, "index": test.index}
    await hub.broadcast({"type": "test", **msg}, exclude=body.src)
    return msg


class AdjustUpdate(Src):
    saturation: Optional[float] = None
    brightness: Optional[float] = None


@app.post("/api/adjust")
async def post_adjust(body: AdjustUpdate):
    changes = body.model_dump(exclude_none=True)
    changes.pop("src", None)
    adjust.update(changes)
    await hub.broadcast({"type": "adjust", **adjust.p}, exclude=body.src)
    return adjust.p


class Fill(Src):
    color: str = "#000000"


@app.post("/api/fill")
async def api_fill(body: Fill):
    if not COLOR_RE.match(body.color):
        return {"ok": False}
    tree.fill(hex_rgb(body.color))
    await hub.broadcast({"type": "fill", "color": body.color}, exclude=body.src)
    return {"ok": True}


class Active(Src):
    active: bool


@app.post("/api/active")
async def api_active(body: Active):
    tree.active = body.active
    if body.active:
        tree.last_paint = time.time()
    await hub.broadcast({"type": "active", "value": tree.active}, exclude=body.src)
    return {"active": tree.active}


def _f(m: dict, key: str, lo: float, hi: float) -> float:
    return min(hi, max(lo, float(m[key])))


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    cid = secrets.token_hex(4)
    hub.clients[cid] = sock
    await sock.send_text(json.dumps({"type": "hello", "id": cid}))
    await hub.broadcast({"type": "presence", "count": len(hub.clients)})
    try:
        while True:
            try:
                m = json.loads(await sock.receive_text())
                kind = m.get("type")
                if kind == "stroke":
                    color = m["color"]
                    if not COLOR_RE.match(color):
                        continue
                    out = {
                        "type": "stroke", "color": color, "r": _f(m, "r", 1, 12),
                        "x0": _f(m, "x0", 0, 1), "y0": _f(m, "y0", 0, 1),
                        "x1": _f(m, "x1", 0, 1), "y1": _f(m, "y1", 0, 1),
                    }
                    tree.stroke(out["x0"], out["y0"], out["x1"], out["y1"], out["r"], hex_rgb(color))
                    await hub.broadcast(out, exclude=cid)
                    await _leave_test_mode(cid)
                elif kind == "fill":
                    if not COLOR_RE.match(m["color"]):
                        continue
                    tree.fill(hex_rgb(m["color"]))
                    await hub.broadcast({"type": "fill", "color": m["color"]}, exclude=cid)
                    await _leave_test_mode(cid)
                elif kind == "active":
                    tree.active = bool(m["value"])
                    tree.last_paint = time.time()
                    await hub.broadcast({"type": "active", "value": tree.active}, exclude=cid)
                elif kind == "cursor":
                    color = m["color"] if COLOR_RE.match(m.get("color", "")) else "#ffffff"
                    await hub.broadcast(
                        {"type": "cursor", "id": cid, "x": _f(m, "x", 0, 1), "y": _f(m, "y", 0, 1), "color": color},
                        exclude=cid,
                    )
            except (KeyError, ValueError, TypeError):
                continue  # ignore malformed messages
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.pop(cid, None)
        await hub.broadcast({"type": "leave", "id": cid})
        await hub.broadcast({"type": "presence", "count": len(hub.clients)})


async def _leave_test_mode(cid: str) -> None:
    """Painting ends any running test pattern, for everyone."""
    if test.mode != "off":
        test.mode = "off"
        await hub.broadcast({"type": "test", "mode": "off", "index": test.index}, exclude=cid)
