"""Replay two synthetic 1,608-ray matrices. Each timed call includes its own packing."""

import json
import statistics
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import test_uwb_kernel

from scripts import uwb_geometry, uwb_kernel


def benchmark(local):
    probes, sites, objects = test_uwb_kernel.scene(local)
    pairs = [(p, q) for p in probes for q in sites]
    by_height = {}
    for shape, base, top in objects:
        by_height.setdefault((base, top), []).append(shape)
    scalar = [uwb_geometry.visible(p, q, objects, 50) for p, q in pairs]
    if len(scalar) != 1608 or sum(scalar) != (607 if local else 1451):
        raise RuntimeError("unexpected reference matrix")

    def batch():
        return uwb_geometry._visible_batch(pairs, by_height, 50)

    def native():
        return uwb_kernel._run(pairs, uwb_kernel.packet(by_height), 50)

    def checked():
        report = {"视线数": 0, "一致数": 0, "差异数": 0, "回退批次": 0, "回退原因": []}
        values = uwb_kernel.checked(
            pairs, uwb_kernel.packet(by_height), 50, batch(), report
        )
        if report["一致数"] != len(scalar):
            raise RuntimeError(report)
        return values

    def accelerated():
        report = {"视线数": 0, "一致数": 0, "差异数": 0, "回退批次": 0, "回退原因": []}
        compact = uwb_kernel.compact(by_height)
        if compact is None:
            raise RuntimeError("Set BEACON_UWB_ACCELERATE=1 for this benchmark")
        values = uwb_geometry._verified_batch(
            pairs, by_height, 50, compact, report, uwb_kernel
        )
        if report["一致数"] != len(scalar):
            raise RuntimeError(report)
        return values

    methods = [batch, native, checked, accelerated]
    runs = {op.__name__: [] for op in methods}
    for i in range(31):
        methods.append(methods.pop(0))
        for op in methods:
            start = perf_counter()
            values = op()
            elapsed = (perf_counter() - start) * 1000
            if values is None or values.tolist() != scalar:
                raise RuntimeError("visibility discrepancy")
            if i:
                runs[op.__name__].append(elapsed)
    return {
        k: {"p50_ms": round(statistics.median(t), 3), "p95_ms": round(sorted(t)[28], 3)}
        for k, t in runs.items()
    }


if __name__ == "__main__":
    print(json.dumps({"far": benchmark(False), "local": benchmark(True)}, indent=2))
