"""Build-validated emulator integration checks, using an isolated veranda-mcp."""

import asyncio
import ast
import base64
import json
import math
import os
import shutil
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

APP = Path(__file__).resolve().parents[1]
WORKSPACE = APP.parent
BUILD = APP / "build"
PACKAGE = BUILD / "test-package"
REPORT: list[dict] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print("PASS:", message, flush=True)
    REPORT.append({"check": message, "passed": True})


def prepare() -> Path:
    shutil.copytree(
        WORKSPACE / "veranda/build/latest-package", PACKAGE, dirs_exist_ok=True
    )
    shutil.copy2(BUILD / "Veranda Boing.cvt", PACKAGE / "VERANDA/APPS")
    previous = PACKAGE / "DOCUMENTS/Veranda Boing.cvt"
    if previous.exists():
        previous.unlink()
    shutil.copy2(BUILD / "boing.sym", PACKAGE)
    config = {
        "emulator": str(WORKSPACE / "x16-emu/build/x16emu"),
        "emulator_args": [
            "-rom", str(WORKSPACE / "x16-rom/build/x16/rom.bin"),
            "-startin", str(PACKAGE / "VERANDA"),
            "-prg", "VERANDA/VERANDA.PRG", "-run", "-zeroram",
            "-nowindow", "-sound", "none", "-warp",
        ],
        "veranda_source": str(WORKSPACE / "veranda"),
        "build_dir": str(WORKSPACE / "veranda/build"),
        "hostfs_root": str(PACKAGE),
        "timeout_seconds": 60,
    }
    path = BUILD / "mcp-test.json"
    path.write_text(json.dumps(config, indent=2) + "\n")
    return path


