#!/usr/bin/env python3
"""Validate a user-confirmed single or zone-assigned beacon project."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

if __package__:
    from .bluetooth import MAX_SPACING, MIN_SPACING
else:
    from bluetooth import MAX_SPACING, MIN_SPACING


VALID_TYPES = {"UWB", "BL"}
VALID_MODES = {"单一", "分区混合"}
SELECTOR_KEYS = ("颜色", "房间", "区域")


def main() -> int:
    parser = argparse.ArgumentParser(description="验证用户确认的信标部署方案")
    parser.add_argument("--config", required=True)
    parser.add_argument("--out")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as handle:
        config = json.load(handle)

    errors: list[str] = []
    if config.get("用户已确认") is not True:
        errors.append("缺少用户已确认=true")
    mode = config.get("部署模式")
    if mode not in VALID_MODES:
        errors.append("部署模式必须是“单一”或“分区混合”")
    assignments = config.get("分区方案")
    if not isinstance(assignments, list) or not assignments:
        errors.append("分区方案不能为空")
        assignments = []
    if mode == "单一" and len(assignments) != 1:
        errors.append("单一模式只能有一个分区方案")

    owners: dict[tuple[str, str], str] = {}
    active_types: set[str] = set()
    for index, item in enumerate(assignments, 1):
        if not isinstance(item, dict):
            errors.append(f"方案{index}不是对象")
            continue
        beacon = str(item.get("信标类型", "")).upper()
        active_types.add(beacon)
        if beacon not in VALID_TYPES:
            errors.append(f"方案{index}信标类型无效：{beacon}")
        if beacon == "UWB" and any(k in item for k in ("定位模式", "信道", "定位维度", "有效范围_米")):
            if __package__:
                from .uwb_geometry import check_mode, dimension, number
            else:
                from uwb_geometry import check_mode, dimension, number
            try:
                check_mode(item.get("定位模式"), item.get("信道"))
                dimension(item.get("定位维度"))
                if not 0 < number(item.setdefault("有效范围_米", 50)) <= 50:
                    raise ValueError("有效范围应大于 0 且不超过 50 米")
                if "最大间距_米" in item:
                    raise ValueError("请将网格估算与实测定位方案分开")
            except ValueError as exc:
                errors.append(f"方案{index} {exc}")
        else:
            if beacon == "BL":
                item.setdefault("最大间距_米", MAX_SPACING)
            try:
                spacing = float(item.get("最大间距_米"))
                if not math.isfinite(spacing) or spacing <= 0 or isinstance(item["最大间距_米"], bool):
                    raise ValueError
                if beacon == "BL":
                    low = float(item.setdefault("建议间距下限_米", min(MIN_SPACING, spacing)))
                    if not 0 < low <= spacing:
                        errors.append(f"方案{index}建议间距下限需为正数且不大于最大间距")
            except (TypeError, ValueError):
                errors.append(f"方案{index}缺少有效的间距参数")
        selector_count = 0
        for key in SELECTOR_KEYS:
            values = item.get(key, [])
            if not isinstance(values, list):
                errors.append(f"方案{index}的{key}必须是列表")
                continue
            for raw in values:
                value = str(raw).strip()
                if not value:
                    continue
                selector_count += 1
                owner_key = (key, value)
                previous = owners.get(owner_key)
                if previous and previous != beacon:
                    errors.append(f"{key}“{value}”同时分配给{previous}和{beacon}")
                owners[owner_key] = beacon
        if selector_count == 0:
            errors.append(f"方案{index}没有颜色、房间或区域选择器")

    active_types.discard("")
    if mode == "分区混合" and active_types != VALID_TYPES:
        errors.append("分区混合模式必须同时包含UWB和BL方案")
    if errors:
        print(json.dumps({"状态": "未通过", "问题": errors}, ensure_ascii=False, indent=2))
        return 2

    result = {
        "状态": "通过",
        "部署模式": mode,
        "活动信标类型": sorted(active_types),
        "分区方案数量": len(assignments),
        "已确认选择器数量": len(owners),
        "用户已确认": True,
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
