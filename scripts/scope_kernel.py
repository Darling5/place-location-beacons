"""Scope API v1. Batched calls into the same Rust kernel for all hosts."""

import atexit
import math
import struct
import sys
from array import array
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

_WASM = Path(__file__).with_suffix(".wasm")
_ABI = 1
_STATUS = ("keep", "outside", "excluded")
_INVALID = "选区无效，请检查顶点、重叠边、自交和范围大小。"
_UNAVAILABLE = "Rust 选区组件不可用或版本不符，请修复组件后重试。源码版请先在引擎目录运行 python native/build.py。"


def _pairs(values):
    for pair in values:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("点坐标必须是两个有限数值。")
        for v in pair:
            if type(v) not in (float, int) or not (
                -1e7 <= v <= 1e7 and math.isfinite(v)
            ):
                raise ValueError("坐标超出范围或不是有限数值。")
            yield v


def _encode(points, regions):
    if not isinstance(points, (tuple, list)) or len(points) > 50_000:
        raise ValueError("最多支持 50000 个候选点。")
    if not isinstance(regions, (tuple, list)) or len(regions) > 64:
        raise ValueError("最多支持 64 个选区。")
    data = array("d", _pairs(points))
    size = 0
    for region in regions:
        if not isinstance(region, dict) or region.get("mode") not in (
            "include",
            "exclude",
        ):
            raise ValueError("请选择只算或忽略模式。")
        poly = region.get("polygon")
        if not isinstance(poly, (tuple, list)) or not 3 <= len(poly) <= 257:
            raise ValueError("每个选区需 3 至 256 个顶点。")
        size += len(poly)
        if size > 1024 + len(regions):
            raise ValueError("选区总顶点数超过 1024。")
        data.extend((int(region["mode"] == "exclude"), len(poly)))
        data.extend(_pairs(poly))
    return data


@lru_cache(maxsize=1)
def _compile(wasm):
    import wasmtime

    config = wasmtime.Config()
    config.consume_fuel = True
    config.wasm_threads = False
    engine = wasmtime.Engine(config)
    module = wasmtime.Module(engine, wasm)
    if module.imports:
        raise RuntimeError(_UNAVAILABLE)
    return engine, module


# Release the cached native handles while the Wasmtime FFI is still alive.
atexit.register(_compile.cache_clear)


@contextmanager
def _instance(path, fuel):
    import wasmtime

    # Check the packaged artifact even after a previous successful call.
    with path.open("rb") as f:
        wasm = f.read(1_048_577)
    if len(wasm) > 1_048_576 or not wasm.startswith(b"\x00asm"):
        raise RuntimeError(_UNAVAILABLE)
    engine, module = _compile(wasm)
    # Immutable compiled module only. Fresh memory and instruction allowance per call.
    with wasmtime.Store(engine) as store:
        store.set_limits(memory_size=4_194_304, instances=1, memories=1)
        store.set_fuel(fuel)
        api = wasmtime.Instance(store, module, []).exports(store)
        if api["scope_abi"](store) != _ABI:
            raise RuntimeError(_UNAVAILABLE)
        yield store, api


def _run(data, n, count=None, *, junction=None):
    with _instance(_WASM, 1_500_000_000) as (store, api):
        memory = api["memory"]
        if data:
            if sys.byteorder != "little":
                data.byteswap()
            memory.write(store, data.tobytes(), api["input_addr"](store))
        if junction is not None:
            start = api["input_addr"](store)
            if junction == "split":
                arms = api["junction_split"](store)
                if arms == 0:
                    return None
                if arms not in (3, 4):
                    raise RuntimeError(_UNAVAILABLE)
                blob = memory.read(store, start, start + 64 * (1 + arms))
                corners = list(struct.iter_unpack("<2d", blob[:64]))
                frames = list(struct.iter_unpack("<8d", blob[64:]))
                if len(frames) != arms or len(corners) != 4:
                    raise RuntimeError(_UNAVAILABLE)
                return corners, frames
            if api["junction_place"](store, n, int(count)) != 0:
                raise RuntimeError(_UNAVAILABLE)
            blob = memory.read(store, start + 32, start + 32 + 16 * n)
            coords = list(struct.iter_unpack("<2d", blob))
            if len(coords) != n:
                raise RuntimeError(_UNAVAILABLE)
            return coords
        if count is None:
            if api["edges_run"](store, n) != 0:
                raise RuntimeError(_UNAVAILABLE)
            start = api["input_addr"](store)
            raw = memory.read(store, start, start + 64 * n)
            if len(raw) != n * 64:
                raise RuntimeError(_UNAVAILABLE)
            return [
                {"center": [[x1, y1], [x2, y2]], "width": width} if width else None
                for x1, y1, x2, y2, width in struct.iter_unpack("<5d24x", raw)
            ]
        code = api["scope_run"](store, n, count, len(data))
        if code == -1:
            return None
        start = api["result_addr"](store)
        result = memory.read(store, start, start + n)
        if code != 0 or len(result) != n or any(i >= len(_STATUS) for i in result):
            raise RuntimeError(_UNAVAILABLE)
        return [_STATUS[i] for i in result]


def classify(points, regions):
    """Return keep/outside/excluded for XY pairs, in order. Exclusion wins ties.

    Each region is {"mode": "include" or "exclude", "polygon": [[x, y], ...]}.
    Boundaries count, including an optional closing vertex. Invalid or over-budget
    input raises ValueError. A missing/incompatible kernel raises RuntimeError.
    The caller must never retry a failed selection as an unrestricted operation.
    """
    data = _encode(points, regions)
    try:
        result = _run(data, len(points), len(regions))
    except Exception as exc:
        raise RuntimeError(_UNAVAILABLE) from exc
    if result is None:
        raise ValueError(_INVALID)
    return result


def check_edges(pairs):
    """Check preselected straight edge pairs in metres, retaining the first direction.

    [[a,b,c,d], ...], where each point is [x,y], yields one center/width
    mapping or None per pair. This does not select candidates or certify roads.
    """
    if not isinstance(pairs, (list, tuple)) or len(pairs) > 10_000:
        raise ValueError("最多支持 10000 对路缘。")
    data = array("d")
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 4:
            raise ValueError("每对路缘需要四个端点。")
        data.extend(_pairs(pair))
    try:
        return _run(data, len(pairs))
    except Exception as exc:
        raise RuntimeError(_UNAVAILABLE) from exc


def junction_split(rows):
    if len(rows) != 2:
        return None
    data = array("d")
    for row in rows:
        pair, width = row["坐标"], row["净宽"]
        if len(pair) != 2 or type(width) not in (int, float) or not 2.4 <= width <= 35:
            return None
        data.extend(_pairs(pair))
        data.append(width)
    try:
        return _run(data, 2, junction="split")
    except Exception as exc:
        raise RuntimeError(_UNAVAILABLE) from exc


def junction_place(frame, points, *, mirror=False):
    if len(points) > 10_000:
        raise ValueError("路口单臂候选数量过多。")
    data = array("d", frame[2:6])
    data.extend(_pairs(points))
    try:
        return _run(data, len(points), mirror, junction="place")
    except Exception as exc:
        raise RuntimeError(_UNAVAILABLE) from exc
