# 蓝牙与 UWB 分区初排

## 用户需求

同一平面，两片已确认的独立区域。左侧 R01 用蓝牙，右侧巡检线用 TDOA 一维定位。分项报告。

## 从仓库根目录运行

```sh
python scripts/run.py examples/06_mixed/source.dxf --task 混合 --rules examples/06_mixed/input.json --out output/06_mixed.json
```

## 核对结果

蓝牙交错 7 个，UWB 两台、一条同步链路。两区分开核查，汇总数量留空。

![蓝牙与 UWB 分区初排合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 06_mixed` 复测。
