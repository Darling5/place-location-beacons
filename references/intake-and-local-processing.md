# Intake and local-only processing

## Mandatory first confirmation

Before planning a new project, resolve the following from the request and any existing confirmations. Counting existing symbols or restyling a plan requires no new deployment parameters.

1. Deployment mode: a single technology for the whole project, or a zone mapping that can use both technologies.
2. Exact beacon ownership for every color, room, or polygon. Each room or continuous zone must have exactly one owner.
3. Resolve [UWB mode, dimension, channel and survey inputs](uwb.md) where applicable. Apply the [BL default of 8–10 m](bluetooth.md) unless explicitly overridden.

Ask only for missing inputs. Report unverified floor layouts and site conditions as pending checks.

Ask about selected and excluded regions when they are not already unambiguous. A valid special case is blue low-risk areas=`BL` and all other selected risk colors=`UWB`; never deploy both beacon types in one room.

## DWG/DXF-only intake

When no risk-color PDF, image, or marked deployment reference is available, resolve any missing items:

1. Which rooms require deployment, and whether each uses UWB, BL, or no beacon.
2. Which equipment areas require deployment, and whether each uses UWB, BL, or no beacon.
3. Which open areas require deployment, and whether each uses UWB, BL, or no beacon.
4. Whether toilets, offices, roads, warehouses, tanks, or other named areas must be excluded.
5. Whether the user will annotate closed boundaries or explicitly authorizes local automatic interpretation.

Recommend manual annotation using [manual-zone-annotation.md](manual-zone-annotation.md). Explain that local automatic interpretation of an unmarked CAD plan commonly takes about two hours and still needs manual review. Do not begin that long process until the user chooses it.

## Image-only intake

For JPG, PNG and PDF, first run [per-page local calibration](images.md). Read the scale decision before asking for a length. Estimates can support provisional previews only. Never use them to declare CAD coordinates.

## CAD scale gate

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
4. For an image or PDF, run local calibration and request a known span only if needed for a provisional preview. Clearly state that CAD-coordinate writing and layered DWG delivery are not complete.
5. If neither CAD geometry nor reliable scale is available, stop and request the missing local export or scale confirmation.

## Approval boundary

Deliver the preview and statistics for user review before writing beacon entities into a DWG/DXF. Do not package the final CAD result until the user accepts the deployment regions, scale, beacon mode, spacing, and preview.
