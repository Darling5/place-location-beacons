"""Read existing CAD evidence. Do not infer units, room ownership or installation from symbol density."""

import re
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import ezdxf
from ezdxf import bbox, recover
from ezdxf.math import Matrix44
from scipy.spatial import cKDTree

BLOCKS = {"信标": "信标", "蓝牙信标": "BL", "BL": "BL", "BLE": "BL", "UWB": "UWB", "UWB基站": "UWB"}
LAYERS = {"LOC_BL_BEACON": "BL", "LOC_UWB_BEACON": "UWB"}
LEGENDS = {"图例", "LEGEND", "LOC_LEGEND"}
LABELS = {"蓝牙信标": "BL", "UWB基站": "UWB"}


def _legacy_gb_header(path):
    """Find an explicit GB2312 value in the first text HEADER, never in drawing data.

    ezdxf 1.4.5 maps ANSI_936 to gbk but defaults the GB2312 alias to cp1252.
    AC1021 and newer use UTF-8 even when they still carry this same alias.
    """

    def tags(stream):
        while True:
            code = stream.readline(64).strip()
            if not code.isdigit():  # Includes binary DXF, handled by ezdxf.
                return
            start = stream.tell()
            line = stream.readline(65536)
            if not line.endswith(b"\n"):
                return
            if code != b"999":  # DXF comment
                yield code, line.strip(), start, stream.tell()

    with path.open("rb") as stream:
        pairs = tags(stream)
        if next(pairs, ())[:2] != (b"0", b"SECTION"):
            return None
        if next(pairs, ())[:2] != (b"2", b"HEADER"):
            return None
        versions, pages = [], []
        previous = None
        for code, value, start, end in pairs:
            if code == b"0":
                break
            if previous == b"$ACADVER":
                versions.append(value if code == b"1" else b"")
            elif previous == b"$DWGCODEPAGE":
                pages.append((code, value.upper(), start, end))
            previous = value if code == b"9" else None
        else:
            value = None

    if not any(page[1] == b"GB2312" for page in pages):
        return None
    if len(versions) != 1 or not re.fullmatch(rb"AC\d{4}", versions[0]):
        raise ValueError(
            "DXF 声明 GB2312，但图头版本缺失或冲突，无法确定编码，请重新导出"
        )
    if versions[0] >= b"AC1021":
        return None
    if value != b"ENDSEC" or len(pages) != 1 or pages[0][0] != b"3":
        raise ValueError("旧版 DXF 的 GB2312 声明不完整或冲突，请核对图头编码")
    return pages[0][2:]


def _read_legacy_gb(path, span):
    notes = ["旧版 DXF 声明 GB2312，已按 ANSI_936（GBK）读取，请复核中文图层和文字"]
    try:
        try:
            doc = ezdxf.readfile(path, encoding="gbk", errors="strict")
        except ezdxf.DXFStructureError:
            # recover.read() detects its own encoding. Normalise only the header
            # value in a private stream so recovery cannot revert to cp1252.
            start, end = span
            with (
                path.open("rb") as src,
                tempfile.SpooledTemporaryFile(max_size=2**20) as copy,
            ):
                while src.tell() < start:
                    chunk = src.read(min(start - src.tell(), 65536))
                    if not chunk:
                        raise ValueError("DXF 图头读取不完整，请重新导出")
                    copy.write(chunk)
                copy.write(b"ANSI_936\n")
                src.seek(end)
                shutil.copyfileobj(src, copy)
                copy.seek(0)
                doc, audit = recover.read(copy, errors="strict")
                doc.filename = str(path)
            if audit.errors:
                raise ValueError("DXF 存在未修复错误，需重新导出")
            notes.append(f"DXF 已恢复读取，修复记录 {len(audit.fixes)} 条，需核对原图")
    except UnicodeDecodeError as exc:
        raise ValueError(
            "旧版 DXF 声明 GB2312，但内容无法按 GBK 解码，请核实编码或另存为 2007 及以上版本"
        ) from exc
    return doc, notes


