"""PB16. Read-only floor-transition review for BL survey input."""

import math
import re
import sys
from array import array

if __package__:
    from . import scope_kernel
    from .bluetooth import mounting_rank
else:
    import scope_kernel
    from bluetooth import mounting_rank

WASM = scope_kernel._WASM
_ROLES = (None, "下口", "上口", "中部")
_SITE_ERRORS = {
    1: "地图或楼层未核实",
    2: "同层同址点位重复",
    4: "涉及禁装点",
    8: "类别或上下口角色冲突",
    16: "无有效配对",
    32: "楼梯端点被重复引用",
    64: "楼层方向错误或非相邻层",
    128: "楼梯跨装置",
    256: "梯号不一致",
    512: "楼梯点号缺失",
    1024: "安装面和朝向待核",
    2048: "需上行和下行无遮挡、异层有遮挡的双向走测",
    4096: "待验证楼梯漏扫恢复",
    8192: "新增角色需人工确认",
    16384: "本点或关联梯口的无遮挡或异层遮挡走测未通过",
    32768: "本点或关联梯口没有合规安装面及朝向",
    65536: "漏扫恢复走测未通过",
}
_FLOOR_ERRORS = {
    1: "缺一层资料",
    2: "缺少中部备用点",
    4: "缺少有效下口",
    8: "缺少有效上口",
    16: "楼层顺序未核实",
}


def _messages(mask, lookup):
    return [v for k, v in lookup.items() if int(mask) & k]


def _ordinal(label):
    text = str(label).strip().upper()
    numeral = "一二三四五六七八九十"
    if text.removesuffix("层") in tuple(numeral):
        return numeral.index(text.removesuffix("层")) + 1
    match = re.fullmatch(r"(B|地下|-|F)?([1-9][0-9]{0,2})(层|F)?", text)
    if not match:
        return 0
    return int(match[2]) * (-1 if match[1] in ("B", "地下", "-") else 1)


def _quality(site):
    checks = ("上行无遮挡", "下行无遮挡", "异层有遮挡", "漏扫恢复")
    mask = sum(1 << i for i, k in enumerate(checks) if site.get(k) is True)
    if any(site.get(k) is False for k in checks[:3]):
        mask |= 32
    if site.get("漏扫恢复") is False:
        mask |= 128
    options = site.get("安装备选", [])
    unknown = False
    for opt in options:
        try:
            if type(opt.get("高度_厘米")) not in (float, int):
                continue
            if (
                opt.get("朝上") is False
                and "朝内" not in opt
                and 0 <= opt["高度_厘米"] <= 5
            ):
                unknown = True
                continue
            mounting_rank(
                opt["朝上"],
                opt["高度_厘米"],
                equipment=True,
                inward=opt.get("朝内", False),
            )
            return mask | 16
        except (ValueError, KeyError, TypeError):
            continue
    return mask | (64 if options and not unknown else 0)


def _kernel(packet, nf, ns, nl):
    """Use a fresh store, with no imports, shared memory or filesystem access."""
    import wasmtime

    with WASM.open("rb") as f:
        raw = f.read(1_048_577)
    if len(raw) > 1_048_576 or not raw.startswith(b"\x00asm"):
        raise RuntimeError("invalid kernel")
    engine, module = scope_kernel._compile(raw)
    with wasmtime.Store(engine) as store:
        store.set_limits(memory_size=4_194_304, instances=1, memories=1)
        store.set_fuel(150_000_000)
        api = wasmtime.Instance(store, module, []).exports(store)
        if api["scope_abi"](store) != scope_kernel._ABI:
            raise RuntimeError("wrong kernel ABI")
        start = api["input_addr"](store)
        mem = api["memory"]
        if sys.byteorder != "little":
            packet.byteswap()
        if packet:
            mem.write(store, packet.tobytes(), start)
        if api["levels_run"](store, nf, ns, nl) != 0:
            raise RuntimeError("invalid level packet")
        values = array("d")
        values.frombytes(mem.read(store, start, start + len(packet) * 8))
        if len(values) != len(packet):
            raise RuntimeError("incomplete response")
        if sys.byteorder != "little":
            values.byteswap()
        return values


def _identity(item):
    raw = str(item.get("楼层", "")).strip()
    return (str(item.get("装置", "")).strip(), _ordinal(raw) or raw)


def _kind(site):
    kind = site["类别"]
    if kind in ("道路", "路口"):
        return 0
    if kind == "楼梯":
        return 2
    if kind in ("出入口", "入口", "出口", "室内出口"):
        return 3
    return 1 if kind in ("室内", "装置", "装置区") else 4


