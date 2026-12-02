# GDMC Stage 2 — Road and Path Placement

Stage 2 finds flat, dry areas and connects them with roads that follow the terrain. It joins the areas with terrain-aware A* routes, grows side streets that serve at least two new plots, and adds local links where they shorten an existing walk. Narrow footpaths connect walkable stretches of the riverbank. The idea of connecting several buildable areas comes from [Slothlab’s GDMC 2025 entry](https://github.com/yawgmoth/GDMC25).

## Run the included example

Run this from the repository folder with Python 3. The planner uses the Python standard library.

```bash
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout.json
```

The included 88 × 64 terrain produces **4 road and path segments and 9 plots**. You can also use the built-in sample with `python gdmc_stage2.py --demo --output layout.json`.

## Run the 256 × 256 map on macOS

Save `terrain_256.json` to your Desktop and run this from the latest extracted repository folder.

```bash
python gdmc_stage2.py ~/Desktop/terrain_256.json --output ~/Desktop/layout_256.json
```

On that map, the planner connects **3 buildable areas** and produces **22 road and path segments and 65 reachable plots**. Four of the street segments create local shortcuts. This layout develops one bank of the river.

![Generated Stage 2 layout on the 256 × 256 map](examples/stage2_256_preview.png)

## Plan a river crossing

Add `--bridge` to look for one straight, three-block-wide crossing between usable banks. The pilot allows up to 14 water blocks in the span. It requires level landings, a walkable connection to the existing street network, and room for at least two new roadside plots on the far bank.

```bash
python gdmc_stage2.py ~/Desktop/terrain_256.json --bridge --output ~/Desktop/layout_256_bridge.json
```

On the 256 × 256 test terrain, the planner spans 10 water blocks and connects 9 plots on the far bank. The resulting network has 26 road and path segments and 77 reachable plots in total.

![Stage 2 output with a bridge to an area on the other bank](examples/stage2_256_bridge.png)

## Data format

- **Input** includes `heightmap[z][x]`, `biome_map[z][x]`, and an optional `water_mask[z][x]`.
- **`roads`** records each segment’s type, width, and centerline. The road types are `main_street`, `side_street`, `local_link`, and `waterfront_path`. When a crossing is selected, a `bridge` segment also includes `deck_y` using the input heightmap’s vertical coordinate convention and `water_span` with the number of water cells under the centerline.
- **`plots`** records plot polygons and walkable entrances for Stage 3. The right and bottom polygon edges are exclusive.
- **`destinations`** records the network entrance, the selected junctions as `district_1`, `district_2`, and so on, plus available farm and shoreline access points.

Output coordinates use `[x, z]` relative to the input grid.
