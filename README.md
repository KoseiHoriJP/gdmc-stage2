# GDMC Stage 2 — Road and Plot Generation

A Python planner that uses terrain-aware A* to connect key destinations and reserve roadside building plots. It runs with the Python standard library.

```bash
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout.json
```

The winding-river example produces two roads and two plots. The `--demo` option runs a smaller, flatter example. The output includes road widths and centerlines, plot polygons, and entrance coordinates.

![Seed 42 top-down layout](examples/stage2_seed42_preview.png)

## Run the 256 × 256 map on macOS

Save `terrain_256.json` to your Desktop. Download [the updated Python script](https://github.com/KoseiHoriJP/gdmc-stage2/blob/0e2f1dbc7d67607a2f668c52bf45d47b9d65dbba/gdmc_stage2.py) from its GitHub file page using **Download raw file**. Save it to Downloads as `gdmc_stage2.py`, then run:

```bash
python ~/Downloads/gdmc_stage2.py ~/Desktop/terrain_256.json --output ~/Desktop/layout_256_v2.json
```

On that test map, the updated planner prints `Generated 13 roads and 49 plots.` It keeps a side street when that branch makes room for at least two new plots. The full paths in the command allow it to run from any Terminal folder.
