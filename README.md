# GDMC Stage 2 — Terrain regions and roads

Stage 2 divides a Minecraft map into terrain regions, connects their junctions and grows local streets. The planner reads the actual ground height in every district. A high plateau can carry a level road. A short, steep bank can change a route even when every block is labeled plains.

## Postwar mode · one road supplies the citadel

Run this from the extracted repository folder. The built-in example uses only Python 3 and needs no Minecraft server or terrain download.

```bash
python3 gdmc_stage2.py --demo valley --postwar --output layout.json --site-map sites.html
```

Open `sites.html` locally in a browser. On Linux run `xdg-open sites.html`. On macOS run `open sites.html`. Choose **Village**, **Pass** or **Citadel** to zoom in. Select a plot to see its purpose, entrance, dimensions and access. Choose **Wheat fields**, **Hay meadows** or **Pasture** to compare how the same ground scores for different uses on a 0–100 scale. Use **Road plan** to return to the actual reservations.

To try a generated island with an inland lake, or repeat a captured survey, run either command.

```bash
python3 gdmc_stage2.py --random-map --seed 42 --postwar --output island.json --site-map island.html
python3 gdmc_stage2.py lab_terrain.json --postwar --output replay.json --site-map replay.html
```

### Why fields and houses go where they do

The fictional postwar valley draws on medieval settlements in England and Central Europe. The examples describe regional patterns. The block sizes, scores, height thresholds and single guarded road are choices for this project.

