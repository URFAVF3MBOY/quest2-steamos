#!/usr/bin/python3
"""Set the Quest 2 tracking floor from the bottom of either Touch controller."""
import ctypes as c
from functools import cache
import math
import os
from pathlib import Path
import struct
import time


TRACKER = Path("/run/q2island/tracking.pid")
POSE = Path("/dev/shm/q2pose")
MODELS = Path("/opt/steamvr/resources/rendermodels")
WIDTH, HEIGHT = 1024, 512


@cache
def vertices(hand):
    name = f"oculus_quest2_controller_{hand}"
    with (MODELS / name / f"{name}.obj").open() as model:
        return [tuple(map(float, line.split()[1:4])) for line in model if line.startswith("v ")]


def bottom(y, rotation, points):
    # Y row of the controller's model-to-tracking rotation. A ring resting
    # sideways touches at a different distance from the origin than the grip.
    w, a, b, d = rotation
    row = 2*(a*b + w*d), 1 - 2*(a*a + d*d), 2*(b*d - w*a)
    return y + min(row[0]*x + row[1]*v + row[2]*z for x, v, z in points)


def sample(data, now):
    if len(data) != 512 or data[96:100] != b"META":
        raise ValueError("Waiting for headset tracking")
    hx, head, hz = struct.unpack_from("<3d", data, 72)
    stamp = struct.unpack_from("<d", data, 104)[0]
    if not -0.01 <= now - stamp < 0.1 or not all(map(math.isfinite, (hx, head, hz))):
        raise ValueError("Waiting for fresh tracking")
    hands = {}
    for hand, start in (("left", 256), ("right", 384)):
        if data[start:start+4] != b"MCTL":
            continue
        t, w, x, y, z, px, py, pz = struct.unpack_from("<8d", data, start+8)
        if abs(t-stamp) < .01 and .98 < w*w+x*x+y*y+z*z < 1.02 and math.isfinite(py):
            hands[hand] = py, (w, x, y, z)
    return head, hands, (hx, hz)


def snapshot(path, size):
    with path.open("rb", buffering=0) as stream:
        for _ in range(10):
            data = os.pread(stream.fileno(), size, 0)
            if len(data) == size and not data[0] & 1 and data[:4] == os.pread(stream.fileno(), 4, 0):
                return data
    raise ValueError("Tracking busy - try again")


class Sweep:
    def __init__(self):
        self.low = None
        self.last = {}
        self.armed = set()
        self.counters = {}

    def update(self, head, hands):
        # Require two consecutive samples per hand to reject single-frame dips.
        current = {}
        for hand, pose in hands.items():
            mm = round(1000 * bottom(*pose, vertices(hand)))
            if abs(mm) > 2500 or not .15 < head - mm/1000 < 2.6:
                continue
            current[hand] = mm
            if hand in self.last:
                candidate = max(mm, self.last[hand])
                if self.low is None or candidate < self.low:
                    self.low = candidate
        self.last = current

    def pressed(self, data):
        # q2ctl: two 16-double slots. Ignore the click that opened Measure.
        pressed = False
        for start in (8, 136):
            counter, trigger = struct.unpack_from("<d56xd", data, start)
            if counter <= 0 or self.counters.get(start) == counter:
                continue
            self.counters[start] = counter
            if trigger < .2:
                self.armed.add(start)
            elif trigger > .7 and start in self.armed:
                self.armed.remove(start)
                pressed = True
        return pressed


def grid_pixels():
    # 8 m square, half-metre cells. Transparent between bright blue lines.
    clear = bytes(4)
    blue = bytes((0, 154, 255, 255))
    row = (blue*2 + clear*60 + blue*2)*16
    edge = blue*1024
    return (edge*2 + row*60 + edge*2)*16


def grid_pose(low, saved, x, z):
    # Rotate the overlay -90 degrees about X so its front faces up.
    return (c.c_float*12)(1, 0, 0, x, 0, 0, 1, (low-saved)/1000, 0, -1, 0, z)


def setting():
    pid = int(TRACKER.read_text())
    return Path(os.environ["XDG_RUNTIME_DIR"]) / f"q2-floor-{pid}"


def save(path, mm):
    if abs(mm) > 2500:
        raise ValueError("Out of range - measure again")
    tmp = path.with_suffix(".new")
    tmp.write_bytes(struct.pack("<i", mm))
    tmp.replace(path)
    print(f"Floor: {mm} mm ({path.name})", flush=True)


def render(icon, message="", primary="", height=""):
    import cairo
    size = 256 if icon else WIDTH
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size if icon else HEIGHT)
    ctx = cairo.Context(surface)

    def box(x, y, w, h, color):
        ctx.set_source_rgb(*color)
        ctx.rectangle(x, y, w, h)
        ctx.fill()

    def label(x, y, text, font, color=(1, 1, 1)):
        ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(font)
        ctx.set_source_rgb(*color)
        ctx.move_to(x - ctx.text_extents(text).x_advance / 2, y)
        ctx.show_text(text)

    dark, mint = (.055, .09, .17), (.26, .94, .78)
    box(0, 0, size, surface.get_height(), dark)
    if icon:
        box(27, 195, 202, 19, mint)
        box(117, 37, 22, 112, mint)
        ctx.set_line_width(20)
        ctx.move_to(73, 104)
        ctx.line_to(128, 159)
        ctx.line_to(183, 104)
        ctx.stroke()
    else:
        label(512, 70, "Floor height", 52, mint)
        label(512, 128, message, 35)
        if primary:
            for i, text in enumerate((primary, "Eye −2 cm", "Eye +2 cm", "Reset")):
                box(i*256+8, 185, 240, 142, mint if not i else (.14, .24, .38))
                label(i*256+128, 268, text, 36, dark if not i else (1, 1, 1))
            label(512, 394, "Measure with either controller or both.", 35)
        else:
            label(512, 233, "Touch the floor, then lift your hands.", 40)
            label(512, 305, "Press either trigger to set the floor.", 41, mint)
            label(512, 394, "Leave this tab to cancel.", 32)
        label(512, 462, height, 34, mint)
    # Cairo stores opaque BGRA on arm64; OpenVR expects RGBA.
    pixels = bytearray(surface.get_data())
    pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
    return bytes(pixels), size, surface.get_height()


