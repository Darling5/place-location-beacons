---
name: place-location-beacons
description: "Plan and audit UWB (TOF, TDOA, VTDOA Ch2/Ch9) or Bluetooth positioning beacons locally from confidential DWG/DXF drawings with or without PDF/color-region references, support single-type or disjoint zone-assigned mixed deployment, create constrained network links and Chinese statistics on dedicated CAD layers, and deliver audited DWG/DXF files. Use for indoor, room, equipment-area, open-area, or industrial beacon layout, quantity estimation, private offline CAD processing, drawing-scale registration, manual zone annotation, and full-coverage grid deployment."
---

# Place Location Beacons

Create an auditable beacon-layout drawing without modifying the source drawing. Process project artifacts locally only. Treat the result as an engineering draft that requires a final site review for mounting feasibility and radio line of sight.

If the runtime throws an `UnknownError` with `Type validation failed` and a `billing.summary` payload, treat it as an upstream agent/runtime schema issue rather than a local CAD or planning failure. Retry in a fresh turn or switch to a different compatible model/runtime; do not route project files through remote converters or hosted notebooks.

## UWB deployment

For every UWB assignment, use [the UWB workflow](references/uwb.md) and `scripts/plan_uwb.py`.
Resolve positioning mode, dimension, floors, candidate mounts, sight lines and stairs. VTDOA needs a channel per zone.
Use 50 m as the maximum effective 3D range. Apply a shorter confirmed limit if supplied.
Never infer anchor pitch from range. Keep missing measurements pending and preserve existing anchors in 复核 mode.
Use only measured or explicitly proposed coordinates, with a separate geometry review for any proposed sites.
For UWB use the per-floor DXF and preview workflow in the linked guide. The grid merger and grid LISP cannot consume these results.
Keep measured BL and UWB outputs separate until their layers, coordinate frames and disjoint zones have been verified.
Only run the legacy UWB grid if the user specifically wants a spacing-based estimate. It cannot verify positioning or timing.

## Bluetooth and preview defaults

For surveyed BL plans use [the measured workflow](references/bluetooth.md) and
`scripts/plan_bluetooth.py`. Do not count raw `road_runs` candidates or treat a pending segment as a zero requirement.
Supply real corner and stair references. Keep floor maps separate. Recompute distances from endpoints.
Remove legends explicitly with `--exclude-rect` for grids. Never assume a fixed legend location.
Install the current requirements including SciPy before grid planning. Regenerate LISP data with this release.
Place one complete grid plan per technology per model-space drawing copy. Keep different floor maps in separate copies.


For **every** BL assignment read [the six Bluetooth rules and fixed output template](references/bluetooth.md) before planning. Use **8–10 m** unless the user specifies a different interval. Measure road widths, alternate below 10 m, cover both sides from 10 m, check junctions, mounting and floor transitions. Check 1–2 corner sites below 10 m and all four from 10 m at crossings, T junctions, turns and exits. Use the site overview for roads and separate floors for each unit including floor one. These rules take precedence over older examples and generic grid rules. A count of existing symbols or a restyle must preserve the supplied placements.

Use [the Bluetooth reference](images/bluetooth-preview.png) and `scripts/render_preview.py` for both clean and numbered views. Keep the same white plan, blue circles, green guides, purple switch rings, lower-right legend and three-column footer. Do not invent project colors or a new dashboard.

## Mandatory intake gate

Read [references/intake-and-local-processing.md](references/intake-and-local-processing.md) before opening or calculating a new project.

For new placement resolve these inputs, asking only about missing decisions:

1. Deployment mode: one technology for the whole project, or a zone assignment such as blue low-risk areas=`BL` and red/orange/yellow areas=`UWB`.
2. UWB mode and dimension, VTDOA channel when applicable, and any explicit BL override.
3. The exact color, room, or polygon assignment for every technology in a mixed project.
4. When no risk-color reference exists, whether to use user-drawn closed deployment boundaries or spend roughly two hours on local automatic room/equipment/open-area interpretation.

State the BL default without asking again for information already supplied.

Determine drawing scale from local CAD units and verified dimensions. If scale cannot be established reliably, ask the user to confirm the CAD-unit-to-metre relation. Never guess from coordinate size, drawing extents, or a weak PDF registration.

When the user provides only DWG/DXF, read [references/manual-zone-annotation.md](references/manual-zone-annotation.md). Ask how rooms, equipment areas, and open areas map to UWB, BL, or exclusion. Recommend manual closed-polyline annotation because local automatic interpretation commonly takes about two hours and still requires user review. Do not start the long automatic path until the user explicitly chooses it.

