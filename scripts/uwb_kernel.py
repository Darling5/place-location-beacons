"""PB19. Checked native UWB visibility and reuse of the selected-station matrix."""

import logging

import numpy as np

if __package__:
    from . import scope_kernel
else:
    import scope_kernel

_WASM = scope_kernel._WASM
_LOG = logging.getLogger(__name__)


def packet(by_height):
    data = []
    edges = 0
    for (base, top), shapes in by_height.items():
        for shape in shapes:
            if shape.geom_type == "Polygon" and not shape.interiors:
                poly, line = 1, shape.exterior
            elif shape.geom_type == "LineString":
                poly, line = 0, shape
            else:
                return None
            n = len(line.coords)
            edges += n - 1
            if edges > 4096 or line.has_z:
                return None
            data.extend((poly, base, top, n))
            data.extend(np.asarray(line.coords).ravel())
    return np.asarray(data, dtype="<f8").tobytes()


def _run(pairs, packet, limit):
    n = len(pairs)
    if not 1 <= n <= 4096:
        return None
    rays = np.asarray(pairs, dtype="<f8")
    if rays.shape != (n, 2, 3):
        return None
    blob = np.asarray(limit, dtype="<f8").tobytes() + rays.tobytes() + packet
    with scope_kernel._instance(_WASM, 500_000_000) as (store, api):
        memory = api["memory"]
        memory.write(store, blob, api["input_addr"](store))
        if api["rays_run"](store, n, len(blob) // 8) != 0:
            return None
        start = api["result_addr"](store)
        result = np.frombuffer(memory.read(store, start, start + n), dtype=np.uint8)
        if result.size != n or np.any(result > 1):
            raise RuntimeError
        return result.astype(bool)


def checked(pairs, packet, limit, reference, report):
    """Return the authoritative batch on any difference, missing or oversized kernel."""
    report["视线数"] += len(pairs)
    try:
        trial = _run(pairs, packet, limit) if packet is not None else None
    except Exception:  # noqa: BLE001 - optional Wasmtime traps keep the reference result
        reason = "组件不可用或运行超限"
    else:
        reason = "超出支持范围"
        if trial is not None:
            differences = int(np.count_nonzero(trial != reference))
            report["一致数"] += len(pairs) - differences
            if not differences:
                return trial
            report["差异数"] += differences
            reason = "结果不一致"
            _LOG.warning("UWB 视线复核发现 %d 条差异，整批使用参考结果", differences)
    report["回退批次"] += 1
    if reason not in report["回退原因"]:
        report["回退原因"].append(reason)
    return reference
