# 蓝牙点位清点

## 用户需求

清点已有蓝牙信标。图例排除，完全重合的中心只算一次，近点仍保留。

## 从仓库根目录运行

```sh
python scripts/run.py examples/01_inventory/source.dxf --task 清点 --rules examples/01_inventory/input.json --out output/01_inventory.json
```

## 核对结果

原始 7 个。明确排除图例 1 个，重合多余 1 个，暂计 5 个。相距 0.1 图单位的两个点分别保留。

![蓝牙点位清点合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 01_inventory` 复测。