## Hard constraints

Read [references/deployment-rules.md](references/deployment-rules.md) before planning.

- Assign exactly one user-confirmed beacon type to each room or continuous zone. A project may contain both `UWB` and `BL` only when their assigned zones are disjoint. Never mix both inside one room or zone.
- Check the applicable spacing limit and record any shortened intervals.

### Orthogonal grid areas only

Use these constraints only for explicitly selected grid estimates. Never impose them on measured UWB. Exclude BL roads, junctions, stairs and floor-switch placement from this algorithm.

- Keep ordinary interior grid intervals as close as practical to the selected maximum. Shorten intervals only for perimeter closure, corners, narrow parts, or exclusion avoidance; never apply a global safety factor that densifies the whole plan.
- Give every retained beacon 2–4 links. Do not connect through walls, toilets, or large blocking equipment.
- Connect only same-row or same-column nearest neighbours in the default grid. Diagonal links and X-shaped crossings are forbidden; never use them merely to satisfy the 2-link minimum.
- Never create an isolated three-point triangle or another crowded mini-cluster for automatic coverage repair. Repair an edge deficiency by adding or moving an aligned grid row/column, then validate again.
- Exclude toilets and every reference color or region the user excludes.
- Never use a whole-component bounding rectangle when it would enter an excluded colour or room. Build the envelope from complete orthogonal cells that follow the selected mask; reject every cell whose beacon symbol safety area or any side touches an exclusion.
- Refine an exclusion-touching cell locally, at most once by default. Do not recursively halve it into dense 7.5 m or 3.75 m clusters; leave an exclusion gap and rely on the surrounding valid grid when coverage still passes.
- Fully enclose and cover every selected room/region, including its perimeter, corners, narrow parts, and small appendages. Each continuous region must have a complete closed outer beacon ring; the planner must not remove any outermost row or column. Add beacons whenever coverage is uncertain; never reduce the covered area to reduce quantity.

### All plans

- Exclude toilets and user exclusions. Do not link through walls or equipment.
- Use Simplified Chinese for user-facing drawing text, preview labels, summaries, counts, audit reports, JSON fields, and delivery notes. Internal skill documentation and code may remain in English. Keep necessary technical identifiers such as `UWB`, `BL`, DWG/DXF, and fixed layer names unchanged.
- Keep beacon symbols, network links, and statistics on separate layers in the same DWG/DXF.
- Keep DWG, DXF, PDF, images, previews, JSON, and temporary exports on the local machine. Never upload them to cloud services, online converters, external APIs, remote MCP servers, or hosted notebooks.

## Workflow

1. Confirm single-type or zone-assigned deployment, zone ownership, applicable defaults and explicit overrides. Reuse confirmations already supplied.
2. Run `scripts/preflight_local.py` and keep every operation offline. If no local DWG reader exists, request a locally exported ASCII DXF; never use an online converter.
3. Preserve the original DWG/DXF. Work on a copied output file.
4. Inspect units, model-space extents, dimensions, text, rooms, walls, obstacles, and toilet labels. Treat unitless or conflicting scale as unresolved and ask the user to confirm it.
5. If supplied, render the reference PDF locally and visually inspect it. Identify selected deployment colors/regions and remove legends, title blocks, and explanatory graphics from the mask.
   When no reference exists, obtain the user's room/equipment/open-area deployment mapping and prefer the manual annotation layers defined in `references/manual-zone-annotation.md`.
6. When working from a reference page, register it to CAD coordinates with at least six spatially distributed inliers from four distinct labels. Validate the model against a known dimension such as a 6–7 m road. Reject weak or visually inconsistent registration.
7. Validate the confirmed assignment with `scripts/validate_project_config.py`. For a mixed **grid** project, run `scripts/plan_reference_mask.py --allow-mixed-project` once per disjoint assignment, using explicit `--beacon`, `--spacing-mm`, `--cad-unit-mm`, and `--colors`.
   For BL roads and floor plans, use the measured geometry workflow in [bluetooth.md](references/bluetooth.md) instead. Record separate floor identities and distinguish visual guides from network edges.
