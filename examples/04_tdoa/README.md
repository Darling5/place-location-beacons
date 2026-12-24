# TDOA 二维复核

## 用户需求

复核三台现有站，32 × 20 米作业区。保留原站，核查可视几何及同步。

## 从仓库根目录运行

```sh
python scripts/run.py examples/04_tdoa/source.dxf --task UWB --rules examples/04_tdoa/input.json --out output/04_tdoa.json
```

## 核对结果

三台站、三条同步链路，三角形最长边与对应高之比 1.6。计算口径待现场确认。

![TDOA 二维复核合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 04_tdoa` 复测。
