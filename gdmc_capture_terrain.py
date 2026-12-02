"""Export a rectangle of an offline Minecraft Java save for GDMC Stage 2."""

import argparse
import gzip
import json
import zlib
from io import BytesIO
from pathlib import Path


SECTOR_BYTES = 4096
FLUIDS = {
    "minecraft:water", "minecraft:bubble_column", "minecraft:lava",
    "minecraft:kelp", "minecraft:kelp_plant", "minecraft:seagrass", "minecraft:tall_seagrass",
}
AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
SURFACE_COVER = AIR | {"minecraft:lily_pad"}
LONG_MASK = (1 << 64) - 1
BIOME_FILE = Path(__file__).with_name("legacy_biomes.json")


def read_chunk(region_dir, cx, cz, parse_nbt):
    path = region_dir / f"r.{cx // 32}.{cz // 32}.mca"
    slot = cx % 32 + 32 * (cz % 32)
    if not path.is_file():
        raise ValueError(f"Missing region {path.name} for chunk ({cx}, {cz}). Load that area in Minecraft and save it.")

    with path.open("rb") as data:
        data.seek(slot * 4)
        entry = int.from_bytes(data.read(4), "big")
        sector, count = entry >> 8, entry & 255
        if sector < 2 or count == 0:
            raise ValueError(f"Chunk ({cx}, {cz}) is missing. Load that area in Minecraft and save it.")
        data.seek(sector * SECTOR_BYTES)
        length = int.from_bytes(data.read(4), "big")
        codec = int.from_bytes(data.read(1), "big")
        if length < 1 or length + 4 > count * SECTOR_BYTES:
            raise ValueError(f"Invalid chunk record at ({cx}, {cz}).")
        payload = data.read(length - 1)

    if codec & 128:
        payload = region_dir.joinpath(f"c.{cx}.{cz}.mcc").read_bytes()
        codec &= 127
    elif len(payload) != length - 1:
        raise ValueError(f"Truncated chunk record at ({cx}, {cz}).")

    if codec == 1:
        payload = gzip.decompress(payload)
    elif codec == 2:
        payload = zlib.decompress(payload)
    elif codec != 3:
        raise ValueError(f"Chunk ({cx}, {cz}) uses compression type {codec}; use a Java save with gzip or deflate regions.")

    return parse_nbt(BytesIO(payload))


