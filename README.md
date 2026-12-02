# GDMC Stage 2 — Terrain-Aware Streets

Stage 2 plans main roads, collector streets, local streets, and footpaths from a Minecraft terrain map. It connects several buildable areas, an approach inspired by [Slothlab’s GDMC 2025 entry](https://github.com/yawgmoth/GDMC25).

![Street layouts generated on flat plains and hilly riverside terrain](examples/stage2_city_layouts.png)

## Run the examples

Run these commands from the repository folder with Python 3. The planner uses the Python standard library.

```bash
python gdmc_stage2.py --demo flat --output layout_flat.json
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout.json
```

The built-in 160 × 128 flat map produces **24 enclosed city blocks and 171 reachable plots**. The included 88 × 64 winding-river map produces **3 road and path segments and 7 reachable plots**. The shorter `--demo` command selects the built-in river map.

## How terrain changes the layout

- **Flat land** supports 18 × 16-block spacing between opposing street centerlines. Main roads widen to five blocks where the ground supports the full footprint. Collectors connect the local grid to main roads. Local streets provide access to plots.
- **Slopes and woodland** influence the routes. A* charges extra for changes in elevation, sharp turns, and wooded biomes. Continuous dry terraces can support a grid. Narrow or uneven areas receive individual streets and shorter links.
- **River edges** remain available for narrow footpaths. The planner keeps plots off the immediate bank and gives streets a higher cost near water. With `--bridge`, it can add a three-block-wide crossing up to 14 water blocks long between level landings when the far bank has room for at least two new plots.

These rules are Minecraft adaptations of street hierarchy, connected-block, and hillside design guidance. [FHWA road hierarchy](https://www.fhwa.dot.gov/policy/23cpr/chap1.cfm) · [Auckland Transport street design guide](https://at.govt.nz/media/1989354/urban-street-and-road-design-guide-1-1-2022.pdf#page=25) · [City of Hayward hillside design guidelines](https://www.hayward-ca.gov/sites/default/files/COH%20Hillside%20Design%20Urban-Wildland%20Interface%20Guidelines.pdf#page=7)

## Run the 256 × 256 map on macOS

Run this command from the repository folder with `terrain_256.json` on your Desktop.

```bash
python gdmc_stage2.py ~/Desktop/terrain_256.json --bridge --output ~/Desktop/layout_256_city.json
```

The bridge layout has **10 enclosed city blocks and 130 reachable plots**. Running the same map in land mode produces **3 enclosed city blocks and 64 reachable plots**. [Bridge layout](examples/stage2_256_bridge.png) · [Land layout](examples/stage2_256_preview.png)

## Capture a saved Minecraft world

The offline reader exports the surface height, biome, and surface liquid mask from a saved Java Edition Overworld. Save and close the world first so the region snapshot is consistent. Choose a fully explored rectangle and use its starting world X and Z, followed by its width and depth in blocks. The capture command uses `nbtlib` and supports standard deflate, gzip, and uncompressed Anvil regions.

```bash
python -m pip install nbtlib
python gdmc_capture_terrain.py "$HOME/Library/Application Support/minecraft/saves/My World" \
  --area 0 0 128 128 --output "$HOME/Desktop/terrain_minecraft.json"
python gdmc_stage2.py "$HOME/Desktop/terrain_minecraft.json" \
  --output "$HOME/Desktop/layout_minecraft.json"
```

Replace `My World` and the four area values with the save name and coordinates you want. The capture stores `origin_xz`, and the generated layout carries it forward alongside the local road and plot coordinates.

### Reproduce the real-terrain test

This 64 × 160-block crop from a public Java save produced 11 road and path segments and 25 reachable plots. Stage 3 consumed all 25 plots. The crop crosses `Z = 0`, so it exercises reading two adjacent region files. [Public source regions](https://github.com/MestreLion/mcworldlib/tree/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region)

![Stage 2 layout produced from a saved Minecraft coastline](examples/stage2_real_coast.png)

```bash
gdmc_save="$(mktemp -d)" &&
mkdir -p "$gdmc_save/region" &&
curl -fsSL "https://raw.githubusercontent.com/MestreLion/mcworldlib/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region/r.-2.-1.mca" \
  -o "$gdmc_save/region/r.-2.-1.mca" &&
curl -fsSL "https://raw.githubusercontent.com/MestreLion/mcworldlib/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region/r.-2.0.mca" \
  -o "$gdmc_save/region/r.-2.0.mca" &&
python gdmc_capture_terrain.py "$gdmc_save" --area -576 -80 64 160 --output terrain_coast.json &&
python gdmc_stage2.py terrain_coast.json --output layout_coast.json
```

The legacy biome name lookup uses historical Java biome IDs. [Biome data](https://github.com/PrismarineJS/minecraft-data/blob/master/data/pc/1.16.2/biomes.json)

## Data format

- **Input** includes `heightmap[z][x]`, `biome_map[z][x]`, and an optional `water_mask[z][x]`.
- **`roads`** records the segment type, width, and centerline. Types are `main_street`, `collector_street`, `side_street`, `local_link`, `waterfront_path`, and `bridge`.
- **`city_blocks`** records the four street centerline corners of each completed rectangle.
- **`plots`** records plot polygons and reachable entrances for Stage 3. The right and bottom plot edges are exclusive.
- **`destinations`** records the network entrance, selected junctions, and available map exit, farm, and shoreline access points.

Output coordinates use `[x, z]` relative to the input grid. A bridge additionally records `deck_y` in the input heightmap’s vertical convention and `water_span` for the number of water cells under its centerline.
