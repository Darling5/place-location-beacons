# Intake and local-only processing

## Mandatory first confirmation

Before reading, measuring, planning, or counting a new project, obtain explicit user confirmation of:

1. Deployment mode: a single technology for the whole project, or a zone mapping that can use both technologies.
2. Exact beacon ownership for every color, room, or polygon. Each room or continuous zone must have exactly one owner.
3. Maximum spacing for every active technology. Present 30 m for UWB and 7 m for Bluetooth only as common values, never as silently accepted defaults.

If the first request already states all assignments and spacing values, repeat them back and ask the user to confirm before calculation. Do not generate a provisional count while waiting.

Ask about selected and excluded regions when they are not already unambiguous. A valid special case is blue low-risk areas=`BL` and all other selected risk colors=`UWB`; never deploy both beacon types in one room.

## DWG/DXF-only intake

When no risk-color PDF, image, or marked deployment reference is available, stop and ask:

1. Which rooms require deployment, and whether each uses UWB, BL, or no beacon.
2. Which equipment areas require deployment, and whether each uses UWB, BL, or no beacon.
3. Which open areas require deployment, and whether each uses UWB, BL, or no beacon.
4. Whether toilets, offices, roads, warehouses, tanks, or other named areas must be excluded.
5. Whether the user will annotate closed boundaries or explicitly authorizes local automatic interpretation.

Recommend manual annotation using [manual-zone-annotation.md](manual-zone-annotation.md). Explain that local automatic interpretation of an unmarked CAD plan commonly takes about two hours and still needs manual review. Do not begin that long process until the user chooses it.

## Drawing scale gate

Determine scale locally from reliable evidence in this order:

1. CAD units plus trustworthy dimensions.
2. At least two known lengths in different parts of the drawing, such as roads marked 6 m and 7 m.
3. PDF-to-CAD registration supported by at least six spatially distributed inliers from four distinct labels.

Treat `INSUNITS=0`, inconsistent dimensions, weak registration, or a large visual mismatch as unresolved scale. Ask the user to confirm the relation between one CAD unit and metres before planning. Never infer a unit solely from coordinate magnitude or drawing extents.

After registration, perform a visual sanity check against a known dimension. A reported 30 m interval that visually spans several 6–7 m roads is a blocking failure even when numeric validation passes.

## Confidentiality and local-only rule

- Process every DWG, DXF, PDF, image, preview, JSON file, and audit result on the local machine.
- Never upload project files or derived images to websites, cloud drives, online converters, external APIs, remote MCP servers, or hosted notebooks.
- Do not browse for, quote, or transmit drawing contents. Internet access may be used only for generic public documentation when the user separately permits it; never attach project artifacts.
- Keep temporary exports local and remove them from the release package.

## Local capability fallback

Run `scripts/preflight_local.py` before opening project files.

When DWG support is available locally, prefer AutoCAD Core Console, AutoCAD, GstarCAD, ZWCAD, or an already-installed offline ODA converter.

When no local DWG reader is available:

1. Do not use an online DWG converter.
2. Ask the user to export the DWG to ASCII DXF locally on an approved internal workstation.
3. Continue locally from DXF when a local DXF parser or CAD program is available.
4. If only a PDF remains, ask the user to confirm scale and produce only a preview and quantity estimate. Clearly state that CAD-coordinate writing and layered DWG delivery are not complete.
5. If neither CAD geometry nor reliable scale is available, stop and request the missing local export or scale confirmation.

## Approval boundary

Deliver the preview and statistics for user review before writing beacon entities into a DWG/DXF. Do not package the final CAD result until the user accepts the deployment regions, scale, beacon mode, spacing, and preview.