def review(data, *, blocked=(), stair_ids=None):
    """Return candidate assignments. Never edit the input or enable a role.

    Existing BL survey keys are used unchanged. Optional blocked site IDs and
    physical stair IDs are local, explicitly supplied facts.
    """
    floors = data.get("装置楼层", [])
    sites = data.get("点位", [])
    links = data.get("楼梯", [])
    nf, ns, nl = len(floors), len(sites), len(links)
    if nf > 128 or ns > 2000 or nl > 512:
        raise ValueError("换层复核上限为 128 层、2000 点、512 个梯段，请按装置分组。")
    if any(not isinstance(p.get("点号"), str) for p in sites):
        raise ValueError("点号必须为字符串。")
    ids = [p["点号"] for p in sites]
    if len(set(ids)) != ns or any(not key.strip() for key in ids):
        raise ValueError("缺少点号或重复点号。")
    blocked = set(blocked)
    stair_ids = stair_ids or {}
    if (blocked | set(stair_ids)) - set(ids):
        raise ValueError("禁装点或梯号引用了未知点号。")
    packet = array("d")
    names, declared, flights = {}, {}, {}
    for n, floor in enumerate(floors, 1):
        asset, level = _identity(floor)
        if not asset or not level or (asset, level) in declared or asset == "全景":
            raise ValueError("装置或楼层为空、重复，或与全景冲突。")
        declared[asset, level] = n
        packet.extend(
            (names.setdefault(asset, len(names) + 1), _ordinal(floor["楼层"]), 0, 0)
        )
    by_id = {key: i for i, key in enumerate(ids)}
    layers = []
    for key, p in zip(ids, sites, strict=True):
        asset, level = _identity(p)
        kind = _kind(p)
        idx = declared.get((asset, level), nf + 1)
        if (
            not kind
            and not asset
            and p.get("楼层") is None
            and p.get("地图", "全景") == "全景"
        ):
            idx = 0
        layers.append(idx)
        role = p.get("换层")
        if role not in _ROLES:
            raise ValueError("未知换层角色。")
        coords = p["坐标_米"]
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            raise ValueError("点坐标必须是两个有限数值。")
        if any(
            type(v) not in (int, float) or not -1e7 <= v <= 1e7 or not math.isfinite(v)
            for v in coords
        ):
            raise ValueError("点位坐标超出可复核范围。")
        flight = stair_ids.get(key)
        if flight is not None and (not isinstance(flight, str) or not flight.strip()):
            raise ValueError("梯号不能为空。")
        code = flights.setdefault(flight, len(flights) + 1) if flight else 0
        packet.extend(
            (
                idx,
                kind,
                *(round(v, 6) for v in coords),
                _ROLES.index(role),
                int(key in blocked),
                _quality(p),
                code,
                0,
                0,
            )
        )
    for step in links:
        packet.extend(
            (by_id.get(str(step["下口"]), ns), by_id.get(str(step["上口"]), ns), 0)
        )
    try:
        out = _kernel(packet, nf, ns, nl)
    except Exception as error:
        raise RuntimeError(
            "换层复核组件缺失或版本不兼容，请保留原图并重试。"
        ) from error
    layers_out = []
    for i, f in enumerate(floors):
        offset = 4 * i
        layers_out.append(
            {
                "装置": f["装置"],
                "楼层": str(f["楼层"]),
                "出口数": int(out[offset + 3]),
                "待核": _messages(out[offset + 2], _FLOOR_ERRORS),
            }
        )
    records = []
    for i, (key, p) in enumerate(zip(ids, sites, strict=True)):
        offset = 4 * nf + 10 * i
        role = _ROLES[int(out[offset + 8])]
        errors = _messages(out[offset + 9], _SITE_ERRORS)
        rec = {"点号": key, "类别": p["类别"], "角色候选": role, "待核": errors}
        if layers[i] == 0:
            rec["地图"] = "全景"
        elif layers[i] <= nf and _kind(p) != 0:
            floor = floors[layers[i] - 1]
            rec.update({"装置": floor["装置"], "楼层": str(floor["楼层"])})
        records.append(rec)
    edges = []
    for i, link in enumerate(links):
        reasons = _messages(out[4 * nf + 10 * ns + 3 * i + 2], _SITE_ERRORS)
        paired = not reasons
        if paired:
            for role in ("下口", "上口"):
                rec = records[by_id[str(link[role])]]
                reasons.extend(f"{role} {issue}" for issue in rec["待核"])
        edges.append(
            {
                "下口": link["下口"],
                "上口": link["上口"],
                "配对候选": paired,
                "待核": reasons,
            }
        )
    return {
        "引擎": "rust-levels-v1",
        "分层": layers_out,
        "点位": records,
        "楼梯": edges,
        "自动启用": False,
        "自动计量": False,
    }
