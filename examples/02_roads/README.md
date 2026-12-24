# 蓝牙道路初排

## 用户需求

R01 和 R02 分别是两条道路的路沿，忽略 PIPE 管线。单位为米，使用默认蓝牙规则。

## 从仓库根目录运行

```sh
python scripts/run.py examples/02_roads/source.dxf --task BL --rules examples/02_roads/input.json --out output/02_roads.json
```

## 核对结果

6 米道路交错 7 个，10 米道路双侧 10 个。初排 17 个，安装面和朝向待核。

![蓝牙道路初排合成示例](preview.svg)

[源图](source.dxf) · [输入配置](input.json) · [标准结果](expected.json)

以上为合成图。预览仅供核对几何关系。运行 `python scripts/check_examples.py 02_roads` 复测。
