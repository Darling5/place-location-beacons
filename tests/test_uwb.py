"""Synthetic boundary cases. Never use project drawings or measured coordinates in CI."""

import json
import math
from pathlib import Path
import subprocess
import sys

import ezdxf
from PIL import Image
import pytest

from scripts.plan_uwb import plan, export_dxf
from scripts.uwb_geometry import samples, barriers, visible, installation
from scripts.render_preview import render, summary

EXAMPLE = Path(__file__).with_name("uwb_example.json")
ROOT = EXAMPLE.resolve().parents[1]


def site(i, x, y=0, z=2.5, **kwargs):
    return {
        "点号": str(i),
        "坐标_米": [x, y, z],
        "安装面": "非金属面",
        "露天": True,
        "设备高度_米": 0,
        **kwargs,
    }


def area(stations, mode="TOF", dim=0, **overrides):
    return {
        "楼层": "F",
        "名称": "X",
        "定位模式": mode,
        "定位维度": dim,
        "候选基站": stations,
        "检查点_米": [[0, 0, 2.5]],
        **overrides,
    }


def project(*zones):
    return {"操作": "复核", "楼梯": [], "楼层障碍": {"F": []}, "区域": list(zones)}


def verify(*args, **kwargs):
    return plan(project(area(*args, **kwargs)))["区域"][0]


def chain(n, step=40):
    return [site(i, i * step, 源同步基站=i == 0) for i in range(n)]