def dashboard(vr):
    error = c.c_int()
    vr.VR_GetGenericInterface.restype = c.POINTER(c.c_void_p)
    table = vr.VR_GetGenericInterface(b"FnTable:IVROverlay_028", c.byref(error))
    if not table or error.value:
        raise RuntimeError(f"OpenVR overlay interface: {error.value}")

    def fn(i, result, *args):
        return c.CFUNCTYPE(result, *args)(table[i])

    def check(code):
        if code:
            raise RuntimeError(f"OpenVR overlay: {code}")

    handle = c.c_uint64
    panel, icon = handle(), handle()
    create = fn(67, c.c_int, c.c_char_p, c.c_char_p, c.POINTER(handle), c.POINTER(handle))
    image = fn(62, c.c_int, handle, c.c_char_p, c.c_uint, c.c_uint, c.c_uint)
    visible = fn(45, c.c_bool, handle)
    poll = fn(48, c.c_bool, handle, c.c_void_p, c.c_uint)
    check(create(b"q2.floor", b"Floor", c.byref(panel), c.byref(icon)))
    check(image(icon, *render(True), 4))
    grid = handle()
    check(fn(1, c.c_int, c.c_char_p, c.c_char_p, c.POINTER(handle))(
        b"q2.floor.grid", b"Floor grid", c.byref(grid)))
    check(fn(11, c.c_int, handle, c.c_int, c.c_bool)(grid, 32768, True))
    check(fn(22, c.c_int, handle, c.c_float)(grid, 8))
    check(image(grid, grid_pixels(), 1024, 1024, 4))
    transform = fn(33, c.c_int, handle, c.c_int, c.c_void_p)
    show = fn(43, c.c_int, handle)
    hide = fn(44, c.c_int, handle)
    active = fn(69, c.c_bool, handle)
    check(fn(50, c.c_int, handle, c.c_int)(panel, 1))
    check(fn(52, c.c_int, handle, c.c_void_p)(panel, (c.c_float*2)(WIDTH, HEIGHT)))
    path = setting()
    mm = struct.unpack("<i", path.read_bytes())[0] if path.exists() else 0
    message = "Measure, then press either trigger to save"
    sweep = previous = None
    next_panel = ignore_until = 0
    height = ""
    event = c.create_string_buffer(60)
    print("Floor tab ready", flush=True)
    while Path("/tmp/q2vr/pid").exists():
        shown = visible(panel) and active(panel)
        if not shown and sweep:
            check(hide(grid))
            sweep = None
            message = "Measurement cancelled"
        now = time.monotonic()
        try:
            while poll(panel, event, len(event)):
                kind, = struct.unpack_from("<I", event)
                if kind == 700:
                    return
                if kind != 301 or not shown or sweep or now < ignore_until:
                    continue
                x, y, button = struct.unpack_from("<ffI", event, 12)
                if button != 1 or not (0 <= x < WIDTH and 185 <= y <= 327):
                    continue
                index = int(x // 256)
                if setting() != path:
                    return
                if index == 0:
                    sweep = Sweep()
                    center = None
                    level = None
                    print("Floor sweep started", flush=True)
                else:
                    value = (mm, mm + 20, mm - 20, 0)[index]
                    save(path, value)
                    mm = value
                    message = "Floor updated" if index != 3 else "Back to initial height"
                next_panel = 0
            if shown and (sweep or now >= next_panel):
                if setting() != path:
                    return
                data = snapshot(POSE, 512)
                head, hands, position = sample(data, time.monotonic())
                if sweep:
                    sweep.update(head, hands)
                    if center is None:
                        center = position
                    target = mm if sweep.low is None else sweep.low
                    if target != level:
                        check(transform(grid, 1, grid_pose(target, mm, *center)))
                        if level is None:
                            check(show(grid))
                        level = target
                    message = "Blue grid holds the lowest point" if sweep.low is not None else "Lower a tracked controller"
                    if sweep.pressed(snapshot(Path("/dev/shm/q2ctl"), 264)) and sweep.low is not None:
                        save(path, sweep.low)
                        mm = sweep.low
                        check(hide(grid))
                        sweep = None
                        ignore_until = now + .4
                        message = "Floor set"
                        next_panel = 0
                if now >= next_panel:
                    offset = sweep.low if sweep else mm
                    height = "" if offset is None else f'{"Proposed" if sweep else "Current"} eye height: {head-offset/1000:.2f} m'
                    next_panel = now + .5
        except (ValueError, OSError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "Tracking or calibration unavailable"
            height = ""
        primary = "" if sweep else "Measure"
        state = (message, primary, height)
        if (shown or previous is None) and state != previous:
            check(image(panel, *render(False, *state), 4))
            previous = state
        time.sleep(.02 if sweep else .1 if shown else .3)


if __name__ == "__main__":
    api = c.CDLL("/opt/steamvr/bin/linuxarm64/libopenvr_api.so")
    err = c.c_int()
    api.VR_InitInternal2(c.byref(err), 2, None)
    if err.value:
        raise SystemExit(f"SteamVR not ready: {err.value}")
    try:
        dashboard(api)
    finally:
        api.VR_ShutdownInternal()
