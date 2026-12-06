# Handoff: update Veranda Boing to the latest OtterVeX sphere

Prepared 2026-12-05. This is an implementation plan, not an implemented upgrade.

## Objective and scope

Update the native Veranda app to the denser checker-sphere mesh and drop shadow
from the pinned `OtterVex/` submodule. Preserve native controls, menus, task switching,
the sphere icon, and installation under **Apps**, not Documents.

**Ask before modifying anything outside `veranda-boing/`.** In particular, do not
edit OtterVeX, Veranda, the emulator, workspace `.mcp.json`, or an existing external
HostFS package. Compile dependency source into this app's `build/` and use its
isolated test package. Preserve unrelated worktree changes; at handoff time the
whole app directory is untracked.

The user requested a review, then this handoff. No upgrade code or new runtime
benchmark has been produced. Execute this plan when assigned the upgrade; do not
treat the old passing results as evidence for the new mesh.

## Verified baseline and upstream changes

Workspace: `/home/joe/dev/veranda-x16`.
Upstream: `OtterVex/` (https://github.com/jburks/OtterVex.git),
HEAD `0a2e3e4` when reviewed.
Latest commit touching the sphere: `c1d7db8`; old port baseline: `ea07297`.
Recheck the local source if HEAD has moved.

| Property | Current generated port | Reviewed upstream |
| --- | ---: | ---: |
| Latitude rings | 3 | 6 |
| Vertices per ring | 8 | 10 |
| Total vertices | 26 | 62 |
| Checker faces | 32 | 70 |
| Total geometric triangles | 48 | 120 |
| Strip indices | 112 | 260 |
| Radius | 28 | 28 |
| Sprite image dimensions | 64x64 | 64x64 |

Triangles here count quads as two triangles, before visibility/back-face culling.
Despite the user's impression of increased size, the reviewed source still has
`BALL_RADIUS = 28`, `SPRITE_SIZE = 64`, and camera distance 200. Do not silently
increase the radius. A genuinely larger sphere would be a separate change to
projection, image capacity, collision bounds and shadow sizing.

The new sphere has 20 cap triangles and 50 middle quads. Its `draw_faces` splits
drawing into 30 north faces / 110 indices and 40 south faces / 150 indices because
the strip interface supports at most 256 indices per call.

Upstream adds a static dithered black shadow sprite whose position follows the
ball. The grid can remain Veranda's native 4-bpp tiles; no bitmap conversion is
required. Keep 4-bpp sphere rendering; unrelated new shading/8-bpp features are
not needed.

## Files to work in

- [main.s](main.s): geometry constants, frame scheduling, FX critical sections,
  palette setup, sprite lifecycle, controls and task resume.
- [tools/assets.py](tools/assets.py): upstream extraction, grid and icon assets.
- [Makefile](Makefile): local renderer module list and generated dependencies.
- [tools/validate.py](tools/validate.py): real-CVT MCP lifecycle/raster tests.
- [README.md](README.md): replace obsolete geometry and rendering descriptions.
- [app.cfg](app.cfg): verify memory fit; change only if actually necessary.
- [tools/record.py](tools/record.py): existing native GIF workflow; reuse rather
  than inventing another recorder.

Read upstream `demos/asm/sphere.s`, `lib/src/triangle.inc`,
`lib/src/tri_clip.inc`, `lib/src/clip_edge.inc`, `lib/src/strip.inc`, and current
interfaces/globals before integration. API documentation is
[Veranda API](../veranda/docs/API.md). The renderer's generated lookup tables
already reside in the upstream `build/`.

## Implementation sequence

### 1. Preserve evidence and repair import/build compatibility

Preserve useful old binary, screenshots and `build/validation.json` in a named
baseline location inside the app before rebuilding, if comparison is needed.
A plain rebuild currently regenerates incompatible assets against newer source.

- Replace hard-coded `VERTEX_COUNT = 26` and `FACE_COUNT = 32` with synchronized
  values for the new data. Prefer generating count definitions with the mesh
  rather than maintaining a second independent geometry description.
- Adapt extraction deliberately. It currently begins at `sprite_address`, which
  excludes new `init_shadow`, `shadow_pixel` and palette-address initialization
  routines, but imports shadow placement in `show_sprite`. New ring and shadow
  constants/state must also be included or supplied consistently.
- Preserve upstream's two-half draw calls and matching index/color tables.
  Do not concatenate all 260 indices into a single renderer call.
- Replace the importer's broad palette-instruction substitution with an explicit
  adaptation of sphere and shadow palette selections. Its current `$F0` to
  `$F2` substitution does not adapt the shadow's `$F1`.
- Add `tri_clip` and `clip_edge` to locally compiled renderer modules:
  updated triangles call `vex_tri_clip`, which calls `vex_clip_intersect`.
  Resolve any further actual linker dependencies without importing unrelated
  shaded-mesh features.
- Keep generated output in `build/`; do not hand-edit generated includes.
  Review dependency rules for any newly consumed upstream inputs.

Bring up the denser sphere and establish safe timing before enabling the shadow.
If necessary, temporarily adapt `show_sprite` to display only the ball during
this stage; the final result must include both.

### 2. Verify timing and make rendering interrupt-safe

Previous actual port measurement at reset orientation:
**112,858 cycles = 14.10725 ms at 8 MHz**. This is near the approximately
133,000-134,000 cycles available per video frame. It is not a new-mesh benchmark.

The entire current `Render` is inside `php` / `sei` / `plp` because Veranda's IRQ
preserves VERA selectors/address ports, but not FX cache/multiplier state.
With substantially more geometry, this can exceed one frame. Multiple VSYNCs
while interrupts are masked can collapse into one pending interrupt, so the
elapsed-byte-clock motion scheme cannot recover all lost ticks.

- Profile clear, transform/project and face drawing across multiple rotations,
  including extrema, using MCP breakpoints and cycle counts.
- Measure longest uninterrupted critical section as well as total drawing time.
- If a full render is too long, introduce safe boundaries that finish FX work
  and turn FX off before allowing interrupts, then reestablish all required FX
  state before continuing. Prove the boundaries are safe from library code;
  do not merely remove `sei`.
- Two draw halves are not automatically sufficiently short. If needed, use
  finer face batches or other existing renderer boundaries.
- Keep the completed-buffer swap atomic so partially rendered images are never
  displayed. Account for task switches/menu events between interruptible stages.
- A lower drawing rate is acceptable only if VSYNC-driven motion and responsive
  controls remain correct. Skipping renders alone does not solve excessively
  long interrupt masking. Report the achieved rate rather than promising 60 fps.

### 3. Integrate shadow without touching Veranda-owned resources

Current VRAM allocation:

| Use | Address |
| --- | --- |
| Mouse image, must remain untouched | `$16C00` |
| Sphere double buffers, 2 KB each | `$17400`, `$17C00` |
| Proposed shadow image, 2 KB | `$18400` |
| App tiles, starting at tile 16 | `$13200` |
| Tile map | `$1AC00` |
| FX scratch | `$1F000` |
| Sprite 1 attributes | `$1FC08` |
| Sprite 2 attributes | `$1FC10` |

`$18400` is in the SDK sprite-image region (`$16C00` through `$1ABFF`) and
outside existing ball buffers. Reconfirm resource use before assigning it.
Upstream's shadow image at `$15000` would overlap app tiles and must be relocated.

- Use sprite 2 and maintain correct depth ordering behind the sphere.
- Keep the upstream radius 28 and shadow offsets (`dx=6`, `dy=-4`) unless the
  observed port requires a documented coordinate adaptation.
- Do not write upstream palette entry 17 at `$1FA22`: Veranda owns the UI
  palette. Use an unused black entry in app palette row 2 and adjust shadow
  pixel indices and sprite attributes consistently.
- Initialize the static image once. Update both sprite positions with motion.
- Hide both sprites while menus are open, restore both afterwards, and disable
  both on quit. Verify aside/resume and palette restoration with the SDK helpers.

The previous CPU allocation ended around `$67D8`, below the `$8800` limit.
Check the new linker map; there is headroom, but no upgraded footprint has been
measured. Keep the application below its configured limit and avoid test-launch
scratch addresses `$8400`/`$8500` while the temporary launcher is in use.

### 4. Extend and run actual MCP validation

Use [the existing validator](tools/validate.py). It starts a separate
`veranda-mcp` adapter with a generated app-local config, copies the existing
Veranda package into `build/test-package`, and installs the CVT into
`VERANDA/APPS`. Do not alter the workspace MCP configuration.

Launch the real CVT through Veranda's `GetFile`; `load_prg` cannot load a CVT.
Build symbols remain useful for MCP breakpoints, memory inspection and profiling.

Cover:

- All 62 projected vertices over multiple yaw/pitch samples; compare to exact
  rotation/perspective within an appropriate measured tolerance. Reuse upstream
  `tests/test_sprite_demos.py` sample angles/reference math without editing it.
- Red/white checker raster, winding/visibility, clipping and no buffer overrun.
- Multi-rotation timing and longest IRQ-disabled sections; adapt the old
  single-orientation timing assertion to the verified scheduling design.
- Sphere and shadow movement, both wall reflections, floor/contact alignment,
  pause/resume/reset, menu recovery and clean exit.
- Sprite 0/mouse image integrity, palette isolation, no shadow left on desktop.
- Alt+Tab aside/resume with correct palette and sprite restoration.
- App name, native display mode and existing red/white sphere icon.
- Before-launch, running, moving/resumed and post-exit screenshots. Disable warp
  briefly and advance frames for actual framebuffer presentation.

Useful prior integration traps:

- `_vr_pic_back` returns its result in A, but finishes with `ldx #0`;
  explicitly compare A before branching. Do not rely on its returned Z flag.
- Veranda's mouse is sprite 0. Earlier use of its image address corrupted it.
- Fresh task slots allocate downward from 7, not upward from 0.
- Test UI input needs frame advancement; wheel queues can fill while paused.
- Discover tool schemas before calling MCP tools; failures must fail validation,
  not be swallowed.

Build and validation commands, from the app folder:

```sh
make -B all
make test
make gif
```

If cc65 is not on PATH, use the available `/home/joe/cc65/bin`.
The default MCP interpreter is `../veranda-mcp/.venv/bin/python`; system Python
has Pillow for GIF retiming. Dependencies are expected already built. If tables,
SDK or tools are missing and restoration would write outside this app, ask first.

The native GIF workflow records emulator startup, launch, 714 video frames
(about 12 seconds) of Boing, and the fully redrawn desktop after exit. Preserve
the untouched raw recording; retime through the existing upstream tool.
Use native `-scale 1` for any visible manual emulator; scaling previously caused
a substantial performance drop. Do not interfere with another running emulator.

### 5. Documentation and completion criteria

Update [README.md](README.md) with actual geometry, shadow allocation/palette,
render scheduling and measured timing. Preserve existing build/control/icon
instructions. This handoff is not proof of completed implementation.

Completion requires:

1. Successful app-local build/link/pack with verified memory bounds.
2. Denser mesh and shadow rendered correctly in the real Veranda app.
3. Passing extended MCP checks and evidence that motion/input remain responsive.
4. Updated screenshots/GIF and recorded timing results.
5. No modifications outside the app without permission.

Report any intentional reduction in draw rate and any remaining limitation
explicitly. Do not substitute old screenshots, profiler results or validation
reports for new evidence.
