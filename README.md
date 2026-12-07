# GDMC Stage 2 — Terrain regions and roads

Stage 2 reads a Minecraft terrain grid, divides dry land into areas, chooses junctions and crossings, then routes the roads. The numbered areas, route network and finished streets below all come from one run on the same 256 × 256 input. [Open the scalable map](examples/stage2_region_plan.svg)

![Three views of the same Minecraft map showing terrain areas, regional links, and local streets](examples/stage2_region_plan.png)

## Run a random landscape

From the repository folder, run the following with Python 3. The planner and map exports use only the standard library.

```bash
python gdmc_stage2.py --random-map --seed 42 --bridge \
  --output layout.json --stage-maps stage2.svg --preview streets.png
```

Open `stage2.svg` in a browser to inspect the three stages. Omit `--seed 42` for a fresh 256 × 256 synthetic landscape. The command prints its seed and records it in the layout. A saved Minecraft terrain file uses the same planner. The flat demo and small river example still run as follows.

```bash
python gdmc_stage2.py --demo flat --output layout_flat.json --stage-maps flat.svg
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout_small.json
```

## How the map becomes a street network

| Step | Decision |
|---|---|
| 1. Survey the terrain | Read surface height, biome and water. Mark cells that can carry a three-block-wide road. |
| 2. Draw the areas | Group adjacent dry cells by local relief, woodland and distance to water. Preserve water gaps and abrupt cliffs. Absorb tiny patches into neighboring areas and subdivide very large uniform tracts by walking distance. |
| 3. Choose junctions | Set a junction on the central part of each area's connected road-suitable ground. Areas without a usable site stay visible. |
| 4. Pick the connections | For each neighboring pair, evaluate walkable boundary crossings from both junctions. Connect the town with a minimum-cost tree of candidate land links. Add a few shortcuts when the existing journey is over 60% longer. With `--bridge`, consider one feasible crossing to another bank. |
| 5. Route the main roads | A* routes within each area's terrain from its junction to the chosen gateway. Both sides of a land connection meet at adjacent cells. A bridge connects its two surveyed landings. Shared approaches are paved once. |
| 6. Grow local streets | Each plains area can grow its own grid around its junction. Narrow terraces and wooded or hilly areas use individual local routes. Waterfront areas can have paths along the bank. Local street centerlines stay within their area. |
| 7. Check the result | Measure reachability from the town entrance on the actual road footprints and report street coverage on connected road-suitable ground. |

The four terrain labels are plains, woodland, hills and waterfront. A local height range of six or more blocks at the sampled points marks hills. On gentler terrain, land within eight dry walking steps of water takes the waterfront label before the biome is considered. Water has ID zero. A homogeneous flat plain can still have several planning areas. Area boundaries are independent of the bridge and coverage settings.

### How much land the town serves

The default target is 85%. Coverage counts the share of connected, road-suitable ground within **12 walking steps of a vehicle street centerline**. Each step moves one block horizontally with at most one block of rise or fall. The street needs dry ground across its three-block width. Separate landmasses enter the count when a planned bridge connects them. Footpaths do not contribute to the coverage figure.

| Same input in both runs | Previous coverage | Region-first coverage | Reachable plots, previous → current |
|---|---:|---:|---:|
| Saved Minecraft coast, 64 × 160 | 95.2% | 90.3% | 78 → 61 |
| Flat plains, 160 × 128 | 85.5% | 89.5% | 289 → 261 |
| River and hills with a bridge, 256 × 256 | 93.7% | 90.6% | 823 → 715 |

[Compare the previous and region-first street networks on flat and river terrain.](examples/stage2_city_layouts.png)

Use `--coverage 90` to request a larger service area. The planner finishes whole blocks, roads, and local access streets, so actual coverage can exceed the target. Terrain can limit expansion too. The small winding-river example reaches 67.3% with the default settings.

## How terrain changes the layout

- **Flat land** supports blocks 16 deep and typically 15 to 21 wide between street centerlines. Some local streets end at T-junctions along the collectors. Main roads widen to five blocks where the ground supports the full footprint. Collectors connect the local grid to main roads. Local streets provide access to plots.
- **Slopes and woodland** influence the routes. A* charges extra for changes in elevation, sharp turns, and wooded biomes. The planner surveys the connected terrain for complete blocks with gentle street grades and usable lot interiors. When the grid cannot extend into a gap, the planner looks for ground with room for plots and connects it with a collector street.
- **River edges** remain available for narrow footpaths. The planner keeps plots off the immediate bank and gives streets a higher cost near water. With `--bridge`, it can add a three-block-wide crossing up to 14 water blocks long between level landings when the far bank has room for at least two new plots.

