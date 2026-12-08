# GDMC Stage 2 — Terrain regions and roads

Stage 2 surveys a Minecraft terrain grid, connects its regions and finds buildable sites at different elevations. On the 256 × 256 island below, roads reach 13 area junctions from the west coast. A 57-block walking trail connects the central mountain's flat building site at Y 115–116. Teal links in the middle panel show regional shortcuts. The pink triangle marks the mountain lot, and the chart traces its approach one block at a time. [Open the island map at full size.](examples/stage2_island_plan.svg)

![The same island shown as terrain areas, a junction network around the mountain, and streets with plots colored by building-height limit](examples/stage2_island_plan.png)

## Generate an island

From the repository folder, run the following with Python 3. The planner and map exports use only the standard library.

```bash
python gdmc_stage2.py --random-map --seed 42 --save-terrain terrain_island.json \
  --output layout_island.json --stage-maps island.svg --preview streets.png
```

Open `island.svg` in a browser to inspect all three stages. Omit `--seed 42` for a fresh island. The seed is saved with both JSON files. The terrain file and layout can go directly to the plot-cropping stage. A captured Minecraft map keeps its original shape and water. To run the flat demo or the small river example, use these commands.

```bash
python gdmc_stage2.py --demo flat --output layout_flat.json --stage-maps flat.svg
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout_small.json
```

## How the map becomes a street network

| Step | Decision |
|---|---|
| 1. Survey the terrain | Read surface height, biome and water. Trace the sea from the boundary. Measure local relief and mark ground that can carry a three-block-wide road. |
| 2. Draw the areas | Group adjacent dry cells by local relief, woodland and distance to water. Preserve water gaps and abrupt cliffs. Absorb tiny patches into neighboring areas and subdivide very large uniform tracts by walking distance. |
| 3. Choose sites and junctions | Survey level mountain terraces and identify places with room for a single lot. Position each junction on its area's connected road-suitable ground and favor routes that leave those scarce lots clear. |
| 4. Pick the connections | Connect neighboring districts through low-cost gateways. With `--bridge`, consider one inland crossing. Score each extra route by the travel distance it saves across all pairs of connected junctions per unit of new construction. |
| 5. Route the main roads | A* routes within each area's terrain from its junction to the chosen gateway. Both sides of a land connection meet at adjacent cells. A bridge connects its two surveyed landings. Shared approaches are paved once. |
| 6. Connect the terraces and grow local streets | Give each reachable mountain terrace a road or walking trail. Plains districts grow street grids and waterfront districts can add paths along the bank. |
| 7. Set building limits | Inspect the full footprint of each roadside lot and record its terrain, maximum floors and maximum height for the building stage. |
| 8. Check the result | Walk from the town entrance along the finished roads. Report reachable junctions and how much of the island is within walking distance of a street. |

The five area types are plains, woodland, hills, mountains and waterfront. The survey samples nearby dry points up to six blocks away on each axis. A range of at least six blocks marks hilly ground. A range of at least 18, elevation at least 24 blocks above the reference level, or a mountain biome marks mountain ground. The reference is the median sea-surface height when ocean is present and the lower tenth percentile of land heights otherwise. Gentle land within eight dry steps of water becomes waterfront. The remaining land follows the woodland biome or becomes plains. Water has area ID zero.

### How much land the town serves

The default target is 85% of connected road-suitable ground within **12 walking steps of a vehicle street centerline**. Each step moves one block horizontally with at most one block of rise or fall. A second measurement counts all dry ground, including narrow beaches and mountains, and allows the walk to use any walkable dry cell. On island seed 42, 20,238 of 22,190 connected road-suitable cells meet the first measure (91.2%). Across the whole island, 21,309 of 27,839 dry cells are within that walk (76.5%).

| Terrain | Connected road-suitable ground served | Reachable junctions / areas | Plots |
|---|---:|---:|---:|
| Island, seed 42, 256 × 256 | 91.2% | 13 / 14 by road, 1 additional area by trail | 206 |
| Saved Minecraft coast, 64 × 160 | 88.6% | 10 / 18 | 53 |
| Flat plains, 160 × 128 | 89.5% | 4 / 4 | 261 |
| River and hills with a bridge, 256 × 256 | 91.4% | 23 / 23 | 694 |

