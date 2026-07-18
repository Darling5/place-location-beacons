# Manual deployment-zone annotation

Use this convention when the user supplies only DWG/DXF or when automatic region recognition is uncertain.

## Recommended CAD layers

- `LOC_ZONE_UWB`: closed polylines for UWB rooms or zones.
- `LOC_ZONE_BL`: closed polylines for Bluetooth rooms or zones.
- `LOC_ZONE_EXCLUDE`: closed polylines for toilets and other excluded areas.
- `LOC_ZONE_NOTE`: text describing room, equipment area, open area, or special requirements.

## Annotation requirements

1. Draw one closed polyline per room or continuous zone.
2. Place each polyline entirely on exactly one ownership layer: UWB, BL, or exclusion.
3. Do not overlap UWB and BL polygons. Split a shared boundary into separate non-overlapping polygons.
4. Include narrow appendages, recesses, corners, and required equipment footprints inside the polygon.
5. Draw holes or exclusion polygons for toilets, large blockers, or areas that must remain beacon-free.
6. Add a nearby note for ambiguous zones, for example `设备区-UWB`, `空旷区-BL`, or `卫生间-排除`.
7. Preserve real CAD coordinates and drawing scale. Do not annotate a screenshot when layered DWG/DXF delivery is required.

## User-facing recommendation

Tell the user that manual closed boundaries are normally faster and more reliable. Purely local automatic interpretation of an unmarked industrial CAD plan commonly takes about two hours and still requires review of rooms, equipment boundaries, walls, and open areas.

## Validation

- Every deployment polygon is closed.
- No UWB/BL polygons overlap.
- Every selected zone has one beacon type and one confirmed spacing.
- Exclusion polygons override deployment polygons.
- The final preview matches the user's annotations before CAD writing begins.