The earlier district-connection design drew on [Slothlab’s GDMC 2025 entry](https://github.com/yawgmoth/GDMC25). These rules are Minecraft adaptations of street hierarchy, connected-block, and hillside design guidance. [FHWA road hierarchy](https://www.fhwa.dot.gov/policy/23cpr/chap1.cfm) · [Auckland Transport street design guide](https://at.govt.nz/media/1989354/urban-street-and-road-design-guide-1-1-2022.pdf#page=25) · [City of Hayward hillside design guidelines](https://www.hayward-ca.gov/sites/default/files/COH%20Hillside%20Design%20Urban-Wildland%20Interface%20Guidelines.pdf#page=7)

## Run the 256 × 256 map on macOS

The repository includes the 256 × 256 river-and-hills terrain. Run these commands from its folder to open the actual plan and save the layout for Stage 3.

```bash
python gdmc_stage2.py examples/terrain_256.json.gz --bridge \
  --output "$HOME/Desktop/layout_256_expanded.json" \
  --stage-maps "$HOME/Desktop/stage2_256.svg" &&
open "$HOME/Desktop/stage2_256.svg"
```

The terrain has 23 areas in both runs. With a bridge, 26 regional links connect all 23 junctions and the planner forms 37 grid blocks. Without a bridge, 16 junctions are reachable on the home bank. The PNG previews show full road widths and plot footprints over surface relief. [Bridge layout](examples/stage2_256_bridge.png) · [One-bank layout](examples/stage2_256_preview.png)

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

This 64 × 160-block crop from a public Java save produced 18 terrain areas and 37 road and path segments. Ten area junctions were reachable, and Stage 3 read all 61 plots. The crop crosses `Z = 0`, so it exercises reading two adjacent region files. [Public source regions](https://github.com/MestreLion/mcworldlib/tree/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region)

![Before and after street coverage on the same saved Minecraft coastline](examples/stage2_real_coast.png)

```bash
gdmc_save="$(mktemp -d)" &&
mkdir -p "$gdmc_save/region" &&
curl -fsSL "https://raw.githubusercontent.com/MestreLion/mcworldlib/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region/r.-2.-1.mca" \
  -o "$gdmc_save/region/r.-2.-1.mca" &&
curl -fsSL "https://raw.githubusercontent.com/MestreLion/mcworldlib/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region/r.-2.0.mca" \
  -o "$gdmc_save/region/r.-2.0.mca" &&
python gdmc_capture_terrain.py "$gdmc_save" --area -576 -80 64 160 --output terrain_coast.json &&
python gdmc_stage2.py terrain_coast.json --output layout_coast.json --preview roads_coast.png
```

The legacy biome name lookup uses historical Java biome IDs. [Biome data](https://github.com/PrismarineJS/minecraft-data/blob/master/data/pc/1.16.2/biomes.json)

## Data format

- **Input** accepts plain `.json` or gzip-compressed `.json.gz` and includes `heightmap[z][x]`, `biome_map[z][x]`, and an optional `water_mask[z][x]`.
- **`region_map[z][x]`** contains the land area ID at each block, with zero for water.
- **`regions`** gives each area's ID, name, terrain type, cell count, junction, planning status and measured junction reachability. A null junction means the area has no usable road site. An unconnected junction can remain on an isolated landmass. `region_root` identifies the starting area of the regional network.
- **`region_connections`** records each linked pair of area IDs, its role (backbone or shortcut), its two gateways and its routed junction-to-junction centerline. Bridge links also include the deck centerline and elevation.
- **`roads`** records the segment type, width, centerline and the land area IDs visited in travel order. Types are `main_street`, `collector_street`, `side_street`, `local_link`, `waterfront_path`, and `bridge`.
- **`city_blocks`** records the four street centerline corners and area ID of each completed rectangle.
- **`plots`** records plot polygons, entrance area IDs and reachable entrances for Stage 3. The right and bottom plot edges are exclusive.
- **`coverage`** records the target, walking radius, map-wide and connected road-suitable cell counts, served cells, and achieved percentage.
- **`destinations`** records the network entrance, selected junctions, and available map exit, farm, and shoreline access points.

Output coordinates use `[x, z]` relative to the input grid. A bridge additionally records `deck_y` in the input heightmap’s vertical convention and `water_span` for the number of water cells under its centerline.
