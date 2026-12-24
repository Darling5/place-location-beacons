# Beacon deployment rules

## Beacon mode

- Confirm deployment mode and exact color/room ownership. Follow [Bluetooth rules](bluetooth.md) for BL, including in mixed projects. Default spacing is 8–10 m. Apply [UWB geometry and timing](uwb.md) by mode and dimension.
- A room or continuous deployment zone uses one positioning technology only. A project may use both technologies when their zones are disjoint.
- Valid modes are UWB (`UWB`) and Bluetooth (`BL`).
- Never deploy UWB and Bluetooth together in the same room.
- Valid mixed example: blue low-risk areas use `BL`; red, orange, and yellow areas use `UWB`.
- Reject any color, room, polygon, point, symbol safety area, or link assigned to both technologies.

## Spacing and network for orthogonal grid areas only

The next two sections apply only to explicit grid estimates. Measured UWB uses mode-specific geometry and timing. For BL roads, intersections, stairs and floor changes use the six BL rules, including staggered road measurements.

- Use an explicit grid pitch. Never derive it from the UWB effective range.
- Spacing may be shorter but must never exceed the limit.
- Use the maximum spacing for ordinary interior rows and columns. Shorter spacing is an edge/closure/obstacle exception, not a global planning target.
- Each beacon must connect to at least 2 and at most 4 neighbouring beacons.
- Links form a local grid and stay within the same continuous deployable region.
- Default links join only immediate neighbours on the same grid row or column. Diagonal links and X-shaped crossings are prohibited.
- Do not add a tight three-point triangle or isolated mini-loop to force the minimum degree. Add or move aligned grid rows/columns instead.
- Walls and large equipment block links unless the drawing or project information proves line of sight.

## Complete enclosure and coverage

- Fully enclose every selected room or deployment region with perimeter beacons and cover its interior with the grid.
- Every continuous region must have a complete closed outer ring. Never prune the outermost row or column because a distance-only coverage test passes.
- Cover all boundaries, corners, narrow strips, recesses, and small connected parts; do not shorten or crop a region to reduce beacon quantity.
- Prefer conservative over-deployment. If coverage is uncertain, add beacons; never accept fewer beacons at the cost of an uncovered area.
- Validate 100% of the selected deployment mask. The maximum distance from any selected point to its nearest beacon must not exceed `maximum spacing / sqrt(2)`.
- Treat any uncovered mask pixel, omitted room part, or open perimeter as a blocking validation failure.

## Exclusions

- Do not deploy in toilets.
- Do not deploy in colors or regions explicitly excluded by the user.
- Do not wrap a selected component with a single bounding rectangle if that rectangle enters an excluded region. Follow the selected-region boundary with closed orthogonal cells.
- Apply a symbol-sized safety expansion to excluded masks. Both beacons and links must stay outside that expanded mask.
- Subdivide an exclusion-touching cell only once by default. Reject any remaining conflict instead of producing a dense recursive cluster.
- Remove the color legend, title block, north arrow, and other explanatory graphics from a color-derived deployment mask.

## CAD delivery

- Keep all source drawings, references, intermediate files, previews, statistics, and CAD outputs local. Never use cloud processing or online DWG conversion.
- Beacon symbols, links, and statistics use separate layers.
- In mixed projects, keep UWB and BL on their own beacon, link, and type-specific statistics layers in the same DWG/DXF.
- UWB symbol: circle with centered `UWB` text.
- Bluetooth symbol: circle with centered `BL` text.
- Use the shared preview renderer. In grid plans store a framed information summary in the drawing and preview: beacon type, included/excluded colors, region count, closed-perimeter count, total beacons, links, spacing limit, actual maximum link, node-degree range, and per-region beacon counts.
- Use Simplified Chinese for visible output text, preview annotations, counts, summaries, JSON/audit fields, and delivery notes. Internal documentation and code may remain in English. Preserve standard technical abbreviations (`UWB`, `BL`, DWG/DXF) and fixed layer identifiers.
- Deliver the result as layered DWG and/or DXF while preserving the original file.
