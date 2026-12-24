# TOF 二维选址

## 用户需求

按米制图中的四个候选位置选址。作业区 30 × 24 米，A4 的金属柱支架外伸 0.2 米，其余安装信息见配置。

## 从仓库根目录运行

```sh
python scripts/run.py examples/03_tof/source.dxf --task UWB --rules examples/03_tof/input.json --out output/03_tof.json
```

## 核对结果

排除 A4，保留三台。所有采样点至少可视三台。TOF 无同步连线。

![TOF 二维选址合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 03_tof` 复测。