async def validate(session: ClientSession) -> None:
    catalog = await session.list_tools()
    tools = {tool.name: tool.inputSchema for tool in catalog.tools}
    (BUILD / "mcp-tools.json").write_text(json.dumps(tools, indent=2) + "\n")

    async def call(name: str, **args):
        if name not in tools:
            raise RuntimeError(f"veranda-mcp does not advertise {name}")
        result = await session.call_tool(name, args)
        if result.isError:
            raise RuntimeError(f"{name} {args}: {result.content}")
        texts = [part.text for part in result.content if part.type == "text"]
        for text in texts:
            if text.startswith("{"):
                return json.loads(text)
        return texts

    async def frames(count: int):
        return await call("run_frames", frames=count, timeout_ms=120000)

    async def memory(address, count: int, space: str = "cpu") -> bytes:
        result = await call("read_memory", address=address, count=count, space=space)
        return bytes.fromhex(result["hex"])

    async def screenshot(name: str) -> None:
        # Warp can skip framebuffer refreshes; allow actual video presentation.
        await call("set_warp", enabled=False)
        await frames(4)
        result = await session.call_tool("get_screen", {})
        if result.isError:
            raise RuntimeError(str(result.content))
        for part in result.content:
            if part.type == "image":
                (BUILD / name).write_bytes(base64.b64decode(part.data))
                await call("set_warp", enabled=True)
                return
        raise RuntimeError("get_screen returned no image")

    async def stable() -> None:
        point = await call("set_breakpoint", address="Frame")
        stop = await frames(4)
        await call("clear_breakpoint", id=point["id"])
        check(stop["stopped"] == "breakpoint", "Veranda executes appMain")

    async def motion() -> bytes:
        return (
            await memory("ball_x", 3)
            + await memory("phase_hi", 2)
            + await memory("rendered", 2)
        )

    async def launch_callback(code: bytes) -> None:
        # Restore the shell's callback before invoking the loader/switcher.
        original = await memory(0x0523, 2)
        prefix = bytes((
            0xA9, original[0], 0x8D, 0x23, 0x05,
            0xA9, original[1], 0x8D, 0x24, 0x05,
        ))
        await call("write_memory", address=0x8400, hex=(prefix + code).hex())
        await call("write_memory", address=0x0523, hex="0084")

    await frames(300)
    initial = await call("veranda_get_state")
    check(initial["application"]["desktop"], "isolated Veranda desktop booted")
    check(initial["observation"]["host_root"] == str(PACKAGE), "HostFS stays inside app folder")
    await call(
        "mouse_move",
        dx=45 - initial["input"]["x"],
        dy=111 - initial["input"]["y"],
    )
    await frames(8)
    await call("mouse_button", button="left", action="down")
    await frames(2)
    await call("mouse_button", button="left", action="up")
    await frames(60)
    state = await call("veranda_get_state")
    check(state["directory"]["text"] == "/VERANDA/APPS", "app installed in Apps, not Documents")
    await call("send_key", key="End")
    await frames(10)
    await screenshot("before-launch.png")
    state = await call("veranda_get_state")
    await call(
        "mouse_move", dx=132 - state["input"]["x"], dy=7 - state["input"]["y"]
    )
    await frames(20)
    await call("mouse_button", button="left", action="down")
    await frames(10)
    await call("mouse_button", button="left", action="up")
    await frames(10)
    await call("veranda_activate", label="By icon")
    await frames(30)
    state = await call("veranda_get_state")
    await call(
        "mouse_move", dx=300 - state["input"]["x"], dy=250 - state["input"]["y"]
    )
    await frames(4)
    for _ in range(30):
        await call("mouse_wheel", notches=-3)
        await frames(6)
    await screenshot("boing-icon.png")
    await call("load_symbols", path="boing.sym")
    await call("write_memory", address=0x8500, hex=b"Veranda Boing\0".hex())
    # r6 = name, r0 options = 0, r2/r3 = 0; GetFile starts the actual CVT.
    await launch_callback(bytes.fromhex(
        "a900850e a985850f a9008502 8503 8506 8507 8508 8509 200889 60"
    ))
    point = await call("set_breakpoint", address="Start")
    stop = await frames(30)
    await call("clear_breakpoint", id=point["id"])
    check(stop["stopped"] == "breakpoint", "UI palette captured after loader, before app entry")
    ui_palette = await memory(0x1FA00, 64, "vram")
    log = await call("veranda_wait_for_log", message="BOING RUNNING", max_frames=600)
    REPORT.append({"ready_log": log})
    await frames(4)
    state = await call("veranda_get_state")
    (BUILD / "running-state.json").write_text(json.dumps(state, indent=2) + "\n")
    check(state["application"]["name"] == "Veranda Boing", "CVT loader identifies Veranda Boing")
    check(state["display"]["width"] == 320 and state["display"]["height"] == 240, "320x240 video mode")
    await stable()
    await screenshot("boing.png")
    display = await call("veranda_inspect_display")
    REPORT.append({"display": display})
    palette = await memory(0x1FA40, 32, "vram")
    check(palette[18:20] == bytes.fromhex("330f"), "red sphere palette")
    check(palette[26:32] == bytes.fromhex("ff0fcc0c1a0b"), "white, grey and magenta palette")
    images = await memory(0x17400, 4096, "vram")
    colors = [n for byte in images for n in (byte >> 4, byte & 15)]
    check(colors.count(9) > 300 and colors.count(13) > 300, "sphere raster contains red and white checker faces")
    attributes = await memory(0x1FC08, 8, "vram")
    image_address = (attributes[0] | (attributes[1] & 15) << 8) << 5
    check(image_address in (0x17400, 0x17C00), "sphere images leave the mouse sprite buffer untouched")
    mouse_image = await memory(0x16C00, 2048, "vram")
    shadow_image = await memory(0x18400, 2048, "vram")
    expected_shadow = bytes(
        sum(
            (1 if (x + y) & 1 and (2*x-63)**2 + (2*y-63)**2 < 3137 else 0)
            << (4 if k == 0 else 0)
            for k, x in enumerate((pair * 2, pair * 2 + 1))
        )
        for y in range(64) for pair in range(32)
    )
    check(shadow_image == expected_shadow, "static radius-28 dithered shadow uses black entry 33")
    check(palette[2:4] == b"\0\0", "shadow palette entry is black")

    async def shadow_position() -> None:
        attrs = await memory(0x1FC08, 16, "vram")
        pos = lambda offset: int.from_bytes(attrs[offset:offset+2], "little") & 1023
        check(pos(10) == (pos(2) + 6) & 1023
              and pos(12) == (pos(4) - 4) & 1023,
              "shadow follows sphere at (+6,-4)")
        address = (attrs[8] | (attrs[9] & 15) << 8) << 5
        check(address == 0x18400 and attrs[14:16] == bytes((12, 0xF2)),
              "sprite 2 is behind sphere in app palette row 2")

    await shadow_position()
    before = await motion()
    await frames(90)
    await stable()
    check(await motion() != before, "sphere moves and rotates")
    await shadow_position()
    await screenshot("boing-moving.png")

    await call("send_key", key="Space")
    await call("veranda_wait_for_log", message="BOING PAUSED", max_frames=120)
    await frames(4)
    await stable()
    check(await memory("paused", 1) == b"\x01", "Space pauses")
    stopped = await motion()
    await frames(90)
    await stable()
    check(await motion() == stopped, "pause freezes position, rotation and rendering")
    await call("send_key", key="Space")
    await call("veranda_wait_for_log", message="BOING RESUMED", max_frames=120)
    await frames(12)
    await stable()
    check(await motion() != stopped, "Space resumes")
    positions = []
    for _ in range(24):
        await frames(15)
        await stable()
        position = await memory("ball_x", 3)
        x = int.from_bytes(position[:2], "little")
        y = position[2]
        check(28 <= x <= 291 and 47 <= y <= 179, "sphere stays within walls and bounce heights")
        positions.append((x, y, (await memory("moving_left", 1))[0]))
        await shadow_position()
    check({p[2] for p in positions} == {0, 1}, "sphere reflects from both walls")
    REPORT.append({"trajectory": positions})

    await call("send_key", key="Space")
    await call("veranda_wait_for_log", message="BOING PAUSED", max_frames=120)
    await frames(3)
    await call("send_key", key="R")
    await call("veranda_wait_for_log", message="BOING RESET", max_frames=120)
    await frames(4)
    await stable()
    check(await memory("ball_x", 3) == bytes((160, 0, 47)), "R resets to the original apex and centre")
    check(await memory("phase_hi", 2) == bytes((24, 40)), "R resets both rotation phases")

    grid = await memory(0x1AC00, 30 * 256, "vram")
    await call("veranda_activate", label="boing")
    await frames(6)
    state = await call("veranda_get_state")
    check(state["ui"]["menu_level"] > 0, "boing menu opens")
    attributes = await memory(0x1FC08, 8, "vram")
    check(attributes[6] == 0, "sphere does not cover an open menu")
    check((await memory(0x1FC10, 8, "vram"))[6] == 0, "shadow does not cover an open menu")
    await call("veranda_activate", label="reset")
    await frames(6)
    await stable()
    check(await memory(0x1AC00, 30 * 256, "vram") == grid, "closing menu restores the grid")
    check((await memory(0x1FC08, 8, "vram"))[6] == 12, "sphere returns after menu closes")
    await shadow_position()

    # Reuse the upstream sample angles, including the sphere's extreme reach.
    upstream = WORKSPACE.parent / "OtterVeX"
    reference = ast.parse((upstream / "tests/test_sprite_demos.py").read_text())
    samples = next(
        ast.literal_eval(node.value) for node in reference.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "SAMPLES"
                for target in node.targets)
    )
    source = (upstream / "demos/asm/sphere.s").read_text()
    axes = [
        [int(value) for value in next(
            line.split(tag, 1)[1] for line in source.splitlines()
            if line.startswith(f".define {tag}")
        ).split(",")]
        for tag in ("VX_LIST", "VY_LIST", "VZ_LIST")
    ]
    vertices = list(zip(*axes))
    check(len(vertices) == 62, "latest sphere has all 62 vertices")
    sizes = await memory("face_sizes", 70)
    indices = await memory("face_strips", 260)
    face_colors = await memory("face_colors", 70)
    check(sizes.count(3) == 20 and sizes.count(4) == 50 and sum(sizes) == 260,
          "20 polar triangles and 50 middle quads use 260 indices")
    check(await memory("half_faces", 2) == bytes((30, 40)),
          "upstream north/south split retained")
    triangles = []
    offset = 0
    for size, color in zip(sizes, face_colors):
        for i in range(size - 2):
            order = (i+1, i, i+2) if i & 1 else (i, i+1, i+2)
            triangles.append((tuple(indices[offset+j] for j in order), color & 15))
        offset += size
    bss_start = int(next(line.split()[1] for line in (BUILD / "boing.sym").read_text().splitlines()
                         if line.split()[-1] == ".__BSS_RUN__"), 16)
    bss_size = int(next(line.split()[1] for line in (BUILD / "boing.sym").read_text().splitlines()
                        if line.split()[-1] == ".__BSS_SIZE__"), 16)
    check(bss_start + bss_size < 0x8400, "linked app fits below test launcher and $8800 limit")
    REPORT.append({"ram_end_exclusive": hex(bss_start + bss_size)})

    async def reach(label: str) -> int:
        point = await call("set_breakpoint", address=label)
        stop = await frames(30)
        await call("clear_breakpoint", id=point["id"])
        if stop["stopped"] != "breakpoint":
            raise AssertionError(f"Did not reach {label}: {stop}")
        return (await call("get_registers"))["cycles"]

    worst_error = 0.0
    timings = []
    guard_before = await memory(0x17400 - 32, 32, "vram")
    guard_after = await memory(0x18C00, 32, "vram")
    for yaw, pitch in samples:
        point = await call("set_breakpoint", address="Render")
        await call("send_key", key="R")
        stop = await frames(30)
        await call("clear_breakpoint", id=point["id"])
        if stop["stopped"] != "breakpoint":
            raise AssertionError("Reset did not enter Render")
        await call("write_memory", address="phase_hi", hex=bytes((yaw, pitch)).hex())
        buffer = (await memory("sprite_buffer", 1))[0]
        begin = (await call("get_registers"))["cycles"]
        clear_start = await reach("ClearStart")
        clear_end = await reach("ClearDone")
        transform_start = await reach("TransformStart")
        transform_end = await reach("VerticesReady")
        arrays = [await memory(name, 62) for name in
                  ("vex_vsxl", "vex_vsxh", "vex_vsy", "vex_vsyh")]
        points = []
        for i, (x, y, z) in enumerate(vertices):
            a, b = 2 * math.pi * yaw / 256, 2 * math.pi * pitch / 256
            x1, z1 = x * math.cos(a) + z * math.sin(a), z * math.cos(a) - x * math.sin(a)
            y2, z2 = y * math.cos(b) - z1 * math.sin(b), y * math.sin(b) + z1 * math.cos(b)
            want = (32 + x1 * 200 / (z2 + 200), 32 + y2 * 200 / (z2 + 200))
            got = tuple(int.from_bytes(bytes((arrays[j][i], arrays[j+1][i])),
                                       "little", signed=True) for j in (0, 2))
            error = max(abs(got[j] - want[j]) for j in (0, 1))
            worst_error = max(worst_error, error)
            if error > 2:
                raise AssertionError(f"{yaw,pitch} vertex {i}: {got} vs {want}")
            points.append(got)
        check(await memory("vex_vfront", 62) == bytes([128]) * 62
              and await memory("vex_von", 62) == bytes([1]) * 62,
              f"all vertices project onto sprite at {yaw,pitch}")
        face_cycles = []
        for _ in range(70):
            start = await reach("FaceStart")
            end = await reach("FaceDone")
            face_cycles.append(end - start)
        end = await reach("RenderDone")
        image = await memory(0x17400 + buffer * 2048, 2048, "vram")
        lit = [(2*(i % 32)+k, i//32) for i, value in enumerate(image)
               for k, nibble in enumerate((value >> 4, value & 15)) if nibble]
        check(bool(lit) and all(
            min(p[0] for p in points) <= x <= max(p[0] for p in points)
            and min(p[1] for p in points) <= y <= max(p[1] for p in points)
            for x, y in lit), f"raster stays inside projected outline at {yaw,pitch}")
        check({n for value in image for n in (value >> 4, value & 15)} == {0, 9, 13},
              f"only transparent/red/white sphere pixels at {yaw,pitch}")
        # Stay one pixel away from edges to allow FX slope quantization.
        interior = 0
        for slots, color in triangles:
            p = [points[i] for i in slots]
            area = (p[1][0]-p[0][0])*(p[2][1]-p[0][1]) - (p[2][0]-p[0][0])*(p[1][1]-p[0][1])
            if area >= 0:
                continue
            edges = [(p[i], p[(i+1) % 3]) for i in range(3)]
            for y in range(max(0, min(v[1] for v in p)), min(64, max(v[1] for v in p)+1)):
                for x in range(max(0, min(v[0] for v in p)), min(64, max(v[0] for v in p)+1)):
                    if all((q[0]-v[0])*(y+0.5-v[1]) - (q[1]-v[1])*(x+0.5-v[0])
                           < -math.hypot(q[0]-v[0], q[1]-v[1]) for v, q in edges):
                        value = image[y*32 + x//2]
                        got = (value >> 4) if x % 2 == 0 else (value & 15)
                        if got != color:
                            raise AssertionError(f"{yaw,pitch}: front face {slots} pixel {x,y} color {got}, want {color}")
                        interior += 1
        check(interior > 300, f"front-facing checker interiors have correct coverage/colors at {yaw,pitch}")
        longest = max(clear_end-clear_start, transform_end-transform_start, *face_cycles)
        check(0 < longest < 133333, f"IRQ-disabled stages below one VSYNC at {yaw,pitch}: {longest} cycles")
        timings.append({"yaw": yaw, "pitch": pitch, "render_cycles": end-begin,
                        "clear_cycles": clear_end-clear_start,
                        "transform_cycles": transform_end-transform_start,
                        "max_face_cycles": max(face_cycles), "max_masked_cycles": longest})
        await frames(4)
    REPORT.append({"projection_worst_error_px": worst_error, "timings": timings})
    check(await memory(0x17400 - 32, 32, "vram") == guard_before
          and await memory(0x18C00, 32, "vram") == guard_after
          and await memory(0x18400, 2048, "vram") == shadow_image,
          "rendering leaves image guards and static shadow intact")
    check(await memory(0x1FA00, 64, "vram") == ui_palette, "UI palette remains untouched")
    check(await memory(0x16C00, 2048, "vram") == mouse_image, "mouse image remains untouched")
    symbols = {line.split()[-1].lstrip("."): int(line.split()[1], 16)
               for line in (BUILD / "boing.sym").read_text().splitlines()}
    buffer = (await memory("sprite_buffer", 1))[0]
    image_address = 0x17400 + buffer * 2048
    await call("write_memory", address="vex_spr_addr",
               hex=image_address.to_bytes(3, "little").hex())
    for name, values in (("vex_tx", (244, 20, 70)), ("vex_txh", (255, 0, 0)),
                         ("vex_ty", (10, 70, 246)), ("vex_tyh", (0, 0, 255))):
        await call("write_memory", address=name, hex=bytes(values).hex())
    await call("write_memory", address="vex_tcolor", hex="99")
    code = bytearray((0x08, 0x78))  # PHP / SEI: synthetic clipped-triangle probe.
    for name in ("vex_target_sprite", "vex_clear_target", "vex_draw_triangle", "FxOff"):
        code.extend(b"\x20" + symbols[name].to_bytes(2, "little"))
    code.extend((0x28, 0x60))
    await launch_callback(bytes(code))
    await frames(4)
    await stable()
    clipped = await memory(image_address, 2048, "vram")
    pixels = [n for value in clipped for n in (value >> 4, value & 15)]
    check(set(pixels) == {0, 9} and pixels.count(9) > 300,
          "off-target triangle clips and fills through linked tri_clip/clip_edge")
    check(any(clipped[y*32] & 0xF0 for y in range(64)),
          "clipped triangle reaches left target boundary")
    check(await memory(0x17400 - 32, 32, "vram") == guard_before
          and await memory(0x18C00, 32, "vram") == guard_after
          and await memory(0x18400, 2048, "vram") == shadow_image,
          "clipped drawing leaves guards and shadow intact")
    await call("send_key", key="R")
    await frames(4)

    await call("send_key", key="Space")
    await call("veranda_wait_for_log", message="BOING RESUMED", max_frames=120)
    await stable()
    start_frame = (await call("get_status"))["frames"]
    start_clock = (await memory("clock", 1))[0]
    start_pending = (start_clock - (await memory("last_clock", 1))[0]) & 255
    start_rendered = int.from_bytes(await memory("rendered", 2), "little")
    start_bounce = (await memory("bounce_phase", 1))[0]
    await frames(120)
    await stable()
    end_frame = (await call("get_status"))["frames"]
    ticks = ((await memory("clock", 1))[0] - start_clock) & 255
    drawn = (int.from_bytes(await memory("rendered", 2), "little") - start_rendered) & 65535
    elapsed_frames = end_frame - start_frame
    check(abs(ticks - elapsed_frames) <= 1, "interruptible rendering preserves every VSYNC tick")
    # Frame starts before consuming pending ticks, so compare motion to last_clock.
    last_clock = (await memory("last_clock", 1))[0]
    pending = ((await memory("clock", 1))[0] - last_clock) & 255
    check((await memory("bounce_phase", 1))[0] == (start_bounce + start_pending + ticks - pending) % 114,
          "bounce advances by video ticks, not rendered frames")
    rate = drawn / (elapsed_frames * 0.0168)
    check(drawn > 0, "animation keeps completing buffers")
    REPORT.append({"animation_frames": elapsed_frames, "completed_renders": drawn,
                   "renders_per_second": rate, "vsync_ticks": ticks})
    await call("send_key", key="Space")
    await call("veranda_wait_for_log", message="BOING PAUSED", max_frames=120)
    await stable()

    saved = await motion()
    await call("send_key", key="Left Alt", action="down")
    await call("send_key", key="Tab")
    await call("send_key", key="Left Alt", action="up")
    await frames(300)
    state = await call("veranda_get_state")
    check(state["application"]["desktop"], "Alt+Tab puts the app aside")
    # The fresh isolated kernel allocates its first task from slot 7 downward.
    await launch_callback(bytes.fromhex("a9008502 8503 a901a20720d88a60"))
    await frames(300)
    state = await call("veranda_get_state")
    (BUILD / "resume-state.json").write_text(json.dumps(state, indent=2) + "\n")
    check(state["application"]["name"] == "Veranda Boing", "TaskCtl resumes the app")
    await stable()
    await frames(4)
    await stable()
    check(await motion() == saved, "task resume retains the paused sphere")
    check(await memory(0x1FA40, 32, "vram") == palette, "task resume restores app palette")
    await shadow_position()
    await screenshot("boing-resumed.png")
    await call("send_key", key="Q")
    await call("veranda_wait_for_log", message="BOING EXIT", max_frames=120)
    await frames(300)
    state = await call("veranda_get_state")
    check(state["application"]["desktop"], "Q returns to the desktop")
    check(not state["crash"]["new_crash_observed"], "no Veranda panic recovery")
    check((await memory(0x1FC08, 16, "vram"))[6] == 0
          and (await memory(0x1FC10, 8, "vram"))[6] == 0, "quit disables both sprites")
    await screenshot("boing-exit.png")


async def main() -> None:
    config = prepare()
    params = StdioServerParameters(
        command=str(WORKSPACE / "veranda-mcp/.venv/bin/veranda-mcp"),
        args=["--config", str(config)],
        env={**os.environ, "SDL_VIDEODRIVER": "dummy"},
    )
    try:
        with (BUILD / "mcp-stderr.log").open("w") as errors:
            async with stdio_client(params, errlog=errors) as (reader, writer):
                async with ClientSession(
                    reader, writer, read_timeout_seconds=timedelta(seconds=180)
                ) as session:
                    await session.initialize()
                    await validate(session)
    finally:
        (BUILD / "validation.json").write_text(json.dumps(REPORT, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