| Use | Historical example | Stage 2 placement and access |
| --- | --- | --- |
| Homes and gardens | At [Melkinthorpe](https://historicengland.org.uk/listing/the-list/list-entry/1016758), houses faced a street or green. Gardens lay behind the houses, with open fields beyond the back lanes. | Put village homes on dry ground facing a lane. Reserve 5 × 5 blocks at the front, with a 5 × 5 or 5 × 3 rear garden called a croft. |
| Wheat | At [East Matfen](https://historicengland.org.uk/listing/the-list/list-entry/1016351), open fields were divided into strips. Plough teams turned at the ends on headlands. | Reserve an open field near the barn before routing uphill. Three or four strips share a two-block turning space at the cart entrance. Keep roads out of the entire field. |
| Hay | [Buckinghamshire's river meadows](https://heritageportal.buckinghamshire.gov.uk/theme/tbc602) provided winter feed. | Look for low, open ground within 12 steps of inland water, level with the water or one block higher. Exclude that low bank from wheat, village homes and the barn. Give hay carts access if a meadow fits. |
| Animals | In the [Dorset chalk valleys](https://historicengland.org.uk/research/results/reports/8157/DorsetDownsandCranborneChaseChalkandLimestoneMixed#page=7), livestock used pastures near the village and higher grazing land reached by tracks. | Look for a pen near the village and grazing land farther from the bank. A one-block livestock path called a droveway starts at the pen and keeps clear of crops and the grain road. |
| Grain storage | [Bradford-on-Avon](https://www.english-heritage.org.uk/visit/places/bradford-on-avon-tithe-barn/history/) had a large fourteenth-century barn serving a manor farm. | The village barn is the collection point. Carts reach the highland granary through the guarded pass. The citadel has no farms. |

### Planning rules

1. Survey the regions. Score village, citadel, wheat, meadow, pasture, housing and waterfront sites using elevation, local relief, vegetation and distance to inland water. The gate needs at least four blocks of height advantage and 44 blocks of horizontal separation from the village.
2. Rank site pairs by access cost, nearby arable land, usable space, height and separation. Try up to 16 pairs. Reserve the barn and gatehouse, then a field and its cart lane. Try fields of 12 × 17, 10 × 14 and 8 × 10 blocks with at most one block of height variation. At a promising entrance, compare the average suitability of each feasible orientation.
3. Use A* to route a three-block-wide supply road around the reserved areas. Choose a checkpoint on a straight stretch, with a short path to a watchtower site overlooking it. Leave nearby ruins without a road.
4. Connect a landing with a bank no more than three blocks above water. Connect the granary and market to the gate, then the keep by footpath. Fit optional sites, including the meadow, pen and pasture. A watermill needs an observed local water-level change. Place homes along lanes, extending a lane when space is scarce.
5. Validate the cart route from field to granary. Remove the full width of the checkpoint in a copy of the paved grid, including footpaths. Reject any bypass or loss of local access. This checks generated roads and paths. Players can still cross open ground.

Terrain scores are estimates. The planner uses the nearest inland water surface as a local height reference. The survey cannot establish seasonal flood risk, soil fertility, river flow or real crop yields. A plot is a land reservation. Stage 2 does not plant crops, place animals or build houses.

### Make room for a village

Use `--postwar --prepare` for selective tree clearing and level building sites. To see an offline example, run

```bash
python3 gdmc_stage2.py --demo valley --postwar --prepare --output layout.json --site-map sites.html
```

Open **Site work** in `sites.html`. Green dots show mapped trunks that stay, magenta crosses mark removals, red cells need cutting and blue cells need filling. Choose **Village** and select the workshop to see the proposed ground level. Switch to **Road plan** to hide the work overlay.

- **Tree clearing.** Road costs include trees across the full width so a small detour can save a tree. Only trunks inside a final street, path, active building site, landing, field or pen are marked. Trees in rear gardens and unused land stay. The synthetic examples add a repeatable tree map. For an imported survey, provide `tree_mask[z][x]` for removable trunks and `blocked_mask[z][x]` for protected objects. With no tree mask, the planner assumes no known trunks. A forest biome alone never authorizes removing a block.
- **Level sites.** Pick a common ground Y that moves the fewest blocks while keeping the entrance within one step of its street. A column can change by one block at most. Houses use only their front building site. Gardens, roads, waterfront landings, mills, ruins and farmland keep their original slopes. A site that cannot fit these constraints is rejected.
- **Output.** For each prepared plot, `pad_y` is the new ground Y and `natural_entrance_height` is the surveyed entrance Y. The original terrain remains available for comparison. `site_work.trees` lists local trunk positions and `grading` lists `[x, z, original_y, target_y]`. The lab adds `site_work.changes` with local X/Z, absolute Y and before/after block IDs. This records direct writes. Keep a separate backup of your test world.

### How shared streets shape the prepared town

With `--postwar --prepare`, Stage 2 considers groups of sites and the roads needed to reach them. Select **Village green** or **Outer court** in the site map when either fits. The valley example contains both. The historical evidence motivates these rules. The weights and dimensions are design choices.

| Evidence | Decision in the planner |
| --- | --- |
| The [Wharram Percy plan](https://www.english-heritage.org.uk/siteassets/home/visit/places-to-visit/wharram-percy-deserted-medieval-village/wharram-percy-deserted-medieval-village-phased-plan.pdf) shows rows of homes and a green. [Maulds Meaburn](https://historicengland.org.uk/listing/the-list/list-entry/1018934) had back lanes by the gardens. | Compare one or two rows facing a shared green, including the cost of reaching each group. A rear path needs to save at least four walking steps to a working site and justify any new tree cuts. If no green fits, put homes on other accessible lanes. |
| [Pfaffenschlag](https://www.archeologickyatlas.cz/en/lokace/slavonice_jh_ves_pfaffenschlag) followed a stream. [Hanging Grimston](https://historicengland.org.uk/listing/the-list/list-entry/1019093/) had terraced house plots. | Favor short rows that follow a bank on tight sites. Compare slope, paving, cut and fill, and trees across the row. Grade each house separately so the village can step uphill. |
| The [Wharram Percy survey](https://historicengland.org.uk/research/results/reports/6454/WharramPercyDesertedMedievalVillageNorthYorkshire_ArchaeologicalInvestigationandSurvey_SurveyReport) describes a road avoiding a steeper climb. [Émilien et al.](https://perso.liris.cnrs.fr/egalin/Articles/2012-villages.pdf) model terrain and curvature in procedural road planning. | Run a second A* search with a cost of 3 per turn and 5 for consecutive changes of elevation in the same direction. Take that route only within 18% of the first route's length. Check that closing the pass still separates the two settlements. |
| [Goodrich](https://historicengland.org.uk/listing/the-list/list-entry/1014904) had a partly leveled outer ward. The [outer castle at Malbork](https://zamek.malbork.pl/en/home/visit/history-of-the-castle/years-1280-1457/) included a granary. | Try an open 5 × 5 unloading yard near the gate. A cart lane runs along two edges to serve the granary and trading site. Where this does not fit, give the two sites separate access. |

### Compare saved plans

Run the following from the repository folder. The last command prints one CSV row per layout.

```bash
python3 gdmc_stage2.py --demo valley --postwar --prepare --output valley.json --site-map valley.html
python3 gdmc_stage2.py --random-map --seed 99 --postwar --prepare --output island.json --save-terrain terrain99.json --site-map island.html
python3 gdmc_metrics.py valley.json island.json
```

For a paired test, give both versions the same saved terrain, including its tree mask. The table totals the demo valley and synthetic island seeds 42, 17, 24, 5 and 99, comparing [e17936a](https://github.com/KoseiHoriJP/gdmc-stage2/commit/e17936a1b4742e15dcae4ce3154df09e1be1c09f) with the shared-street planner. Each version chose its own sites.

| Measure across six maps | Previous | Revised |
| --- | ---: | ---: |
| Village house sites | 29 | 58 |
| House sites in rows of three or more | 0 | 46 |
| Turns on the six grain roads | 96 | 58 |
| Grain road steps | 783 | 771 |
| Distinct blocks under all roads and footpaths | 3,871 | 4,361 |
| Trees marked for removal | 55 | 58 |
| Blocks cut or filled | 346 | 318 |

Rows have aligned entrances facing the same way with up to two blocks between plots. Turns count centerline direction changes. The revised plans all passed cart access, local access and checkpoint closure checks. Only two fit the full court. Seeds 42 and 5 had more turns and seed 99 needed 87 blocks of leveling, up from 48. The seed 99 rear lane saved 24 walking steps between its endpoints. These six synthetic maps measure specific tradeoffs. Test a copy of the actual world before drawing conclusions about other terrain.

### Test on a Minecraft Java lab PC

Use a disposable test world with GDMC HTTP running locally. Find a large area with inland water and a reachable plateau. In **Minecraft chat**, for a 192 × 192 test area, enter

```text
/buildarea set ~-96 -64 ~-96 ~95 319 ~95
```

Leave the world unpaused. In the **terminal**, from the extracted project folder, run

```bash
python3 gdmc_lab.py --postwar
```

The command above paves only roads and paths. To include tree removal and leveling, use this command instead.

```bash
python3 gdmc_lab.py --postwar --prepare
```

Open `lab_sites.html` to review the plan. Check the proposed block changes in `lab_layout.json`. The run also saves `lab_terrain.json` and a road preview in `lab_preview.png`. Each run replaces these files. **Press Enter for preview only.** Typing `BUILD` applies the selected mode to the current world. The script does not construct buildings.

The optional survey inspects block states using [GDMC HTTP](https://github.com/Niels-NTG/gdmc_http_interface/blob/v1.8.4/docs/Endpoints.md). It looks for straight, single-stem oak, birch and spruce trees 3–10 logs tall on soil, with matching natural leaves. Branches, nests, nearby structures, missing state information or an incomplete survey can rule out clearing. It checks the immediate surroundings. A player-built tree could resemble a natural one. Low natural leaves in the way may be trimmed. Remaining leaves can decay through normal Minecraft updates.

The lab checks known surfaces, headroom, support under cuts and the selected trees. It rechecks the build area, heights and affected blocks before writing, then reads back the edits. Keep the world unpaused and avoid other edits while it runs. An interrupted build can leave partial changes. Use a fresh copy of your world for testing.

### Output for the building stage

- A successful plan has `postwar.status = "planned"`. The `village` and `citadel` values in `postwar` are local road endpoints. `checkpoint` contains the three pavement cells used for the closure test. `omitted` lists optional types that did not fit.
- In prepared mode, reserve each `public_spaces` polygon as open ground. Its `access` is on the adjacent road and `plot_ids` identify the sites it serves. A `back_lane` records `walk_steps_saved` between its ends.
- Each plot carries a `type`, `zone`, footprint polygon, entrance, ground Y, floor limits, suitability layer and score. `road_access` is a centerline point outside the plot, or null for ruins. The main site scores use the barn and gate access points. Farm plots use the mean suitability across the whole footprint. Other scores use the plot entrance.
- Village plots include a `height_above_water` range in blocks where inland water is known. Village houses carry `house_site` and `croft`. The wheat field carries `headland` and `strips`. These polygons partition the original plot, with the upper X and Z bounds excluded. Reserve each parent plot only once.
- A pasture refers to its pen through `pen_id`. The road with `purpose = "pasture"` connects their access points. The meadow, pen, pasture, field and ruins reserve no building floors.
- Road records include `purpose`, `zone`, `width`, `centerline` and `elevation`. The first is the grain road. `region_connections` and `regional_metrics` describe that one inter-settlement link. Coverage is measured without a target.
- A survey can return `postwar.status = "unsuitable"` with a reason and empty roads and plots. Try another area when the search finds no fit. The lab will not offer to pave.
- The optional `blocked_mask[z][x]` uses true for unusable cells. For saved captures add `origin_xz` to local coordinates to recover world X and Z. The planner expects ground Y, with water level recorded at the surface.
- Postwar mode uses an overland connection. Omit `--bridge`, `--coverage`, `--route` and `--shortcut-budget`. The original generator and all of its options remain available without `--postwar`.

Run the regression tests with `python3 -m unittest discover -v`.


## Explore roads across the whole island

On seed 42 the generator lays out 76 roads and paths across the island. The map opens with a trip from **Plains 12 to Woodland 7**. Both junctions are at Y 65. The blue route follows low ground along the western side of the island, while the purple route takes a shorter crossing that reaches Y 72.

![Whole-island road map and elevation profiles of two real routes between the same junctions](examples/stage2_island_roads.png)

| Trip along built roads | Distance | Total climb | Total descent | Terrain cost |
|---|---:|---:|---:|---:|
| Lowest terrain cost | 268 blocks | 1 block | 1 block | 280 |
| Shortest distance | 250 blocks | 7 blocks | 7 blocks | 334 |

[Open or download the interactive island example.](examples/stage2_island_roads.html) On macOS, you can generate it from the repository folder with the following command.

```bash
python3 gdmc_stage2.py --random-map --seed 42 --output layout_island.json \
  --road-map island_roads.html && open island_roads.html
```

Select two connected junctions under **Region trip**. Both alternatives follow built vehicle roads, including approved bridge decks. When the shortest route also achieves the lowest terrain cost, the inspector reports that result. The initial view compares up to twelve widely separated junction pairs and opens the one that shows the largest terrain-cost saving among them. Every connected pair is available in the selectors.

Choose **One road or path** or tap a road on the map to inspect its elevation. The slider follows the same point on the map and the profile, including along mountain footpaths. Road color shows the largest local height range in a window of up to four steps containing that part of the centerline. Level sections are dark green, one block of variation is orange, and two or more are magenta. The HTML file opens offline and works with `--demo`, random islands, and saved terrain files. On a single-region map you can inspect its individual roads and paths.

## Find a road between two points

This example starts at **A (4, 15), Y 64**, and ends at **B (32, 15), Y 68**. Both routes have room for a three-block-wide road and climb four blocks in total. The straight line climbs all four in a row. A* chooses a 42-block route through a gentler part of the same slope.

![Overhead map of two routes on one plain and a graph of the ground height at every step](examples/stage2_elevation_routes.png)

| Route on the lowland example | Length | Largest elevation change over four steps | Cost using the same terrain rules |
|---|---:|---:|---:|
| Straight across the bank | 28 blocks | 4 blocks | 92 |
| Selected by A* | 42 blocks | 1 block | 66 |

From the repository folder on macOS, run this to reproduce the example. The 35% coverage setting leaves both alignments open for the comparison.

```bash
python3 gdmc_stage2.py examples/lowland_terrace.json.gz --coverage 35 \
  --route 4 15 32 15 --output layout.json --stage-maps grade.svg
open grade.svg
```

On your own map, supply a terrain file and two local **X Z** coordinate pairs. The third panel of the SVG shows the proposed route in blue and its elevation profile below. The query finds the minimum-cost alignment across the full map, keeps a three-block road clear of existing plots, and uses an inland bridge only if the settlement has approved one. The proposal is returned separately so you can compare routes on the same settlement.

## Generate an island

From the repository folder, run the following with Python 3. The planner and map exports use only the standard library.

```bash
python gdmc_stage2.py --random-map --seed 42 --save-terrain terrain_island.json \
  --output layout_island.json --stage-maps island.svg --preview streets.png
```

Open `island.svg` in a browser to inspect all three stages. On seed 42, vehicle roads reach 13 area junctions. A 57-block trail reaches a flat mountain site at Y 115–116. The middle panel shows regional links, and the charts below trace a regional road and the mountain approach. Omit `--seed 42` for a fresh island. The seed is saved with both JSON files. The terrain file and layout can go directly to the plot-cropping stage. A captured Minecraft map keeps its original shape and water. To run the flat demo or the small river example, use these commands.

```bash
python gdmc_stage2.py --demo flat --output layout_flat.json --stage-maps flat.svg
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout_small.json
```

![Island seed 42 from terrain survey through regional links to final streets, with two elevation profiles](examples/stage2_island_plan.png)

[Open the full-size island plan.](examples/stage2_island_plan.svg)

## How the map becomes a street network

| Step | Decision |
|---|---|
| 1. Survey the terrain | Read surface height, biome and water. Trace the sea from the boundary. Measure local relief and mark ground that can carry a three-block-wide road. |
| 2. Draw the areas | Group adjacent dry cells by local relief, woodland and distance to water. Preserve water gaps and abrupt cliffs. Absorb tiny patches into neighboring areas and subdivide very large uniform tracts by walking distance. |
| 3. Choose sites and junctions | Survey level mountain terraces and identify places with room for a single lot. Position each junction on its area's connected road-suitable ground and favor routes that leave those scarce lots clear. |
| 4. Pick the connections | Connect neighboring districts through low-cost gateways. With `--bridge`, consider one inland crossing. Score each extra route by the terrain-adjusted travel cost it saves across all pairs of connected junctions per unit of new construction. |
| 5. Route the main roads | A* compares distance, rises and falls, sustained grades and slopes across the road from each junction to its gateway. Both sides of a land connection meet at adjacent cells. A bridge connects its two surveyed landings. Shared approaches are paved once. |
| 6. Connect the terraces and grow local streets | Give each reachable mountain terrace a road or walking trail. Plains districts grow street grids and waterfront districts can add paths along the bank. |
| 7. Set building limits | Inspect the full footprint of each roadside lot and record its terrain, maximum floors and maximum height for the building stage. |
| 8. Check the result | Walk from the town entrance along the finished roads. Report reachable junctions and how much of the island is within walking distance of a street. |

The five area types are plains, woodland, hills, mountains and waterfront. The survey samples nearby dry points up to six blocks away on each axis. A range of at least six blocks marks hilly ground. A range of at least 18, elevation at least 24 blocks above the reference level, or a mountain biome marks mountain ground. The reference is the median sea-surface height when ocean is present and the lower tenth percentile of land heights otherwise. Gentle land within eight dry steps of water becomes waterfront. The remaining land follows the woodland biome or becomes plains. Water has area ID zero.

### How much land the town serves

The default target is 85% of connected road-suitable ground within **12 walking steps of a vehicle street centerline**. Each step moves one block horizontally with at most one block of rise or fall. A second measurement counts all dry ground, including narrow beaches and mountains, and allows the walk to use any walkable dry cell. On island seed 42, 20,593 of 22,190 connected road-suitable cells meet the first measure (92.8%). Across the whole island, 21,747 of 27,839 dry cells are within that walk (78.1%).

| Terrain | Connected road-suitable ground served | Reachable junctions / areas | Plots |
|---|---:|---:|---:|
| Island, seed 42, 256 × 256 | 92.8% | 13 / 14 by road, 1 additional area by trail | 230 |
| Saved Minecraft coast, 64 × 160 | 89.0% | 10 / 18 | 60 |
| Flat plains, 160 × 128 | 89.5% | 4 / 4 | 261 |
| River and hills with a bridge, 256 × 256 | 92.3% | 23 / 23 | 708 |

[Earlier street-network comparison on flat and river terrain.](examples/stage2_city_layouts.png)

Use `--coverage 90` to request a larger service area. The planner finishes whole blocks and streets, so actual coverage can exceed the target. Cliffs, water and the availability of suitable plots can limit expansion.

### Choosing regional shortcuts

First, the planner evaluates the accessible boundary crossings between each pair of neighboring areas. Both approaches and the crossing itself count toward the cost. It connects the reachable areas, then tries extra links and measures how much each would reduce the total terrain-adjusted cost of trips between all pairs of junctions. Shared road segments count once toward construction. The planner selects the greatest travel saving per unit of new construction and recalculates after each addition. Each selected shortcut must save at least eight travel-cost units and cover its construction cost. The default allows up to one shortcut per five connected districts, with one available for smaller networks.

| Same island seed 42 and same 13 junctions | Mean trip length across 78 pairs | Mean terrain cost across 78 pairs | Longest trip by distance |
|---|---:|---:|---:|
| Previous version | 151.1 blocks | 198.8 | 284 blocks |
| Current version | 155.2 blocks | 193.2 | 282 blocks |

Both networks were scored using the current grade rules. Lower terrain cost means the route requires less modeled effort across the ground. On this island, reaching that improvement adds about four blocks to the average trip. Each A* route minimizes its own score on the permitted terrain. Selecting a whole network with a fixed paving budget is a separate, greedy planning decision.

Use `--shortcut-budget 76` to cap optional paving at 76 new centerline steps, or `--shortcut-budget 0` to keep just the required network. Street coverage is measured separately.

## How terrain changes the layout

- **Flat land** supports blocks 16 deep and typically 15 to 21 wide between street centerlines. Some local streets end at T-junctions along the collectors. Main roads widen to five blocks where the ground supports the full footprint. Collectors connect the local grid to main roads. Local streets provide access to plots.
- **Elevation in every area.** Each horizontal step costs one unit on level ground. A one-block rise or drop adds six units for a vehicle road. Continuing an incline in the direction being surveyed costs extra, as does a hillside falling away across the width of the road. Absolute height alone has no surcharge. A* breaks equal-cost ties by favoring fewer bends. Woodland clearing and work near the shore have separate construction costs.
- **Local streets and paths.** A straight side of a proposed city block must be competitive with the cheapest usable route between its corners. Where a block does not fit, a collector can reach new ground by following a gentler approach. One-block footpaths use lighter slope penalties and can reach sites where a vehicle road does not fit.
- **Sea and inland water.** On a sea-framed island, the entrance is a dry road landing beside the sea with a bank at most two blocks above or below the water surface. An island with cliff shores uses an inland entrance. The sea search starts at ocean-tagged frame water, or at the water perimeter on a fully surrounded map, and stops at named rivers and lakes. Roads and bridges avoid the sea. Inland water can receive one optional bridge up to 14 water blocks long when level landings and two far-bank plots fit. Narrow walking paths can follow the shore.
- **Road width and slope.** Five-block main roads need a gentle plains footprint. Other drivable corridors use three blocks. Road centerlines allow at most one block of rise or fall per step. In rugged terrain with more than 15 blocks of sampled relief, a three-block road can use a locally level 3 × 3 footprint with at most one block of height variation.

### Building on a mountain terrace

The survey checks both orientations of a 5 × 6 lot. Its 30 ground blocks must vary by at most one block. The surrounding one-block border must also be dry, with at most two blocks of elevation change across the lot and border together. For a dedicated mountain site, the ground must belong to mountainous terrain and be eight or more blocks above the map's reference elevation or have a mountain biome. This keeps valley floors beside high cliffs out of the mountain-site count.

Adjacent valid placements form a terrace. The planner seeks one lot per terrace, first trying three-block road access from the existing vehicle network. It then tries a one-block walking trail when only a pedestrian route fits. Both searches follow the actual heightmap, allowing at most one block of rise or fall per step, and keep the approach clear of the future building. A terrace with no walkable route can remain undeveloped. On island seed 7 a mountain lot at Y 110–111 has road access. On seed 42 the route climbs from Y 72 to Y 114 and meets the lot entrance one block higher.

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

The river terrain has 23 areas in both runs. With a bridge, 26 regional links connect all 23 junctions and the planner forms 29 grid blocks. Without a bridge, 16 junctions are reachable on the home bank. [Earlier river plan with its regional graph.](examples/stage2_region_plan.png)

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

This 64 × 160-block crop from a public Java save produced 18 terrain areas and 22 road and path segments. Ten area junctions were reachable and the planner found 60 plots. The crop crosses `Z = 0`, so it exercises reading two adjacent region files. [Public source regions](https://github.com/MestreLion/mcworldlib/tree/f9d8970049e4894487d5711a94c29e63eabefbbc/data/New%20World/region)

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
- **`regional_metrics`** records the junction-pair count, mean trip on the backbone and completed regional network, longest completed trip, and unique centerline steps. The fields `mean_trip_blocks` and `mean_trip_cost` report length and terrain cost separately, with matching `backbone_mean_trip_*` values for the required network. Each shortcut includes its added steps, estimated construction cost, `trip_blocks_saved` and `travel_cost_saved` at selection time.
- **`mountain_benches_surveyed`** counts terraces before access is decided. Each accepted entry in `mountain_sites` links to its plot ID, elevation range, access mode, actual centerline, per-step Y profile, boundary crossings and cumulative ascent and descent. A one-point approach means an existing road or path already reaches the lot.
- **`regions[].access`** records `road`, `trail`, or null. The vehicle network keeps its own `junction_reachable` flag. Mountain trails are excluded from vehicle-street coverage.
- **`roads`** records segment type, width, centerline and the land area IDs visited. Types include `main_street`, `collector_street`, `side_street`, `local_link`, `waterfront_path`, `mountain_road`, `mountain_trail` and `bridge`.
- **`roads[].elevation` and `region_connections[].elevation`** include the ordered `surface_y` at each point, total `ascent_blocks` and `descent_blocks`, and the maximum absolute elevation difference across a four-step window (`max_window_rise_blocks`). Short routes use their available number of steps (`grade_window_steps`). Bridges use the deck surface.
- **`requested_road`** appears with `--route`. A `found` result includes the proposed centerline, width, cost, length and elevation. An `unsuitable_endpoint` result lists which point lacks clearance. An `unreachable` result means both endpoints fit but no legal vehicle route connects them. The proposed alignment is excluded from the settlement's road and coverage totals.
- **`city_blocks`** records the four street centerline corners and area ID of each completed rectangle.
- **`plots`** records polygons, entrance area IDs, reachable entrances and `building_limits` for each plot. The right and bottom plot edges are exclusive.
- **`landscape`** reports `surrounded_by_sea`, the number of sea cells, and the chosen entrance kind (`coastal_landing`, `map_edge`, `inland`, or null).
- **`coverage`** records the target and walking radius. `served_cells` and `served_percent` use connected road-suitable ground. `served_dry_land_cells` and `served_dry_land_percent` use the complete dry footprint.
- **`destinations`** records the network entrance, selected junctions, and available map exit, farm, and shoreline access points.

Output coordinates use `[x, z]` relative to the input grid. A bridge additionally records `deck_y` in the input heightmap’s vertical convention and `water_span` for the number of water cells under its centerline.