def packed_value(values, bits, index, padded=True):
    """Read modern padded or pre-1.16 continuous Minecraft long arrays."""
    if padded:
        word, position = divmod(index, 64 // bits)
        shift = position * bits
    else:
        word, shift = divmod(index * bits, 64)
    value = (int(values[word]) & LONG_MASK) >> shift
    if shift + bits > 64:
        value |= int(values[word + 1]) << (64 - shift)
    return value & ((1 << bits) - 1)


def palette_value(palette, values, minimum_bits, index, padded=True):
    if len(palette) == 1:
        return palette[0]
    bits = max(minimum_bits, (len(palette) - 1).bit_length())
    return palette[packed_value(values, bits, index, padded)]


def surface_column(sections, x, y, z, min_y, padded):
    """Find solid ground or exposed fluid under plant and tree cover."""
    while y >= min_y:
        section = sections.get(y // 16, {})
        states = section.get("block_states", {})
        palette = states.get("palette", section.get("Palette"))
        if palette is not None:
            words = states.get("data", section.get("BlockStates"))
            block = palette_value(palette, words, 4, (y % 16) * 256 + z * 16 + x, padded)
            name = str(block["Name"])
            if name not in SURFACE_COVER and not name.endswith(("_log", "_wood", "_leaves")):
                wet = name in FLUIDS or block.get("Properties", {}).get("waterlogged") == "true"
                return y, wet
        y -= 1
    return min_y, True


def column_biome(chunk, sections, legacy_names, x, y, z):
    legacy = chunk.get("Biomes")
    if legacy is not None:
        index = z * 16 + x if len(legacy) == 256 else (y // 4) * 16 + (z // 4) * 4 + x // 4
        value = str(int(legacy[index]))
        return legacy_names.get(value, f"legacy:biome_{value}")

    biomes = sections.get(y // 16, {}).get("biomes")
    if not biomes:
        raise ValueError(f"No surface biome saved at height {y}.")
    index = (y % 16 // 4) * 16 + (z // 4) * 4 + x // 4
    return str(palette_value(biomes["palette"], biomes.get("data"), 1, index))


def capture(world, x, z, width, depth):
    """Return height, biome, and liquid grids in [z][x] order."""
    from nbtlib import File

    if width < 1 or depth < 1:
        raise ValueError("Area width and depth must be positive.")
    region_dir = world / "region"
    if not region_dir.is_dir():
        raise ValueError(f"No Java Overworld region directory at {region_dir}.")
    legacy_names = json.loads(BIOME_FILE.read_text(encoding="utf-8"))
    heights = [[0] * width for _ in range(depth)]
    biomes = [[""] * width for _ in range(depth)]
    water = [[False] * width for _ in range(depth)]

    for cz in range(z // 16, (z + depth - 1) // 16 + 1):
        for cx in range(x // 16, (x + width - 1) // 16 + 1):
            root = read_chunk(region_dir, cx, cz, File.parse)
            chunk = root.get("Level", root)
            status = str(chunk.get("Status", "")).split(":")[-1]
            heights_tag = chunk.get("Heightmaps", {}).get("MOTION_BLOCKING_NO_LEAVES")
            if status != "full" or heights_tag is None:
                raise ValueError(f"Chunk ({cx}, {cz}) needs to be fully generated and saved in Minecraft.")
            if len(heights_tag) not in (36, 37):
                raise ValueError(f"Chunk ({cx}, {cz}) has an unsupported Overworld heightmap.")
            padded = len(heights_tag) == 37
            min_y = int(chunk.get("yPos", 0)) * 16
            sections = {int(part["Y"]): part for part in chunk.get("sections", chunk.get("Sections", []))}
            if not sections:
                raise ValueError(f"Chunk ({cx}, {cz}) has no saved terrain sections.")

            for world_z in range(max(z, cz * 16), min(z + depth, (cz + 1) * 16)):
                for world_x in range(max(x, cx * 16), min(x + width, (cx + 1) * 16)):
                    dx, dz = world_x - x, world_z - z
                    lx, lz = world_x % 16, world_z % 16
                    top_y = min_y + packed_value(heights_tag, 9, lz * 16 + lx, padded) - 1
                    y, wet = surface_column(sections, lx, top_y, lz, min_y, padded)
                    heights[dz][dx] = y
                    water[dz][dx] = wet
                    biomes[dz][dx] = column_biome(chunk, sections, legacy_names, lx, y, lz)

    return {"origin_xz": [x, z], "heightmap": heights, "biome_map": biomes, "water_mask": water}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path, help="Java Edition save folder containing region/")
    parser.add_argument("--area", type=int, nargs=4, required=True, metavar=("X", "Z", "WIDTH", "DEPTH"),
                        help="World X/Z of the northwest corner and size in blocks")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        terrain = capture(args.world, *args.area)
        args.output.write_text(json.dumps(terrain, separators=(",", ":")) + "\n", encoding="utf-8")
    except ModuleNotFoundError as error:
        parser.exit(1, f"Terrain capture needs nbtlib. Install it with python -m pip install nbtlib. ({error})\n")
    except (OSError, ValueError, KeyError, IndexError, TypeError, zlib.error, EOFError) as error:
        parser.exit(1, f"Terrain capture: {error}\n")

    x, z, width, depth = args.area
    print(f"Exported {width} × {depth} blocks from Minecraft at X={x}, Z={z} to {args.output}.")


if __name__ == "__main__":
    main()
