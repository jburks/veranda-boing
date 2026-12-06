"""Record boot, launch, 12 seconds of Boing, and exit with the native GIF recorder."""

import asyncio
import json
import os
import subprocess
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from validate import BUILD, PACKAGE, WORKSPACE, prepare

RAW = BUILD / "boing-session-raw.gif"
GIF = BUILD / "boing-session.gif"
APP_FRAMES = 714  # 16.8ms per video frame: 11.9952 seconds.


async def record(session: ClientSession) -> dict:
    catalog = await session.list_tools()
    tools = {tool.name for tool in catalog.tools}

    async def call(name: str, **args):
        if name not in tools:
            raise RuntimeError(f"veranda-mcp does not advertise {name}")
        result = await session.call_tool(name, args)
        if result.isError:
            raise RuntimeError(f"{name} {args}: {result.content}")
        for part in result.content:
            if part.type == "text" and part.text.startswith("{"):
                return json.loads(part.text)
        return None

    async def frames(count: int):
        return await call("run_frames", frames=count, timeout_ms=120000)

    await frames(300)
    state = await call("veranda_get_state")
    if not state["application"]["desktop"]:
        raise AssertionError("Veranda did not boot to the desktop")
    await call(
        "mouse_move",
        dx=45 - state["input"]["x"],
        dy=111 - state["input"]["y"],
    )
    await frames(8)
    await call("mouse_button", button="left", action="down")
    await frames(2)
    await call("mouse_button", button="left", action="up")
    await frames(60)
    state = await call("veranda_get_state")
    if state["directory"]["text"] != "/VERANDA/APPS":
        raise AssertionError("The Apps folder did not open")

    # Launch the CVT through GetFile at the next normal shell callback.
    original = await call("read_memory", address=0x0523, count=2)
    callback = bytes.fromhex(original["hex"])
    restore = bytes((
        0xA9, callback[0], 0x8D, 0x23, 0x05,
        0xA9, callback[1], 0x8D, 0x24, 0x05,
    ))
    launch = bytes.fromhex(
        "a900850e a985850f a9008502 8503 8506 8507 8508 8509 200889 60"
    )
    await call("write_memory", address=0x8500, hex=b"Veranda Boing\0".hex())
    await call("write_memory", address=0x8400, hex=(restore + launch).hex())
    await call("write_memory", address=0x0523, hex="0084")
    await call("veranda_wait_for_log", message="BOING RUNNING", max_frames=600)
    await frames(4)
    running = await call("veranda_get_state")
    if running["application"]["name"] != "Veranda Boing":
        raise AssertionError("Boing did not start")
    print("Recording 12 seconds of Boing animation", flush=True)
    await frames(APP_FRAMES)
    animated = await call("veranda_get_state")
    elapsed = animated["observation"]["frames"] - running["observation"]["frames"]
    if elapsed != APP_FRAMES:
        raise AssertionError(f"Expected {APP_FRAMES} app frames, recorded {elapsed}")
    await call("send_key", key="Q")
    await call("veranda_wait_for_log", message="BOING EXIT", max_frames=120)
    await frames(360)
    exited = await call("veranda_get_state")
    if not exited["application"]["desktop"] or exited["crash"]["new_crash_observed"]:
        raise AssertionError("Boing did not exit cleanly to the desktop")
    await call("write_memory", address=0x9FB5, hex="00")
    return {
        "recorder": "X16 emulator -gif, active from emulator startup",
        "hostfs_root": str(PACKAGE),
        "app_start_frame": running["observation"]["frames"],
        "app_end_frame": animated["observation"]["frames"],
        "app_frames": elapsed,
        "app_seconds": elapsed * 0.0168,
        "exit_frame": exited["observation"]["frames"],
        "exited_to_desktop": True,
    }


async def main() -> None:
    path = prepare()
    config = json.loads(path.read_text())
    config["emulator_args"].remove("-warp")
    config["emulator_args"].extend(("-gif", str(RAW)))
    recording_config = BUILD / "mcp-record.json"
    recording_config.write_text(json.dumps(config, indent=2) + "\n")
    params = StdioServerParameters(
        command=str(WORKSPACE / "veranda-mcp/.venv/bin/veranda-mcp"),
        args=["--config", str(recording_config)],
        env={**os.environ, "SDL_VIDEODRIVER": "dummy"},
    )
    with (BUILD / "record-stderr.log").open("w") as errors:
        async with stdio_client(params, errlog=errors) as (reader, writer):
            async with ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=180)
            ) as session:
                await session.initialize()
                report = await record(session)
    if not RAW.is_file() or RAW.read_bytes()[-1:] != b"\x3b":
        raise AssertionError("The emulator did not finalize its native GIF")
    # The native recorder writes 20ms delays for 16.8ms video frames.
    subprocess.run(
        [
            "python3", str(WORKSPACE.parent / "OtterVeX/tools/retime_gif.py"),
            str(RAW), str(GIF),
        ],
        check=True,
    )
    (BUILD / "recording.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Recorded {GIF} (app animation: {report['app_seconds']:.3f}s)", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