[Earlier street-network comparison on flat and river terrain.](examples/stage2_city_layouts.png)

Use `--coverage 90` to request a larger service area. The planner finishes whole blocks and streets, so actual coverage can exceed the target. Cliffs, water and the availability of suitable plots can limit expansion.

### Choosing regional shortcuts

The planner measures the shortest trip between every pair of road junctions on the routed centerlines. Shared sections count once. It tries each available neighboring-district connection, estimates the cost of its new segments from length, elevation changes and terrain, and chooses the greatest trip saving per construction unit. It recalculates after every addition. The default allows up to one shortcut per five connected districts, with one available for smaller networks. Each accepted link must save at least eight trip blocks across the network and at least its construction cost in trip blocks.

| Seed 42 on the same terrain and 13 road junctions | Mean trip across all 78 pairs | Longest trip | Unique regional centerline steps |
|---|---:|---:|---:|
| Previous island planner | 163.7 | 309 | 671 |
| Current planner | 151.1 | 284 | 750 |

Use `--shortcut-budget 76` to cap optional paving at 76 new centerline steps, or `--shortcut-budget 0` to keep just the required network. Street coverage is measured separately.

## How terrain changes the layout

- **Flat land** supports blocks 16 deep and typically 15 to 21 wide between street centerlines. Some local streets end at T-junctions along the collectors. Main roads widen to five blocks where the ground supports the full footprint. Collectors connect the local grid to main roads. Local streets provide access to plots.
- **Slopes and woodland** influence the routes. A* charges extra for changes in elevation, sharp turns, and wooded biomes. The planner surveys the connected terrain for complete blocks with gentle street grades and usable lot interiors. When the grid cannot extend into a gap, the planner looks for ground with room for plots and connects it with a collector street.
- **Sea and inland water.** On a sea-framed island, the entrance is a dry road landing beside the sea with a bank at most two blocks above or below the water surface. An island with cliff shores uses an inland entrance. The sea search starts at ocean-tagged frame water, or at the water perimeter on a fully surrounded map, and stops at named rivers and lakes. Roads and bridges avoid the sea. Inland water can receive one optional bridge up to 14 water blocks long when level landings and two far-bank plots fit. Narrow walking paths can follow the shore.
- **Road width and slope.** Five-block main roads need a gentle plains footprint. Other drivable corridors use three blocks. A* favors routes with fewer elevation changes and lower surrounding relief. In rugged terrain with more than 15 blocks of sampled relief, a three-block road can use a locally level 3 × 3 footprint with at most one block of height variation.

### Building on a mountain terrace

The survey checks both orientations of a 5 × 6 lot. Its 30 ground blocks must vary by at most one block. The surrounding one-block border must also be dry, with at most two blocks of elevation change across the lot and border together. For a dedicated mountain site, the ground must belong to mountainous terrain and be eight or more blocks above the map's reference elevation or have a mountain biome. This keeps valley floors beside high cliffs out of the mountain-site count.

Adjacent valid placements form a terrace. The planner seeks one lot per terrace, first trying three-block road access from the existing vehicle network. It then tries a one-block walking trail when only a pedestrian route fits. Both searches follow the actual heightmap, allowing at most one block of rise or fall per step, and keep the approach clear of the future building. A terrace with no walkable route can remain undeveloped. On island seed 7 a mountain lot at Y 110–111 has road access. On seed 42 the route climbs from Y 73 to Y 114 and meets the lot entrance one block higher.

### What the building stage receives

| Ground under the lot | Maximum floors | Maximum height including the roof |
|---|---:|---:|
| Inland plains, lot height range 0–1 block | 3 | 12 blocks |
| Woodland, waterfront, or plains with a 2-block range | 2 | 8 blocks |
| Hills or mountain benches, lot height range 0–1 block | 1 | 5 blocks |
| Steeper sites, immediate shoreline or water | No plot | — |