def test_example_and_output(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    out = plan(data)
    assert out["基站总数"] == 8 and len(out["待核"]) == 1
    a, b, c = out["区域"]
    assert a["排除候选"][0]["点号"] == "A4"
    assert [z["最少可视数"] for z in (a, b, c)] == [3, 2, 2]
    assert [len(z["同步链路"]) for z in (a, b, c)] == [0, 1, 2]
    view = out["分图预览"][0]
    assert view["连线"] == [[4, 5], [6, 7], [7, 8]]
    assert "Ch9" in str(summary([view]))
    render(Image.new("RGB", (1515, 500), "white"), [view], tmp_path / "a.png", tmp_path / "b.png")
    assert (tmp_path / "a.png").read_bytes() != (tmp_path / "b.png").read_bytes()
    cad = tmp_path / "plan.dxf"
    export_dxf(out, cad, "一层")
    doc = ezdxf.readfile(cad)
    assert doc.units == 6 and len(doc.modelspace().query("LINE")) == 3
    assert len(doc.modelspace().query("CIRCLE")) == 8
    with pytest.raises(ValueError, match="重复"):
        export_dxf(out, tmp_path / "again.dxf", "一层", cad)


def test_3d_limit():
    assert verify([site(1, 50)])["最少可视数"] == 1
    with pytest.raises(ValueError, match="检查点"):
        verify([site(1, 50, 0, 2.51)])
    with pytest.raises(ValueError, match="有效范围"):
        verify([site(1, 1)], 有效范围_米=50.01)
    with pytest.raises(ValueError, match="检查点"):
        verify([site(1, 10)], 有效范围_米=9)
    with pytest.raises(ValueError, match="检查点"):
        verify([site(1, 0)], "TOF", 1)


def test_blockers_are_height_clipped():
    p, q = (0, 0, 1), (10, 0, 3)
    wall = {"墙线_米": [[5, -1], [5, 1]], "顶高_米": 1.99}
    assert visible(p, q, barriers([wall]), 50)
    assert not visible(q, p, barriers([{**wall, "顶高_米": 2}]), 50)
    assert visible(p, q, barriers([{**wall, "底高_米": 2.1, "顶高_米": 4}]), 50)
    solid = {"轮廓_米": [[4, -1], [6, -1], [6, 1], [4, 1]]}
    assert not visible(p, q, barriers([solid]), 50)
    data = project(area([site(1, 5)]))
    data["楼层障碍"]["F"].append(solid)
    with pytest.raises(ValueError, match="障碍物"):
        plan(data)


def test_area_with_hole_path_and_boundary():
    probes = samples(
        {
            "轮廓_米": [[0, 0], [5, 0], [5, 5], [0, 5]],
            "孔洞_米": [[[2, 2], [3, 2], [3, 3], [2, 3]]],
            "卡片高度_米": 1,
            "路径_米": [[5, 5], [7, 5]],
            "检查点_米": [[8, 8, 2]],
        }
    )
    assert (2.5, 2.5, 1) not in probes
    assert {(0, 0, 1), (2, 2, 1), (6, 5, 1), (8, 8, 2)} <= set(probes)


def test_tof_angle_and_tdoa_aspect():
    def triple(h):
        return [site(1, -5), site(2, 5), site(3, 0, h)]

    cutoff = 5 / math.tan(math.radians(75))
    assert verify(triple(cutoff), "TOF", 2)["采样分组"][0]["几何依据"]["最大角_度"] == pytest.approx(150)
    for h in [0, cutoff - 0.01]:
        with pytest.raises(ValueError, match="几何"):
            verify(triple(h), "TOF", 2)
    assert verify(triple(2), "TDOA", 2)["采样分组"][0]["几何依据"]["长宽比"] == 5
    with pytest.raises(ValueError, match="几何"):
        verify(triple(1.99), "TDOA", 2)
    assert verify(triple(1.99), "TOF", 2)
    assert verify(triple(0) + [site(4, 0, 6)], "TOF", 2)["最少可视数"] == 4


def test_select_geometric_alternative_and_preference():
    data = project(area([site(1, -5), site(2, 0), site(3, 5), site(4, 0, 10, 安装面="金属支架")], dim=2))
    data["操作"] = "选址"
    stations = plan(data)["区域"][0]["基站"]
    assert {s["点号"] for s in stations} == {"1", "3", "4"}
    data["区域"][0]["定位维度"] = 0
    data["区域"][0]["候选基站"] = [site(1, 1, 安装面="细管道"), site(2, 2)]
    assert plan(data)["区域"][0]["基站"][0]["点号"] == "2"
    data["操作"] = "复核"
    assert plan(data)["基站总数"] == 2


def test_pairwise_sync_is_distinct_from_probe_visibility():
    pair = [site(1, -26), site(2, 26)]
    assert verify(pair, "TOF", 1)
    with pytest.raises(ValueError, match="同步"):
        verify(pair, "TDOA", 1)
    pair = [site(1, -25), site(2, 25)]
    data = project(area(pair, "TDOA", 1, 检查点_米=[[0, 10, 1]]))
    assert plan(data)["区域"][0]["同步链路"][0]["距离_米"] == 50
    data["楼层障碍"]["F"].append({"墙线_米": [[0, -1], [0, 1]]})
    with pytest.raises(ValueError, match="同步"):
        plan(data)
    data["区域"][0].update(定位模式="VTDOA", 信道="Ch9")
    with pytest.raises(ValueError, match="同步"):
        plan(data)


@pytest.mark.parametrize("channel,n", [("Ch2", 2), ("Ch9", 8)])
def test_hops(channel, n):
    z = verify(chain(n), "VTDOA", 信道=channel)
    assert [s["同步层级"] for s in z["基站"]] == list(range(n))
    with pytest.raises(ValueError, match="同步"):
        verify(chain(n + 1), "VTDOA", 信道=channel)


def test_ch9_capacity_and_source():
    assert len(verify(chain(50, 0.5), "VTDOA", 信道="Ch9")["基站"]) == 50
    with pytest.raises(ValueError, match="同步"):
        verify(chain(51, 0.5), "VTDOA", 信道="Ch9")
    sites = chain(2)
    sites[1]["源同步基站"] = True
    with pytest.raises(ValueError, match="同步"):
        verify(sites, "VTDOA", 信道="Ch9")
    with pytest.raises(ValueError, match="指定"):
        verify(sites, "VTDOA")


def test_ch2_capacity_includes_source():
    multi = [site(i, i, 源同步基站=i < 8) for i in range(16)]
    assert len(verify(multi, "VTDOA", 信道="Ch2")["基站"]) == 16
    assert verify(chain(9, 1), "VTDOA", 信道="Ch2")
    with pytest.raises(ValueError, match="同步"):
        verify(chain(10, 1), "VTDOA", 信道="Ch2")
    with pytest.raises(ValueError, match="同步"):
        verify(chain(17, 1), "VTDOA", 信道="Ch2")
    with pytest.raises(ValueError, match="同步"):
        verify([site(i, i, 源同步基站=True) for i in range(9)], "VTDOA", 信道="Ch2")


@pytest.mark.parametrize("face,arm,metal,top", [("金属柱", 0.3, True, 3.5), ("金属墙", 0.7, False, 3)])
def test_installation(face, arm, metal, top):
    s = site(1, 1, 安装面=face, 外伸_米=arm, 顶高_米=top, 金属顶=metal, 露天=False)
    assert not installation(s, "TOF", True).review
    for k, v in [("外伸_米", arm - 0.01), ("顶高_米", top - 0.01), ("设备高度_米", 2.5)]:
        with pytest.raises(ValueError):
            verify([{**s, k: v}])
    special = {**s, "设备高度_米": top, "到顶例外说明": "需现场复测"}
    assert verify([special])["待核"]
    with pytest.raises(ValueError):
        verify([special], "TDOA")


def test_floor_separation_and_changeover():
    a, b = area([site(1, 0)]), area([site(2, 0)], 名称="Y")
    with pytest.raises(ValueError, match="跨区"):
        plan(project(a, b))
    b["楼层"] = "G"
    end = {
        "楼梯口附近": True,
        "本层测点_米": [[0, 0, 1.5]],
        "异层测点_米": [[0, 0, 5]],
        "换层距离_米": 1,
        "邻层已核全": True,
    }
    data = project(a, b)
    data["楼梯"] = [{"下口": dict(end, 点号="1"), "上口": dict(end, 点号="2", 异层测点_米=[[0, 0, -2]])}]
    data["楼层障碍"]["G"] = []
    out = plan(data)
    assert not out["待核"] and all(z["基站"][0]["换层基站"] for z in out["区域"])
    data["楼梯"][0]["下口"]["异层测点_米"] = [[0, 0, 3.5]]
    with pytest.raises(ValueError, match="异层"):
        plan(data)
    b["候选基站"][0]["点号"] = "1"
    with pytest.raises(ValueError, match="重复"):
        plan(data)


def test_omissions_stay_pending():
    p = plan({"区域": [area([{"点号": "A", "坐标_米": [1, 0, 2.5]}])]})
    assert p["状态"] == "待核" and len(p["待核"]) >= 5


def test_cli_and_output_protection(tmp_path):
    config = tmp_path / "config.json"
    out = tmp_path / "out.json"
    item = {"信标类型": "UWB", "定位模式": "TDOA", "定位维度": 2, "区域": ["X"]}
    for limit, rc in [(50, 0), (51, 2)]:
        item["有效范围_米"] = limit
        config.write_text(json.dumps({"用户已确认": True, "部署模式": "单一", "分区方案": [item]}))
        assert (
            subprocess.run(
                [sys.executable, ROOT / "scripts/validate_project_config.py", "--config", config]
            ).returncode
            == rc
        )
    cmd = [
        sys.executable,
        ROOT / "scripts/plan_uwb.py",
        "--input",
        EXAMPLE,
        "--out",
        out,
        "--floor",
        "F",
        "--dxf",
        tmp_path / "x.dxf",
    ]
    assert subprocess.run(cmd).returncode == 2
    assert not out.exists() and not (tmp_path / "x.dxf").exists()


def test_fixed_vtdoa_parent_and_level_are_binding():
    sites = chain(3, 20)
    sites[2].update(上级点号="1", 同步层级=2)
    z = verify(sites, "VTDOA", 信道="Ch9")
    assert z["基站"][2]["上级点号"] == "1"
    for bad in ({"上级点号": "0"}, {"上级点号": "UNKNOWN"}, {"同步层级": 1}):
        with pytest.raises(ValueError, match="同步"):
            verify([sites[0], sites[1], {**sites[2], **bad}], "VTDOA", 信道="Ch9")


def test_mm_base_kept_and_scaled(tmp_path):
    base = tmp_path / "base.dxf"
    doc = ezdxf.new()
    doc.units = 4
    doc.modelspace().add_line((0, 0), (2000, 0))
    doc.saveas(base)
    original = base.read_bytes()
    out = plan(project(area([site(1, 2)])))
    cad = tmp_path / "out.dxf"
    export_dxf(out, cad, "F", base)
    assert original == base.read_bytes()
    model = ezdxf.readfile(cad).modelspace()
    assert model.query("CIRCLE")[0].dxf.center.x == 2000 and len(model.query("LINE")) == 1
    with pytest.raises(ValueError, match="单位"):
        export_dxf(out, cad, "F", base, unit=1)


def test_against_exhaustive_1d_baseline():
    # Independent enumeration on small instances includes infeasible TDOA pairs.
    from itertools import combinations
    from random import Random

    rng = Random(672)
    for mode in ("TOF", "TDOA"):
        for _ in range(15):
            xs = sorted(rng.sample(range(101), 7))
            probes = sorted(rng.sample(range(101), 4))
            expected = None
            for count in range(2, len(xs) + 1):
                for subset in combinations(xs, count):
                    if mode == "TDOA" and subset[-1] - subset[0] > 50:
                        continue
                    if all(sum(abs(x - p) <= 50 for x in subset) >= 2 for p in probes):
                        expected = count
                        break
                if expected:
                    break
            data = project(
                area([site(i, x) for i, x in enumerate(xs)], mode, 1, 检查点_米=[[p, 0, 2.5] for p in probes])
            )
            data["操作"] = "选址"
            if expected is None:
                with pytest.raises(ValueError, match="可视|同步"):
                    plan(data)
            else:
                assert plan(data)["基站总数"] == expected
