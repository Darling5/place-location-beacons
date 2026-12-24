# VTDOA 级联选址

## 用户需求

巡检路线采用 Ch9 一维定位，指定 A1 为唯一源站，沿 80 米直线采样。

## 从仓库根目录运行

```sh
python scripts/run.py examples/05_vtdoa/source.dxf --task UWB --rules examples/05_vtdoa/input.json --out output/05_vtdoa.json
```

## 核对结果

三台站、两条同步链路。A1 至 A3 依次为 L0、L1、L2，厂家层级解释待核。

![VTDOA 级联选址合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 05_vtdoa` 复测。

## 更换源站并复核

同一张合成图改成复核模式，保持位置句柄，点号依次改为 D1、D2、D3，将唯一源站改为 D3。使用 [反向配置](reverse.json) 验证模型是否保留原站。预期从 D3（0 级）经 D2（1 级）到 D1（2 级）。上面的预览只对应原始正向示例。

```sh
python scripts/run.py examples/05_vtdoa/source.dxf --task UWB --rules examples/05_vtdoa/reverse.json --out output/reverse.json
```
