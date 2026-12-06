"""Adapt the original sphere routines and retile its grid for Veranda."""

import math
import re
import sys
from pathlib import Path


def byte_rows(data: bytes | bytearray) -> str:
    return "\n".join(
        "        .byte " + ",".join(f"${b:02X}" for b in data[i : i + 16])
        for i in range(0, len(data), 16)
    )


def generate(otter: Path, out: Path) -> None:
    source = (otter / "demos/asm/sphere.s").read_text()
    constants = []
    for name in ("RINGS", "RING_SIZE", "VERTEX_COUNT", "FACE_COUNT"):
        match = re.search(rf"^{name} = ([^;\n]+)", source, re.MULTILINE)
        if match is None:
            raise ValueError(f"Missing upstream geometry constant: {name}")
        constants.append(f"{name} = {match[1].strip()}")
    (out / "geometry.inc").write_text("\n".join(constants) + "\n")
    routines = source[source.index("init_shadow:\n") :]
    for instruction in ("lda #$F0", "lda #$F1"):
        if routines.count(instruction) != 1:
            raise ValueError(f"The upstream palette selection changed: {instruction}")
        routines = routines.replace(instruction, "lda #$F2")
    instruction = "jmp vex_draw_strips_indexed"
    if routines.count(instruction) != 1:
        raise ValueError("The upstream indexed drawing call changed")
    routines = routines.replace(instruction, "jmp DrawHalfInterruptible")
    (out / "sphere.inc").write_text(
        "; Generated from OtterVeX demos/asm/sphere.s; palette row 2.\n" + routines
    )

    pixels = bytearray([14] * (320 * 240))
    for y in range(16, 192):
        for x in range(16, 305):
            if x % 16 == 0 or y % 16 == 0:
                pixels[y * 320 + x] = 15
    for y in range(192, 224):
        depth = (y - 192) / 31
        for line in range(19):
            back = 16 + 16 * line
            front = 319 * line / 18
            x = int(back + (front - back) * depth + 0.5)
            pixels[y * 320 + x] = 15
        if y in (192, 207, 223):
            left = int(16 * (1 - depth) + 0.5)
            right = int(304 + 15 * depth + 0.5)
            pixels[y * 320 + left : y * 320 + right + 1] = bytes(
                [15] * (right - left + 1)
            )

    tiles: dict[bytes, int] = {}
    tile_data = bytearray()
    tile_map = bytearray()
    for ty in range(30):
        for tx in range(40):
            tile = bytes(
                pixels[(ty * 8 + y) * 320 + tx * 8 + x] << 4
                | pixels[(ty * 8 + y) * 320 + tx * 8 + x + 1]
                for y in range(8)
                for x in range(0, 8, 2)
            )
            if tile not in tiles:
                tiles[tile] = len(tiles) + 16
                tile_data.extend(tile)
            index = tiles[tile]
            tile_map.extend((index & 255, 0x20 | (index >> 8)))
    if len(tiles) + 16 > 480:
        raise ValueError("Background exceeds Veranda's tile region")
    text = (
        "; Generated 8x8 4-bpp tiles, palette row 2, starting at tile 16.\n"
        "scene_map:\n" + byte_rows(tile_map) + "\nscene_tiles:\n"
        + byte_rows(tile_data) + "\nscene_tiles_end:\n"
    )
    (out / "scene.inc").write_text(text)
    print(f"Grid: {len(tiles)} tiles, {len(tile_data)} bytes; map {len(tile_map)} bytes")
    icon = []
    for y in range(32):
        line = []
        for x in range(32):
            u, v = (x - 15.5) / 14, (y - 15.5) / 14
            radius = u * u + v * v
            if radius > 1:
                line.append(".")
            elif radius > 0.90:
                line.append("K")
            else:
                z = math.sqrt(1 - radius)
                # Tilt the latitude rings so the checks read as a rotating sphere.
                latitude = math.asin(v * math.cos(0.4) - z * math.sin(0.4))
                depth = v * math.sin(0.4) + z * math.cos(0.4)
                longitude = math.atan2(u, depth) + 0.3
                band = math.floor((latitude + math.pi / 2) * 4 / math.pi)
                sector = math.floor(longitude * 4 / math.pi)
                line.append("k" if (band + sector) % 2 else "a")
        icon.append("".join(line))
    (out / "icon.txt").write_text("icon Veranda Boing\n" + "\n".join(icon) + "\n")


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
