# GDMC Stage 2 — Road and Plot Generation

A Python planner that uses terrain-aware A* to connect key destinations and reserve roadside building plots. It runs with the Python standard library.

```bash
python gdmc_stage2.py examples/stage2_seed42_terrain.json --output layout.json
```

The winding-river example produces two roads and two plots. The `--demo` option runs a smaller, flatter example. The output includes road widths and centerlines, plot polygons, and entrance coordinates.

![Seed 42 top-down layout](examples/stage2_seed42_preview.png)
