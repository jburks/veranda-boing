# Veranda Boing

The OtterVeX sphere demo adapted to a native Veranda application: a rotating
red-and-white checker sphere with a dithered drop shadow bouncing against a
magenta perspective grid.

## Build

Requires cc65, Python 3 and a built Veranda SDK. OtterVex is pinned as a
Git submodule in `OtterVex/`; lookup tables are generated automatically
under `build/ottervex-tables/`, without modifying the submodule.
All application and OtterVex modules are assembled in W65C02 mode.

```sh
git submodule update --init --recursive
make
# Override checkout paths if necessary:
make SDK=../veranda/build/sdk OTTERVEX=/path/to/OtterVex
```

For a new checkout, use
`git clone --recurse-submodules https://github.com/jburks/veranda-boing.git`.
Emulator validation and GIF recording use the pinned submodule.

Output: `build/Boing.cvt`. Copy that file to `/VERANDA/APPS` on the SD card
and open it from the desktop. Space pauses/resumes, R resets the motion,
and Q or Escape quits. The **boing** menu offers the same actions.
The app carries a 32x32 red-and-white checker sphere colour icon for the
desktop's large-icon view. The asset generator creates it in Veranda's
native icon palette; the list view's small class icons are supplied by the shell.

## Port details

The updated mesh has 6 latitude rings of 10 vertices: 62 vertices, 70 checker
faces (20 cap triangles and 50 middle quads), and 120 geometric triangles.
Radius 28, the 64x64 4-bpp image, camera distance 200, perspective projection,
yaw/pitch rotation, 8.8 horizontal motion, reflected wall overshoot, spin
reversal and the 114-VSYNC parabolic bounce are retained.
The asset generator imports the sphere routines and synchronized geometry
constants from `OtterVex/demos/asm/sphere.s`, adapting the palette selections
and indexed drawing boundary. The 260 indices retain upstream's north/south
split (30/40 faces, 110/150 indices); each half is drawn one checker face at
a time. Its grid is regenerated as deduplicated 8x8 tiles
for Veranda's supported `COLOR_TILES` mode; a bitmap conversion is unnecessary.

The app uses `appMain`, `keyVector`, `intTopVector` and the SDK's `vr_pic`
helpers rather than installing an IRQ or taking over video. Sprite 0 remains
the mouse (its image at `$16C00` is untouched); sprite 1 alternates between
images at `$17400` and `$17C00`. Sprite 2 uses a static 2 KB dithered black
disc at `$18400`, following the sphere at (+6,-4). Both have depth 3; sprite 1
wins at overlapping pixels because its index is lower.
Palette row 2 holds the app's colours, including black at entry 33 (`$1FA42`)
for shadow pixel index 1, leaving Veranda's UI palette alone.
The FX scratch is at `$1F000`, outside the tiles, screens, sprites and map.
Veranda does not preserve FX cache/multiplier state. Rendering therefore masks
interrupts separately for clear/target setup, transform/project, each checker
face, and the completed-buffer sprite swap. Every stage finishes its FX work
and disables FX before restoring interrupts. Each face starts a new indexed
call, and triangle facing reinitializes the multiplier; no live FX result
crosses a boundary. Projected vertex slots and the target remain in CPU RAM.
Menus, keys and task switching run from the main loop after rendering returns,
so they cannot interrupt a partially completed frame. Only completed images
are displayed. Both sprites hide for menus and quit. Alt+Tab is supported;
the SDK reports resume so the app can restore its palette.

Actual isolated-CVT measurements (8 MHz, 16 upstream yaw/pitch samples):

| Measurement | Result |
| --- | --- |
| Whole render, including intervening IRQ work | 234,648-273,361 cycles (29.33-34.17 ms) |
| Clear/target stage | 5,828 cycles (0.73 ms) |
| Transform/project; longest masked render stage | 41,168 cycles (5.15 ms) |
| Longest single face | 7,747 cycles (0.97 ms) |
| Animation throughput | 60 completed renders / 121 video frames, about 29.5 renders/s |
| Maximum projected-vertex error against exact rotation/perspective | 1.544 pixels (2-pixel tolerance) |
| CPU allocation end, exclusive | `$6F39`, below `$8400` test scratch and `$8800` app limit |

The denser mesh does **not** render at 60 fps. Motion still consumes every
VSYNC tick rather than advancing once per render; validation observed 121
ticks across 121 video frames with matching bounce advancement. Input remains
responsive between completed renders.

OtterVeX's modules are assembled into `build/` locally; no source or generated
files in either dependency checkout are modified.

## Emulator validation

```sh
make test
```

Requires this workspace's `veranda-mcp` virtual environment, X16 emulator,
R49 ROM and built `veranda/build/latest-package`. The test creates its own
HostFS package under `build/test-package`, starts an isolated **veranda-mcp**
adapter, installs the app in that package's `/VERANDA/APPS`, launches the real
CVT through Veranda's `GetFile`, and checks all 62 vertices across 16 rotations,
front-face checker coverage/colors, clipping, image guards, per-stage timing,
VSYNC-driven motion, both sprites, palette/mouse integrity, pause/resume,
reset, menu recovery, Alt+Tab and clean exit. Screenshots and
the validation report are saved under `build/`. The existing MCP emulator and
package are not modified. Screenshots include `build/before-launch.png`,
`build/boing.png`, `build/boing-moving.png`, and `build/boing-resumed.png`.

### Full-session GIF

`make gif` uses the emulator's native `-gif` facility from startup, records
the desktop and launch from Apps, runs Boing for 714 video frames (12 seconds),
then records the return to the desktop. The recording is
`build/boing-session.gif`; `build/boing-session-raw.gif` is the untouched native
capture. OtterVeX's `tools/retime_gif.py` corrects the recorder's fixed 20ms
delays to the X16's 16.8ms frame timing (requires system Python with Pillow).