8. For grids only, merge mixed-project previews and summaries with `scripts/merge_beacon_plans.py`, then verify that no color, room, point, symbol area, or link belongs to both technologies.
9. Review each continuous region for toilets, walls, and large equipment. Split or remove points/links that cross blockers. Re-run validation after edits.
10. Send the preview and statistics to the user. Wait for approval before writing CAD entities.
11. For grid plans with generated LISP data, load `scripts/place_beacons.lsp`, then load each generated data file and run `(ibl:place)`. Mixed mode preserves the other technology on its own layers and writes type-specific statistics layers. After all requested technologies have been placed and audited, write a new deliverable with `(ibl:save-copy "D:/path/project_已标注.dwg")`; do not overwrite the source drawing or save between mixed-mode passes.
12. Run `scripts/audit_beacons.lsp` on both the DWG and exported DXF. Compare UWB, BL, link, and statistics counts with the combined planner JSON.
13. Open/render the final result locally for visual QA. Deliver the DWG, DXF, preview, and quantity summary.

## Legacy grid estimate example

```powershell
python scripts/plan_reference_mask.py `
  --image reference.png `
  --registration registration.json `
  --beacon UWB `
  --spacing-mm 30000 `
  --cad-unit-mm 1000 `
  --colors red,orange,yellow `
  --out-lisp beacon-data.lsp `
  --out-json beacon-summary.json `
  --preview beacon-preview.png `
  --numbered beacon-numbered.png
```

The registration JSON uses this transform from PDF pixels/points `(x,y)` to CAD coordinates:

```text
X = cr*x + ci*y + tr
Y = ci*x - cr*y + ti
```

## Standard layers

- `LOC_UWB_BEACON`: UWB circles and centered `UWB` text
- `LOC_UWB_LINK`: UWB network lines
- `LOC_BL_BEACON`: Bluetooth circles and centered `BL` text
- `LOC_BL_LINK`: Bluetooth network lines
- `LOC_BEACON_STATS`: framed deployment summary with total/per-region counts, links, spacing, reference, and included/excluded colors
- `LOC_UWB_STATS` and `LOC_BL_STATS`: type-specific summary layers for measured UWB and mixed projects

Do not explode or merge these layers into the base drawing.

## Validation checklist

- Confirm deployment mode and assignment. Apply the BL default or explicit override, and verify UWB visibility, geometry and applicable sync paths. Check all six BL rules for each applicable floor.
- CAD units and drawing scale are verified; unresolved scale was confirmed by the user.
- When registering a reference, registration has at least six spatially distributed inliers from four distinct labels and passes a known-dimension visual check.

For orthogonal grid areas only:

- Planner maximum link distance is at or below the selected limit.
- The median/interior link distance is close to the selected maximum on sufficiently large regions; visibly dense bands exist only where a documented edge or exclusion requires them.
- Selected-room/region coverage is 100%; no boundary, corner, narrow strip, or small appendage is omitted. Every continuous region has a verified closed perimeter ring. When in doubt, add points.
- Minimum/maximum node degree is 2/4.
- Diagonal-link count and non-node crossing count are both zero; there is no isolated automatic mini-cluster.

For all plans:

- Single-type projects contain no opposite-type entities. Mixed projects contain both types only on disjoint confirmed zones, with zero overlap or cross-type links.
- CAD circle count and label count both equal the planner count.
- CAD link count equals the planner link count.
- The preview and CAD summary panels show matching total and per-region counts.
- Excluded colors/rooms contain no points.
- No beacon symbol safety area and no link intersects an excluded colour/room; both exclusion counts are zero.
- DWG and DXF audit results match.
- Preview and final CAD layers pass visual inspection.
- No project or derived artifact left the local machine.

## Included scripts

- `scripts/plan_uwb.py` selects or checks measured UWB stations with `uwb_geometry.py` and `uwb_solver.py`.
- `scripts/bluetooth.py` provides measured road candidates, intersection counts and mounting checks.
- `scripts/render_preview.py` renders a shared preview and optional numbered companion from a local plan.

- `scripts/plan_reference_mask.py`: extracts selected color regions, plans a conservative full-coverage orthogonal grid with closed perimeter rings, validates coverage/connectivity, and creates LISP data, JSON, and a Simplified-Chinese preview.
- `scripts/validate_project_config.py`: validates user-confirmed single or zone-assigned beacon modes and rejects duplicate zone ownership.
- `scripts/merge_beacon_plans.py`: combines disjoint UWB and BL planner outputs into one mixed-project preview and Chinese summary.
- `scripts/preflight_local.py`: checks local CAD/PDF/DXF capabilities and reports an offline fallback without transmitting project data.
- `scripts/export_dwg_texts.lsp`: exports local CAD text landmarks for PDF-to-CAD registration.
- `scripts/place_beacons.lsp`: creates/replaces the dedicated beacon, link, and statistics layers.
- `scripts/audit_beacons.lsp`: counts final layer entities and records statistics text.
- `scripts/register_pdf_to_dwg.py`: estimates a PDF-to-DWG similarity transform from matching text landmarks.