def open_drawing(path):
    if path.suffix.lower() == ".dwg":
        paths = sorted(Path("C:/Program Files/Autodesk").glob("AutoCAD */accoreconsole.exe"))
        engine = str(paths[-1]) if paths else shutil.which("accoreconsole.exe")
        if not engine:
            raise ValueError("缺少本地 AutoCAD 核心，请离线导出 ASCII DXF")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            shutil.copyfile(path, base / "source.dwg")
            scr = base / "export.scr"
            scr.write_text("_.DXFOUT\nresult.dxf\n16\n_.QUIT\n_N\n", encoding="ascii")
            subprocess.run(
                [engine, "/i", str(base / "source.dwg"), "/s", str(scr), "/l", "en-US"],
                cwd=base,
                timeout=120,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=True,
            )
            result = base / "result.dxf"
            if not result.is_file():
                raise ValueError("DWG 离线导出失败，请检查本机 CAD 或提供 DXF")
            return open_drawing(result)
    if path.suffix.lower() != ".dxf":
        raise ValueError("需要 DWG 或 DXF")
    span = _legacy_gb_header(path)
    if span:
        return _read_legacy_gb(path, span)
    try:
        return ezdxf.readfile(path), []
    except ezdxf.DXFStructureError:
        doc, audit = recover.readfile(path)
        if audit.errors:
            raise ValueError("DXF 存在未修复错误，需重新导出")
        return doc, [f"DXF 已恢复读取，修复记录 {len(audit.fixes)} 条，需核对原图"]


def center(block):
    circles = list(block.query("CIRCLE"))
    if circles:
        centers = {tuple(e.ocs().to_wcs(e.dxf.center)) for e in circles}
        if len(centers) != 1:
            raise ValueError("块内圆心不唯一，需指定单个符号块")
        return next(iter(centers)), "块内圆心"
    box = bbox.extents(block)
    if not box.has_data:
        raise ValueError("块内无可计算几何")
    return box.center, "块包围盒中心"


def evidence(doc, issues, aliases):
    blocks = {**BLOCKS, **aliases}
    centers = {}
    labels = defaultdict(list)
    records = []
    counts = Counter()
    unresolved = set()
    active = set()

    # Prune unrelated assembly subtrees, but inspect nested symbols on actual insert paths.
    def relevant(name, stack=()):
        if name.upper() in blocks or name in active:
            return True
        if name in stack or len(stack) > 32:
            unresolved.add("循环或过深的嵌套块")
            return False
        if name in inactive:
            return False
        b = doc.blocks.get(name)
        if b is None or b.block.is_xref:
            unresolved.add("外部参照或未定义块 " + name)
            return False
        if any(e.dxf.layer.upper() in LAYERS for e in b.query("CIRCLE")) or any(
            relevant(e.dxf.name, stack + (name,)) for e in b.query("INSERT")
        ):
            active.add(name)
            return True
        inactive.add(name)
        return False

    inactive = set()

    def walk(layout, space, mat, prefix="", stack=(), layer="0", legend=False):
        for obj in layout:
            typ = obj.dxftype()
            raw = obj.dxf.layer
            current = layer if raw == "0" else raw
            is_key = legend or current.upper() in LEGENDS
            if typ in ("TEXT", "MTEXT") and not prefix:
                label = obj.plain_text().strip().replace(" ", "").upper()
                if label in LABELS:
                    height = obj.dxf.height if typ == "TEXT" else obj.dxf.char_height
                    if height > 0 and abs(obj.dxf.get("rotation", 0)) < 1e-6:
                        labels[space].append((obj.dxf.insert, height, LABELS[label], obj.dxf.handle))
            if typ not in ("INSERT", "CIRCLE"):
                continue
            key = prefix + obj.dxf.handle
            if typ == "CIRCLE":
                kind = LAYERS.get(current.upper())
                if kind:
                    loc = mat.transform(obj.ocs().to_wcs(obj.dxf.center))
                    add(key, space, current, kind, loc, "图层圆心", None, "CIRCLE", is_key)
                continue
            name = obj.dxf.name
            if not prefix:
                counts[name] += obj.mcount
            if not relevant(name):
                continue
            b = obj.block()
            if b is None or b.block.is_xref or name in stack or len(stack) >= 32:
                unresolved.add("不可展开块 " + name)
                continue
            copies = obj.multi_insert() if obj.mcount > 1 else [obj]
            for index, ref in enumerate(copies, 1):
                path = key + (f"#{index}" if obj.mcount > 1 else "")
                transform = ref.matrix44() @ mat
                kind = blocks.get(name.upper())
                if not kind:
                    walk(b, space, transform, path + "/", stack + (name,), current, is_key)
                    continue
                if name not in centers:
                    try:
                        centers[name] = center(b)
                    except ValueError as exc:
                        unresolved.add(f"{name} {exc}")
                        centers[name] = None
                if centers[name]:
                    c, method = centers[name]
                    size = transform.transform_direction((1, 0, 0)).magnitude
                    add(path, space, current, kind, transform.transform(c), method, size, name, is_key)

    def add(path, space, layer, kind, p, method, size, name, key):
        records.append(
            {
                "句柄": path,
                "空间": space,
                "图层": layer,
                "类型": kind,
                "来源": name,
                "中心": list(p),
                "中心依据": method,
                "比例": size,
                "分类": "图例" if key else "保留",
                "依据": "图例专层" if key else "",
            }
        )

    for layout in doc.layouts:
        walk(layout, layout.name, Matrix44())
    issues.extend(sorted(unresolved))
    return records, labels, counts


