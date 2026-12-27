"""Rust/Wasm adapter for local reflow of a single measured Bluetooth run."""

import math
import struct

if __package__:
    from . import scope_kernel
else:
    import scope_kernel


_WASM = scope_kernel._WASM
_INVALID = "请检查沿程米数、索引和禁装范围。"
_UNAVAILABLE = "Rust 局部重排组件不可用，请修复组件并重试。"


def _metres(v):
    if type(v) not in (int, float) or not -1e7 <= v <= 1e7:
        raise ValueError(_INVALID)
    return v


def _indices(seq, n):
    if not isinstance(seq, (list, tuple, set, frozenset)) or len(seq) > n:
        raise ValueError(_INVALID)
    if any(type(i) is not int or not 0 <= i < n for i in seq):
        raise ValueError(_INVALID)
    return set(seq)


def _run(data, n, q):
    with scope_kernel._instance(_WASM, 300_000_000) as (store, api):
        mem = api["memory"]
        start = api["input_addr"](store)
        mem.write(store, struct.pack(f"<{len(data)}d", *data), start)
        size = api["field_run"](store, n, q)
        if size == -1:
            return False
        if size == 0:
            return None
        if not 3 <= size <= min(n + 2, 67):
            raise RuntimeError(_UNAVAILABLE)
        raw = mem.read(store, start, start + 8 * (size + 2))
        i, j, *result = struct.unpack(f"<{size + 2}d", raw)
        if not (
            i.is_integer()
            and j.is_integer()
            and 0 <= i < j < n
            and size in (j - i + 1, j - i + (2 if data[0] >= 10 else 3))
            and all(math.isfinite(s) for s in result)
            and result[0] == data[2 + 3 * int(i)]
            and result[-1] == data[2 + 3 * int(j)]
        ):
            raise RuntimeError(_UNAVAILABLE)
        return {"start": int(i), "end": int(j), "distances": result}


def reflow_run(distances, *, width, fixed, blocked, intervals, edge_distance=None):
    """Return an inclusive anchor-to-anchor replacement or None.

    Use increasing along-road metre values on ONE wide-road side or a complete
    alternating narrow-road run. Fixed and blocked are zero-based index sets.
    Intervals are closed [side, lo, hi] exclusions. Side 0 contains the first
    site, side 1 is the opposite curb. Endpoints are always fixed.
    """
    if (
        not isinstance(distances, (tuple, list))
        or not 3 <= len(distances) <= 5000
        or not isinstance(intervals, (tuple, list))
        or len(intervals) > 128
    ):
        raise ValueError(_INVALID)
    n = len(distances)
    fixed, blocked = _indices(fixed, n), _indices(blocked, n)
    edge_distance = width if edge_distance is None else edge_distance
    data = [_metres(width), _metres(edge_distance)]
    if min(data) <= 0:
        raise ValueError(_INVALID)
    for i, value in enumerate(distances):
        data.extend((_metres(value), int(i in fixed), int(i in blocked)))
        if i and value <= distances[i - 1]:
            raise ValueError(_INVALID)
    for item in intervals:
        if not isinstance(item, (tuple, list)) or len(item) != 3:
            raise ValueError(_INVALID)
        side, lo, hi = item
        if type(side) is not int or side not in (0, 1) or _metres(lo) > _metres(hi):
            raise ValueError(_INVALID)
        data.extend((side, lo, hi))
    try:
        result = _run(data, n, len(intervals))
    except Exception as exc:
        raise RuntimeError(_UNAVAILABLE) from exc
    if result is False:
        raise ValueError(_INVALID)
    return result
