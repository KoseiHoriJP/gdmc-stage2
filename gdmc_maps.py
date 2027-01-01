"""Dependency-free PNG and SVG output for the terrain-first road planner."""
import base64
import struct
import zlib
from html import escape

AREA_COLORS = {"plain": (181, 204, 141), "woodland": (104, 151, 111), "mountain": (151, 139, 164),
               "hills": (201, 162, 119), "waterfront": (145, 199, 181)}
WATER = (70, 118, 147)
LOT_COLORS = {1: (145, 116, 145), 2: (103, 162, 159), 3: (222, 173, 102)}


def png_bytes(pixels, scale=1):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    rows, cols = len(pixels), len(pixels[0])
    scanlines = bytearray()
    for row in pixels:
        line = b"\0" + b"".join(bytes(color) * scale for color in row)
        scanlines.extend(line * scale)
    header = struct.pack(">IIBBBBB", cols * scale, rows * scale, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))


def region_pixels(grid, regions, heights):
    palette = {r["id"]: AREA_COLORS[r["terrain"]] for r in regions}
    pixels = []
    for z, row in enumerate(grid):
        colors = []
        for x, number in enumerate(row):
            if not number:
                colors.append(WATER)
                continue
            base = palette[number]
            light = 5 * (heights[z][max(0, x - 1)] - heights[z][x])
            light += 6 * (heights[max(0, z - 1)][x] - heights[z][x])
            shade = max(-24, min(20, light)) + (number % 3 - 1) * 5
            border = (x and row[x - 1] not in (0, number)) or (z and grid[z - 1][x] not in (0, number))
            if border:
                colors.append(tuple((channel + 2 * 244) // 3 for channel in base))
            else:
                colors.append(tuple(channel + shade for channel in base))
        pixels.append(colors)
    return pixels


def write_stage_maps(path, terrain, layout, streets):
    """Make three registered views of the same input, with no external assets."""
    grid, regions = layout["region_map"], layout["regions"]
    links = layout["region_connections"]
    mountain_sites = layout.get("mountain_sites", [])
    query = layout.get("requested_road", {})
    postwar = layout.get("postwar")
    profiles = []

    def grade_details(grade, steps):
        span, change = grade["grade_window_steps"], grade["max_window_rise_blocks"]
        summary = f"{steps} steps · ascent {grade['ascent_blocks']} · descent {grade['descent_blocks']} (blocks)"
        steepest = (f"{span}-step elevation change up to {change} block{'s' if change != 1 else ''}"
                    if span else "Both endpoints share one block")
        return summary, steepest

    if query.get("status") == "found":
        grade = query["elevation"]
        profiles.append(("Requested road A to B", grade["surface_y"], "#175481",
                         *grade_details(grade, query["length_blocks"]),
                         "A", "B"))
    else:
        sloped = [link for link in links if link.get("elevation", {}).get("max_window_rise_blocks", 0)]
        if sloped:
            link = max(sloped, key=lambda l: (l["elevation"]["max_window_rise_blocks"],
                       l["elevation"]["ascent_blocks"] + l["elevation"]["descent_blocks"]))
            a, b = link["regions"]
            grade = link["elevation"]
            title = "Grain road from barn to gate" if postwar else f"Regional road · areas {a} and {b}"
            profiles.append((title, grade["surface_y"], "#175481",
                             *grade_details(grade, len(link["centerline"]) - 1),
                             "Barn" if postwar else f"Area {a}", "Gate" if postwar else f"Area {b}"))
        if mountain_sites:
            site = max(mountain_sites, key=lambda s: (s["elevation_range_y"][1], s["length_blocks"]))
            y = site["profile_y"]
            low, high = site["elevation_range_y"]
            profiles.append((f"Mountain {site['access_mode']} · area {site['region']}", y, "#9e2a5d",
                             f"Approach from Y {y[0]} to Y {y[-1]} in {site['length_blocks']} steps.",
                             f"Building footprint at Y {low}–{high} · one floor maximum", "Existing network", "Lot approach"))
    width, depth = len(grid[0]), len(grid)
    ground = region_pixels(grid, regions, terrain["heightmap"])
    scale = min(444 / width, 444 / depth)
    w, h = width * scale, depth * scale
    top = 156
    lower = top + h
    total_height = int(lower + 177 + 109 * len(profiles))
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="1440" height="{total_height}" viewBox="0 0 1440 {total_height}" '
           'font-family="DejaVu Sans, Arial, sans-serif">',
           '<title>From terrain areas to a connected town</title>',
           '<desc>Three views of the same Minecraft terrain. Land regions, chosen junctions and '
           'crossings, and the final streets and paths are shown at the same scale.</desc>',
           '<rect width="100%" height="100%" fill="#f8f7ef"/>']

    def label(x, y, content, size=17, weight=400, color="#294a40", anchor="start"):
        svg.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="{color}" font-size="{size}" '
                   f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(content))}</text>')

    def raster(pixels):
        data = base64.b64encode(png_bytes(pixels, max(1, min(4, round(scale))))).decode("ascii")
        return "data:image/png;base64," + data

    areas_png, city_png = raster(ground), raster(streets)
    reach = sum(r["junction_reachable"] for r in regions)
    title = "Riverside village and highland citadel" if postwar else "From terrain areas to a connected town"
    label(28, 49, title, 35, 700, "#19382d")
    label(29, 80, f"{width} × {depth} Minecraft blocks · Same terrain and orientation in all three views", 18)
    street_subtitle = "Road widths and building limits on each plot"
    if query.get("status") == "found":
        street_subtitle = "Blue line shows the proposed road from A to B"
    elif query.get("status") == "unsuitable_endpoint":
        street_subtitle = "Requested endpoint lacks room for a road"
    elif query.get("status") == "unreachable":
        street_subtitle = "No drivable corridor joins the requested endpoints"
    headings = [("Terrain areas", "Terrain boundaries before road planning"),
                ("Regional connections", "Junctions linked through selected crossings"),
                ("Local streets and paths", street_subtitle)]
    if postwar:
        headings[1] = ("Grain road", "One guarded crossing" if links else "No feasible site pair")
    for index, (name, subtitle) in enumerate(headings):
        left = 28 + index * 476
        ox = left + (444 - w) / 2
        label(left, 115, name, 22, 700, "#19382d")
        label(left, 140, subtitle, 15)
        svg.append(f'<image x="{ox:.2f}" y="{top}" width="{w:.2f}" height="{h:.2f}" '
                   f'xlink:href="{city_png if index == 2 else areas_png}" image-rendering="pixelated"/>')
        def xy(point):
            return ox + (point[0] + 0.5) * scale, top + (point[1] + 0.5) * scale

        if index == 1:
            for link in links:
                pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in map(xy, link["centerline"]))
                ink = "#58d9cd" if link["role"] == "shortcut" else "#fff8d7"
                svg.append(f'<polyline points="{pts}" fill="none" stroke="#334e45" '
                           'stroke-width="4.4" stroke-linejoin="round" stroke-linecap="round"/>')
                svg.append(f'<polyline points="{pts}" fill="none" stroke="{ink}" '
                           'stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
            for link in links:
                left_gate, right_gate = list(map(xy, link["gateways"]))
                x = (left_gate[0] + right_gate[0]) / 2
                y = (left_gate[1] + right_gate[1]) / 2
                bridge = link["kind"] == "bridge"
                color = "#a55e9d" if bridge else "#de9a48"
                radius = 5 if bridge else 3.1
                svg.append(f'<path d="M{x:.1f} {y-radius:.1f} l{radius} {radius} -{radius} {radius} '
                           f'-{radius} -{radius} Z" fill="{color}" stroke="#473d30" stroke-width="1"/>')
        if index < 2:
            for region in regions:
                if region["junction"] is None:
                    continue
                x, y = xy(region["junction"])
                active = region["junction_reachable"]
                svg.append(f'<g><title>{escape(region["name"])} · {region["status"]}</title>')
                if index == 0:
                    svg.append(f'<text x="{x:.1f}" y="{y+4:.1f}" text-anchor="middle" '
                               'font-size="13" font-weight="700" fill="#183a30" stroke="#f7f5dd" '
                               f'stroke-width="3" paint-order="stroke">{region["id"]}</text>')
                else:
                    svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.4" stroke="#274537" '
                               f'stroke-width="1.8" fill="{"#f7f3cc" if active else "#a5b5aa"}"/>')
                svg.append('</g>')
        if index in (1, 2):
            for site in mountain_sites:
                plot = layout["plots"][site["plot_id"] - 1]
                mx, my = xy(plot["entrance"])
                if index == 1 and len(site["centerline"]) > 1:
                    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in map(xy, site["centerline"]))
                    dash = ' stroke-dasharray="4 2"' if site["access_mode"] == "trail" else ""
                    svg.append(f'<polyline points="{pts}" fill="none" stroke="#ffede8" stroke-width="4"/>')
                    svg.append(f'<polyline points="{pts}" fill="none" stroke="#9e2a5d" stroke-width="2.4"{dash}/>')
                low, high = site["elevation_range_y"]
                svg.append(f'<g><title>Mountain lot {plot["id"]}, Y {low}–{high}, {site["access_mode"]}</title>'
                           f'<path d="M{mx:.1f} {my-5:.1f} l5 9 h-10 Z" fill="#9e2a5d" '
                           'stroke="white" stroke-width="1.5"/></g>')
        landing = layout["destinations"].get("coastal_landing")
        if index == 2 and landing:
            lx, ly = xy(landing)
            svg.append(f'<g><title>Coastal landing</title><circle cx="{lx:.1f}" cy="{ly:.1f}" '
                       'r="5.6" fill="#16334b" stroke="white" stroke-width="2.5"/></g>')
        if index == 2 and query.get("status") == "found":
            points = " ".join(f"{x:.1f},{y:.1f}" for x, y in map(xy, query["centerline"]))
            svg.append(f'<polyline points="{points}" fill="none" stroke="white" stroke-width="5"/>')
            svg.append(f'<polyline points="{points}" fill="none" stroke="#175481" stroke-width="2.8"/>')
            ends = [(query["start"], "A"), (query["goal"], "B")]
            if query["start"] == query["goal"]:
                ends = [(query["start"], "A/B")]
            for p, name in ends:
                x, y = xy(p)
                svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="#175481" stroke="white"/>')
                label(x, y+3.5, name, 10, 700, "white", anchor="middle")
        svg.append(f'<rect x="{ox:.2f}" y="{top}" width="{w:.2f}" height="{h:.2f}" '
                   'fill="none" stroke="#a9b9a8"/>')

    bridges = sum(link["kind"] == "bridge" for link in links)
    label(28, lower + 31, f"{len(regions)} land areas", 17, 700)
    label(504, lower + 31, f"{len(links)} regional links · {bridges} bridge{'s' if bridges != 1 else ''}", 17, 700)
    metrics = layout.get("regional_metrics", {})
    if postwar and links:
        label(504, lower + 54, f"{postwar['grain_road_steps']} steps from the barn to the gate", 14)
    elif metrics.get("junction_pairs"):
        label(504, lower + 54, f"Mean trip {metrics['backbone_mean_trip_blocks']} → "
              f"{metrics['mean_trip_blocks']} blocks with shortcuts", 14)
    coverage = layout["coverage"]
    label(980, lower + 31, f"{reach} reachable junctions · {len(layout['plots'])} plots", 17, 700)
    coverage_text = f"{coverage['served_percent']}% of connected road-suitable land"
    if "served_dry_land_percent" in coverage:
        coverage_text += f" · {coverage['served_dry_land_percent']}% of all dry land"
    label(980, lower + 55, coverage_text, 14)
    legend = [("Plains", AREA_COLORS["plain"]), ("Woodland", AREA_COLORS["woodland"]),
              ("Hills", AREA_COLORS["hills"]), ("Mountains", AREA_COLORS["mountain"]),
              ("Waterfront", AREA_COLORS["waterfront"]), ("Water", WATER)]
    x = 28
    for name, color in legend:
        svg.append(f'<rect x="{x}" y="{lower+61}" width="16" height="12" fill="rgb{color}"/>')
        label(x+23, lower+72, name, 15)
        x += 112
    label(28, lower + 104, "Regional map", 15, 700)
    label(152, lower + 104, "Cream backbone · teal shortcuts · gray junctions lack vehicle access · diamonds mark gateways · pink triangles mark mountain plots", 15)
    label(28, lower + 133, "Street map", 15, 700)
    street_key = "Cream main roads · orange collectors · tan local streets · yellow footpaths · purple bridge decks"
    if postwar:
        street_key = "Cream grain road · orange cart lanes · tan local streets · yellow footpaths · plum livestock path"
    if layout["destinations"].get("coastal_landing"):
        street_key += " · dark blue dot at the coastal landing"
    label(152, lower + 133, street_key, 15)
    label(28, lower + 158, "Plot limits", 15, 700)
    for index, (floors, color) in enumerate(LOT_COLORS.items()):
        x = 152 + index * 205
        svg.append(f'<rect x="{x}" y="{lower+146}" width="16" height="13" fill="rgb{color}"/>')
        label(x+23, lower+158, f"{floors} floor{'s' if floors != 1 else ''} maximum", 15)
    if postwar:
        label(785, lower + 158, "Gold wheat strips · lime gardens · teal hay · dark green pasture", 15)
    for row, (title, profile, color, detail, note, start_label, end_label) in enumerate(profiles):
        offset = lower + 109 * row
        label(28, offset+204, title, 20, 700)
        label(28, offset+232, detail, 16)
        label(28, offset+258, note, 16)
        chart_x, chart_y, chart_w, chart_h = 635, offset+243, 690, 52
        floor, ceiling = min(profile), max(profile)
        for value in sorted({floor, ceiling}):
            y = chart_y - chart_h * (value-floor) / max(1, ceiling-floor)
            svg.append(f'<path d="M{chart_x} {y:.1f}h{chart_w}" stroke="#d9dbd0"/>')
            label(chart_x-10, y+4, f"Y {value}", 13, anchor="end")
        points = [(chart_x + chart_w*i/max(1, len(profile)-1),
                   chart_y - chart_h*(v-floor)/max(1, ceiling-floor)) for i, v in enumerate(profile)]
        line = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        svg.append(f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2.7"/>')
        for x, y in (points[0], points[-1]):
            svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{color}"/>')
        if len(profile) == 1:
            label(chart_x, chart_y+23, "Start and arrival are at the same point.", 13)
        else:
            label(chart_x, chart_y+23, start_label, 13)
            label(chart_x+chart_w, chart_y+23, end_label, 13, anchor="end")
    svg.append('</svg>')
    path.write_text("\n".join(svg), encoding="utf-8")