These limits are design settings for this generator. The planner checks every cell under the lot and uses the strictest physical terrain or district it touches. Ordinary lots require sampled surrounding relief of at most 11 blocks. A surveyed mountain terrace may support a one-floor building in steeper surroundings when its footprint, border and approach pass the checks above. A later builder can accept a template when its floors fit `plot.building_limits.max_floors` and its highest roof block is at or below `plot.entrance_height + plot.building_limits.max_height_blocks`.

The earlier district-connection design drew on [Slothlab’s GDMC 2025 entry](https://github.com/yawgmoth/GDMC25). These rules are Minecraft adaptations of street hierarchy, connected-block, and hillside design guidance. [FHWA road hierarchy](https://www.fhwa.dot.gov/policy/23cpr/chap1.cfm) · [Auckland Transport street design guide](https://at.govt.nz/media/1989354/urban-street-and-road-design-guide-1-1-2022.pdf#page=25) · [City of Hayward hillside design guidelines](https://www.hayward-ca.gov/sites/default/files/COH%20Hillside%20Design%20Urban-Wildland%20Interface%20Guidelines.pdf#page=7)

## Run the 256 × 256 map on macOS

The repository includes the 256 × 256 river-and-hills terrain. Run these commands from its folder to open the actual plan and save the layout for Stage 3.

```bash
python gdmc_stage2.py examples/terrain_256.json.gz --bridge \
  --output "$HOME/Desktop/layout_256_expanded.json" \
  --stage-maps "$HOME/Desktop/stage2_256.svg" &&
open "$HOME/Desktop/stage2_256.svg"
```

The river terrain has 23 areas in both runs. With a bridge, 26 regional links connect all 23 junctions and the planner forms 35 grid blocks. Without a bridge, 16 junctions are reachable on the home bank. [Earlier river plan with its regional graph.](examples/stage2_region_plan.png)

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

This 64 × 160-block crop from a public Java save produced 18 terrain areas and 24 road and path segments. Ten area junctions were reachable and the planner found 53 plots. The crop crosses `Z = 0`, so it exercises reading two adjacent region files. [Public source regions](https://github.com/MestreLion/mcworldlib/tree/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region)

[Earlier comparison on the same saved Minecraft coastline.](examples/stage2_real_coast.png)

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
- **`regional_metrics`** records the junction-pair count, mean trip on the backbone and completed regional network, longest completed trip, and unique centerline steps. Each optional link includes its added steps, estimated construction cost and total trip blocks saved when selected.
- **`mountain_benches_surveyed`** counts terraces before access is decided. Each accepted entry in `mountain_sites` links to its plot ID, elevation range, access mode, actual centerline, per-step Y profile, boundary crossings and cumulative ascent and descent. A one-point approach means an existing road or path already reaches the lot.
- **`regions[].access`** records `road`, `trail`, or null. The vehicle network keeps its own `junction_reachable` flag. Mountain trails are excluded from vehicle-street coverage.
- **`roads`** records segment type, width, centerline and the land area IDs visited. Types include `main_street`, `collector_street`, `side_street`, `local_link`, `waterfront_path`, `mountain_road`, `mountain_trail` and `bridge`.
- **`city_blocks`** records the four street centerline corners and area ID of each completed rectangle.
- **`plots`** records polygons, entrance area IDs, reachable entrances and `building_limits` for each plot. The right and bottom plot edges are exclusive.
- **`landscape`** reports `surrounded_by_sea`, the number of sea cells, and the chosen entrance kind (`coastal_landing`, `map_edge`, `inland`, or null).
- **`coverage`** records the target and walking radius. `served_cells` and `served_percent` use connected road-suitable ground. `served_dry_land_cells` and `served_dry_land_percent` use the complete dry footprint.
- **`destinations`** records the network entrance, selected junctions, and available map exit, farm, and shoreline access points.

Output coordinates use `[x, z]` relative to the input grid. A bridge additionally records `deck_y` in the input heightmap’s vertical convention and `water_span` for the number of water cells under its centerline.
