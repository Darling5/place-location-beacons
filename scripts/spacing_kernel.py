"""S14. Distances, colors and barrier screening for ordered pairs in the Rust kernel."""

import math
import sys
from array import array

if __package__:
    from . import scope_kernel
else:
    import scope_kernel


def measure(pairs, pixels_per_meter, *, walls=(), buildings=(), regions=()):
    """All coordinates share one image frame. Return None for each masked pair."""
    if (
        type(pixels_per_meter) not in (int, float)
        or not math.isfinite(pixels_per_meter)
        or pixels_per_meter <= 0
    ):
        raise ValueError("需已标定的图纸比例")
    if not isinstance(pairs, (list, tuple)) or len(pairs) > 8192:
        raise ValueError("相邻线过多，请分区核对")
    if not pairs:
        return []
    packet = array("d", [pixels_per_meter])
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("相邻线必须包含两个点")
        packet.extend(scope_kernel._pairs(pair))
    count = vertices = 0

    def add(mode, coords):
        nonlocal count, vertices
        if not isinstance(coords, (list, tuple)) or not 2 <= len(coords) <= 4097:
            raise ValueError("障碍轮廓无效")
        count += 1
        vertices += len(coords)
        if count > 4096 or vertices > 16384 or vertices * len(pairs) > 8_000_000:
            raise ValueError("间距图层超出处理上限，请分区核对")
        packet.extend((mode, len(coords)))
        packet.extend(scope_kernel._pairs(coords))

    for wall in walls:
        add(0, wall)
    for outline in buildings:
        add(3, outline)
    for region in regions:
        if not isinstance(region, dict) or region.get("mode") not in (
            "exclude",
            "include",
        ):
            raise ValueError("间距范围类型无效")
        add(1 if region["mode"] == "exclude" else 2, region.get("polygon"))
    n = len(pairs)
    if sys.byteorder != "little":
        packet.byteswap()
    try:
        with scope_kernel._instance(scope_kernel._WASM, 1_500_000_000) as (store, api):
            base = api["input_addr"](store)
            mem = api["memory"]
            mem.write(store, packet.tobytes(), base)
            status = api["spacing_run"](store, n, len(packet))
            values = array("d")
            values.frombytes(mem.read(store, base + 8, base + 8 + 32 * n))
    except Exception as exc:
        raise RuntimeError("间距组件不可用或工作量过大") from exc
    if status:
        raise ValueError("间距输入无效，需核实坐标、比例和范围")
    if sys.byteorder != "little":
        values.byteswap()
    if len(values) != 4 * n:
        raise RuntimeError("间距组件返回长度无效")
    output = []
    for i in range(0, len(values), 4):
        meters, red, green, blue = values[i : i + 4]
        if meters == -1:
            output.append(None)
            continue
        rgb = (red, green, blue)
        if (
            not math.isfinite(meters)
            or meters <= 0
            or not all(t.is_integer() and 0 <= t <= 255 for t in rgb)
        ):
            raise RuntimeError("间距组件结果无效")
        output.append(
            {"meters": meters, "color": "#" + "".join(f"{int(t):02X}" for t in rgb)}
        )
    return output
