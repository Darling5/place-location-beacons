# 六个 CAD 示例和图片示例

在仓库根目录安装依赖，运行自检。命令读取仓库中的合成 DXF 与配置，重新计算后逐项核对标准结果和 SVG 内的点号坐标。任何不一致均返回非零，不改写标准答案。

```sh
python -m pip install -r requirements.txt
python scripts/check_examples.py
```

| 用户需求 | 任务 | 核对重点 |
| --- | --- | --- |
| [01 清点现有信标](01_inventory/README.md) | 清点 | 图例、完全重合与近点 |
| [02 道路蓝牙](02_roads/README.md) | BL | 6 米交错，10 米双侧，忽略管线 |
| [03 TOF](03_tof/README.md) | UWB | 支架外伸不足的候选被排除 |
| [04 TDOA](04_tdoa/README.md) | UWB | 保留已有站，核查两两同步 |
| [05 VTDOA](05_vtdoa/README.md) | UWB | Ch9 固定源站，逐级同步 |
| [06 混合部署](06_mixed/README.md) | 混合 | 分区、越界、分项计量 |
| [07 图片和多页 PDF](07_images/README.md) | 识图、BL、UWB | 自动标定、比例不足、分图初排，单独运行 |
| [08 高阶场景内测](08_scene/README.md) | 识图、BL、UWB | 路段、楼层、建筑与遮挡，单独运行 |

前六个目录含用户需求和可执行命令、source.dxf、input.json、expected.json 与 preview.svg。标准结果是从完整输出提取的验收字段，含点号、坐标、状态和适用的同步链路。预览为合成示意，不含真实项目资料。只复制模板结构，实际部署使用经核实的参数。

混合模板限定为单一坐标系、同平面的两个简单多边形。边界可以相接，但点、道路范围及同步线不得触及另一技术区域。程序按两种技术分别核验。多层拆图，未完成时不得引用历史输出。旧风险网格估算另见[高级流程](../references/advanced-workflow.md)。
