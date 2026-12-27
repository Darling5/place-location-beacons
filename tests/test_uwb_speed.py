"""S10. Verify PB19 compact dual execution against the old batch and scalar paths."""

import json
import random
from pathlib import Path

import numpy as np
import pytest
import shapely
from test_uwb_kernel import scene

from scripts import plan_uwb
from scripts import uwb_geometry as g
from scripts import uwb_kernel as k


def groups(objects):
    by_height = {}
    for shape, base, top in objects:
        by_height.setdefault((base, top), []).append(shape)
    return by_height


def matrix(probes, sites, objects, *, check=True, size=4096):
    report = {} if check else None
    out = list(
        g.visibility_groups(
            iter(probes), sites, objects, 50, report=report, batch_size=size
        )
    )
    return out, report


@pytest.mark.parametrize("local,total", [(False, 1451), (True, 607)])
def test_replay_original_1608_with_all_gates(local, total, monkeypatch):
    probes, sites, objects = scene(local)
    heights = groups(objects)
    reference, _ = matrix(probes, sites, objects, check=False)
    assert sum(map(len, reference)) == total
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "0")
    assert k.compact(heights) is None
    old, before = matrix(probes, sites, objects)
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    data, walls = k.compact(heights)
    assert data == k.packet(heights)
    assert len(next(iter(walls.values()))) == 1
    result, after = matrix(probes, sites, objects)
    assert result == old == reference
    assert before == after and after["一致数"] == 1608


def test_multiple_height_groups_clipping_order_and_closed_touches(monkeypatch):
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    # Duplicate, crossing and reversed lines must remain separate in the packet.
    walls = (
        [{"墙线_米": [[i, -3], [i, 3]], "底高_米": 1, "顶高_米": 3} for i in range(8)]
        + [
            {"墙线_米": [[0, 3], [0, -3]], "底高_米": 1, "顶高_米": 3},
            {"墙线_米": [[-1, 0], [8, 0]], "底高_米": 1, "顶高_米": 3},
        ]
        + [
            {"墙线_米": [[-i, 1], [-i, 2]], "底高_米": -1, "顶高_米": 1}
            for i in range(1, 13)
        ]
        + [{"墙线_米": [[11, 8], [12, 8]]}]
    )
    objects = g.barriers(walls)
    packet, reference = k.compact(groups(objects))
    assert len(reference) == 3 and packet == k.packet(groups(objects))
    rng = random.Random(9138)

    def xyz():
        return tuple(rng.randint(-12, 12) for _ in range(3))

    probes = [(-1, 3, 1), (0, 0, -1), (0, -5, 1)] + [xyz() for _ in range(107)]
    sites = [(1, 3, 1), (0, 0, 4), (0, 5, 1)] + [xyz() for _ in range(46)]
    scalar = [
        tuple(i for i, q in enumerate(sites) if g.visible(p, q, objects, 50))
        for p in probes
    ]
    assert matrix(probes, sites, objects, check=False)[0] == scalar
    for size in (173, 4096):
        actual, report = matrix(probes, sites, objects, size=size)
        assert actual == scalar
        assert report["一致数"] == len(probes) * len(sites)


@pytest.mark.parametrize("failure", ["missing", "native", "reference", "limited"])
def test_compact_failure_recomputes_independent_batch(monkeypatch, tmp_path, failure):
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    probes, sites, objects = scene(True)
    original = g._visible_batch
    calls = []

    def watch(*args, **kwargs):
        calls.append("rays" in kwargs)
        out = original(*args, **kwargs)
        if failure == "reference" and calls[-1]:
            out[0] = not out[0]
        return out

    expected = matrix(probes, sites, objects, check=False)[0]
    monkeypatch.setattr(g, "_visible_batch", watch)
    if failure == "missing":
        monkeypatch.setattr(k, "_WASM", tmp_path / "none.wasm")
    elif failure == "native":
        monkeypatch.setattr(k, "_run", lambda rays, *_: np.zeros(len(rays), dtype=bool))
    elif failure == "limited":
        monkeypatch.setattr(k, "_run", lambda *_: None)
    out, report = matrix(probes, sites, objects)
    assert out == expected and calls == [True, False]
    assert report["回退批次"] == 1
    assert report["差异数"] == {"reference": 1, "native": 607}.get(failure, 0)


def test_complex_walls_do_not_enter_compact_mode(monkeypatch):
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    _, _, objects = scene(False)
    for shape in (
        shapely.LineString([[0, 0], [1, 1], [0, 1]]),
        shapely.LineString([[0, 0, 1], [1, 1, 1]]),
        shapely.box(0, 0, 1, 1),
    ):
        assert k.compact(groups([*objects, (shape, 0, 2)])) is None
    assert k.compact(groups(objects * 64)) is None


def test_known_oversized_batch_uses_only_original_reference(monkeypatch):
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    probes, sites, objects = scene(False)
    expected = matrix(probes, sites, objects, check=False)[0]
    monkeypatch.setattr(g, "_verified_batch", lambda *_: pytest.fail("not bounded"))
    out, report = matrix(probes, sites, objects * 11)
    assert out == expected and report["回退原因"] == ["超出支持范围"]


def test_stress_12864_rays_preserve_rows(monkeypatch):
    monkeypatch.setenv("BEACON_UWB_ACCELERATE", "1")
    probes, sites, objects = scene(True)
    stations = [(x, y, z + dz / 10) for dz in range(8) for x, y, z in sites]
    expected = matrix(probes, stations, objects, check=False)[0]
    rows, report = matrix(probes, stations, objects)
    assert rows == expected and report["一致数"] == 12864
    assert report["回退批次"] == 0


def test_all_modes_station_order_synchronization_and_each_loss(monkeypatch):
    case = json.loads(
        Path(__file__).with_name("uwb_example.json").read_text(encoding="utf8")
    )
    case["楼层障碍"]["一层"].extend(
        {"墙线_米": [[x, 20], [x, 50]], "顶高_米": 4} for x in range(190, 220)
    )
    expected = plan_uwb.plan(case)
    for zone in case["区域"]:
        zone["视线内核复核"] = True
    for flag in ("0", "1"):
        monkeypatch.setenv("BEACON_UWB_ACCELERATE", flag)
        result = plan_uwb.plan(case)
        for zone in result["区域"]:
            report = zone.pop("视线复核")
            assert report["视线数"] == report["一致数"] > 0
            assert len(zone["单站失效几何复核"]) == len(zone["基站"])
        assert result == expected