def classify(rows, labels, decisions):
    groups = defaultdict(list)
    for row in rows:
        groups[row["空间"], row["来源"]].append(row)
    for group in groups.values():
        scales = Counter(round(r["比例"], 12) for r in group if r["比例"])
        for r in group:
            if scales and r["比例"] and len(group) >= 10 and r["分类"] == "保留":
                main, n = scales.most_common(1)[0]
                if n >= len(group) * 0.8 and main > 0 and not 0.67 < r["比例"] / main < 1.5:
                    r.update(分类="待核样块", 依据="块比例明显偏离本组主比例")
    for space, items in labels.items():
        for pos, height, kind, handle in items:
            candidates = []
            for r in rows:
                if r["空间"] != space or r["类型"] not in (kind, "信标"):
                    continue
                x, y, z = r["中心"]
                if (
                    0.25 <= (pos.x - x) / height <= 4
                    and abs(pos.y - y) <= height
                    and abs(z - pos.z) <= height
                ):
                    candidates.append(r)
            if len(candidates) == 1 and candidates[0]["分类"] != "图例":
                candidates[0].update(分类="待核图例", 依据="邻近图例文字 " + handle)
    pending = set(decisions)
    for r in rows:
        k = r["句柄"]
        if k in decisions:
            if decisions[k] not in ("保留", "排除"):
                raise ValueError("逐点确认只允许保留或排除")
            r.update(分类=decisions[k], 依据="逐点确认")
            pending.discard(k)
    if pending:
        raise ValueError("确认记录与当前图不符，请核对句柄 " + ",".join(sorted(pending)))


def inventory(doc, issues=None, aliases=None, decisions=None):
    issues = list(issues or [])
    aliases = {k.upper(): v for k, v in (aliases or {}).items()}
    if any(not k or v not in ("BL", "UWB") for k, v in aliases.items()):
        raise ValueError("块名映射需指定 BL 或 UWB")
    rows, labels, counts = evidence(doc, issues, aliases)
    classify(rows, labels, decisions or {})
    if not rows:
        issues.append("未识别到明确符号，请确认块名或提供实测规划数据，不能按零台交付")
    if any(r["类型"] == "信标" for r in rows):
        issues.append("通用信标块未指定技术类型")
    if any(r["中心依据"] == "块包围盒中心" for r in rows):
        issues.append("无唯一圆心，需确认块包围盒中心是否代表安装位置")
    parts = defaultdict(list)
    for r in rows:
        parts[r["空间"], r["类型"]].append(r)
    stats = []
    for (space, kind), part in sorted(parts.items()):
        seen = {}
        for r in part:
            if r["分类"] != "保留":
                continue
            key = tuple(r["中心"])
            if key in seen:
                r.update(分类="同中心", 依据=seen[key])
            else:
                seen[key] = r["句柄"]
        if len(seen) > 1:
            points = list(seen)
            tree = cKDTree(points)
            nearest = tree.query(points, k=2)[0][:, 1]
            by_id = dict(zip(seen.values(), nearest))
            for r in part:
                if r["句柄"] in by_id:
                    r["最近邻_图单位"] = float(by_id[r["句柄"]])
        c = Counter(r["分类"] for r in part)
        stats.append(
            {
                "空间": space,
                "类型": kind,
                "原始": len(part),
                "排除": c["图例"] + c["排除"],
                "待核": c["待核图例"] + c["待核样块"],
                "重合多余": c["同中心"],
                "暂计": len(seen),
            }
        )
    totals = {k: sum(s[k] for s in stats) for k in ("原始", "排除", "待核", "重合多余", "暂计")}
    if totals["待核"]:
        issues.append("图例或样块候选已单列，需逐点确认")
    if totals["重合多余"]:
        issues.append("同空间同类型同中心仅计一次，需核对是否叠放楼层")
    if len({r["空间"] for r in rows}) > 1:
        issues.append("多个空间分别统计，不能直接合算设备数量")
    return {
        "状态": "待核" if issues else "已识别",
        "待核": issues,
        "图头单位代码": doc.units,
        "口径": "仅统计已识别符号，按空间分别去重。图单位未经标定，禁止推算米制间距。",
        "统计": totals,
        "分项": stats,
        "常见块名": counts.most_common(12),
        "明细": rows,
    }
