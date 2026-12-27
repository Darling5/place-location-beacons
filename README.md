# Place Location Beacons / 定位信标布点

## Rust 选区内核与直线路缘复核

S02 新增可选的 [本地批处理接口](native/README.md)。工作台发行包已经附带编译结果。直接从源码调用选区时需要先构建 WebAssembly 模块。此前的规划和场景脚本继续可用。

## 高阶场景识图（内测，可选）

在单入口命令中加 `--beta-scene`。提取街道边线、建筑轮廓、墙线、楼梯及楼层标记，选取范围后试排道路和室内蓝牙，或把识别的墙体加入 UWB 视距计算。默认使用本地几何、图层、文字与 OCR。可选本地视觉模型按编号复核。内测保持待核状态，普通流程不变。

[运行合成示例](examples/08_scene/README.md) · [适用范围与配置](references/scene.md) · [弱模型调用提示](agents/scene.md)

## 快速使用

[WorkBuddy](agents/workbuddy.md) · [DeepSeek 精简提示](agents/deepseek.md) · [通用助手与错误处理](agents/generic.md) · [合成图纸与标准结果](examples/README.md)

更新后在技能根目录运行以下命令，安装依赖并复算六套 CAD 样例。Windows 可以将 python3 换成 python。

```sh
python3 -m pip install -r requirements.txt
python3 scripts/check_examples.py
```

输入和命令行响应在本机分别按[输入约束](schemas/input.schema.json)和[响应约束](schemas/response.schema.json)核对。仅需移除外围代码围栏或 JSON 尾逗号时，加 `--repair`，原文件保持不变。测量值、单位、安装条件与业务规则由用户确认。

JPG/JPEG、PNG 和多页 PDF 可直接[识图与初排](references/images.md)。程序先读尺寸，再用集装箱、汽车、车位和篮球场等平面符号交叉验证。每页单独输出每米像素、可信度和证据。缺少可靠比例时，补一条实长再排。可直接运行[图片示例](examples/07_images/README.md)。

```sh
python3 scripts/run.py "平面图.jpg" --task 识图 --preview "标定证据.png"
python3 scripts/run.py "图册.pdf" --task 识图 --out "各页比例.json"
```

[单入口与 CAD 绑定示例](references/runner.md) · [高级 CAD 与网格交付](references/advanced-workflow.md)

WorkBuddy、Codex 或其他支持本地脚本的助手都可使用。安装依赖后，按任务运行一条命令。已有信标清点和重新布点分别处理，程序统一给出任务、状态、数量和答复。未完成或需要分空间查看时，数量字段为空。请勿用文件名、候选数、旧结果或模型估算替代。

```sh
python3 scripts/run.py "图纸.dxf" --task 清点
python3 scripts/run.py "图纸.dxf" --task 识图
python3 scripts/run.py tests/survey_example.json --task BL
python3 scripts/run.py tests/uwb_example.json --task UWB
```

![蓝牙标准预览，使用虚构场站](images/bluetooth-preview.png)

[UWB 模式、选址、复核与样例](references/uwb.md) · [蓝牙六条部署规则与固定图例](references/bluetooth.md) · [UWB 风险图示例](images/skill-preview.png)

[中文说明](#中文说明) · [English](#english)

一个面向 大模型（实测GPT5.5、GLM5.2效果可用，其他大模型请自测）的本地离线 Skill，用于根据 DWG/DXF 图纸以及可选的风险四色图，为室内、装置区、设备区和空旷区规划 UWB 或蓝牙定位信标，并生成分层、可审计的 DWG/DXF 交付文件。

An offline-first Codex skill for planning UWB or Bluetooth positioning beacons from DWG/DXF drawings and optional risk-color references. It produces layered, auditable DWG/DXF deliverables for rooms, industrial units, equipment areas, and open spaces.

> 图纸属于敏感工程资料。本 Skill 要求所有 DWG、DXF、PDF、图片、预览和中间数据只在本机处理，禁止上传到在线转换器、外部 API、云端 Notebook 或远程服务。

> Engineering drawings may be confidential. This skill requires all DWG, DXF, PDF, images, previews, and intermediate data to remain on the local machine. Do not upload project artifacts to online converters, external APIs, hosted notebooks, or remote services.

## 中文说明

### 主要能力

- 支持整个项目只部署 UWB 或只部署蓝牙。
- 支持互不重叠的分区混合部署，例如蓝色低风险区使用蓝牙，红色、橙色和黄色区域使用 UWB。
- 同一房间或连续区域只能选择一种信标，禁止 UWB 与蓝牙重叠部署。
- 蓝牙默认 8–10 米。宽路双侧、窄路交错，分层复核换层点。详见[六条规则及出图规范](references/bluetooth.md)。
- UWB 按 TOF、TDOA、VTDOA 选址或复核，核验采样点可视数量、定位几何、安装和同步。仅明确指定的网格估算使用闭合包边及 2–4 邻接数。
- 正交网格禁止斜连、交叉或强补小三角。蓝牙道路按实际路缘布点，交错测距单列。
- 排除卫生间和用户指定的不部署区域。
- 在独立 CAD 图层中写入信标、连线和中文统计信息。
- 输出预览图、JSON 统计、DWG/DXF 以及审计结果。

### 开始计算前必须确认

首次处理项目时核对以下信息，已提供的参数直接沿用。

1. 整个项目采用单一信标，还是按区域混合部署。
2. 蓝牙默认 8–10 米，项目另有明确要求时覆盖。UWB 确认模式、维度及适用信道，有效范围上限 50 米，站间距由现场条件决定。
3. 每种颜色、房间或闭合多边形分别归属于 UWB、蓝牙还是排除区。
4. CAD 图纸单位与米的换算关系；无法可靠识别时必须询问用户。
5. 卫生间、道路、办公区、仓库、罐区或其他不部署区域。

正交网格间距不得超过适用上限。普通内部网格应尽量接近最大间距，只在边缘闭合、狭窄区域、拐角或避障时缩短。

### 只有 DWG/DXF、没有风险四色图

需要先询问以下区域分别如何部署：

- 房间：UWB、蓝牙或不部署。
- 设备区：UWB、蓝牙或不部署。
- 空旷区：UWB、蓝牙或不部署。
- 卫生间及其他排除区。

推荐用户先在 CAD 中手工绘制闭合多段线。未标注工业图纸的全自动本地识别通常约需 2 小时，并且仍需人工复核房间、墙体、设备边界和空旷区域。

推荐标注图层：

| 图层 | 用途 |
| --- | --- |
| `LOC_ZONE_UWB` | UWB 部署区域的闭合多段线 |
| `LOC_ZONE_BL` | 蓝牙部署区域的闭合多段线 |
| `LOC_ZONE_EXCLUDE` | 卫生间及其他不部署区域 |
| `LOC_ZONE_NOTE` | 房间、设备区、空旷区及特殊要求说明 |

### 输出图层

| 图层 | 内容 |
| --- | --- |
| `LOC_UWB_BEACON` | UWB 圆圈及居中文字 `UWB` |
| `LOC_UWB_LINK` | 实测方案的同步链路，旧估算方案的网格线 |
| `LOC_BL_BEACON` | 蓝牙圆圈及居中文字 `BL` |
| `LOC_BL_LINK` | 蓝牙网格连线 |
| `LOC_BEACON_STATS` | 单一部署项目的中文统计框 |
| `LOC_UWB_STATS` | UWB 分层统计及复核状态 |
| `LOC_BL_STATS` | 混合项目的蓝牙中文统计框 |

### 安装

将仓库克隆到 Codex 的 Skills 目录：

```powershell
git clone https://github.com/Darling5/place-location-beacons.git "$env:USERPROFILE\.codex\skills\place-location-beacons"
```

更新后在仓库目录安装 Python 依赖（含 SciPy 和 Shapely）。实测道路、路口和分层点位使用[实测入口及样例](references/bluetooth.md#实测入口)。请勿用原始候选数量代替待核路段的安装数量。

```powershell
python -m pip install -r requirements.txt
```

运行本地能力检查：

```powershell
python scripts/preflight_local.py
```

如果本机没有可用的 AutoCAD、ODA 转换工具或其他 DWG 读取器，请在有 CAD 的本机把图纸导出为 ASCII DXF，再继续处理。禁止使用在线 DWG 转换网站。

### UWB 三模式快速验证

在仓库根目录运行，Mac 可使用 `python3`。示例为合成数据，选出 8 台，生成 3 条同步链路。Ch9 级联解释保留待核。详见[输入、边界及输出说明](references/uwb.md)。

```sh
python3 scripts/preflight_local.py --uwb
python3 scripts/plan_uwb.py --input tests/uwb_example.json --out demo.json --dxf demo.dxf --floor 一层
```

### 使用示例

在 Codex 中可以这样描述任务：

```text
使用 $place-location-beacons 在本地处理这份 DWG。
蓝色低风险区使用蓝牙，按默认 8–10 米布点。红、橙、黄区域按 UWB TDOA 二维定位复核，列出缺失的安装与遮挡资料。
卫生间不部署。先生成预览和统计，确认后再写入 DWG。
```

只有 DWG 时：

```text
使用 $place-location-beacons 处理这份 DWG。目前没有风险四色图，请先询问我房间、设备区和空旷区的部署方式，并给出手工圈区图层要求。
```

### 典型流程

1. 确认部署类型、区域归属、间距、排除区和 CAD 比例。
2. 全程在本机读取并检查 DWG/DXF 与参考 PDF。
3. 蓝牙检查路宽、路口、安装方式及楼层。UWB 分区检查测点、安装面、可视几何和同步。仅明确要求的正交网格区生成包边、连线和数量统计。
4. 核对间距、排除区和点号。仅对正交网格检查 2–4 连接数、交叉和覆盖完整率。
5. 共用白底总图、蓝圈、绿线、紫色换层外圈、右下图例及底部三栏统计，输出简洁版和编号版，等待确认。
6. 在新的 DWG/DXF 副本中分层写入结果，不覆盖源图。
7. 重新打开交付文件并审计信标、文字、连线和统计数量。

最终结果属于工程布置草案，现场安装前仍需复核墙体、设备遮挡、安装条件和无线视距。

### 实战经验

一份燃煤电厂总平面图的 UWB+蓝牙混合部署复盘：信标不穿墙与房间 4 锚点规则、总平面图房间识别管线（闭合多边形初筛 + 放大渲染目视确认）、排除色符号安全区膨胀、R2018 DXF 导出、ezdxf 直写交付等踩坑记录，见 [`references/field-notes-coal-plant-2026-09.md`](references/field-notes-coal-plant-2026-09.md)。

## English

### Features

- Supports UWB-only or Bluetooth-only projects.
- Supports mixed projects with disjoint zone ownership, such as Bluetooth in blue low-risk zones and UWB in red, orange, and yellow zones.
- Never places UWB and Bluetooth in the same room or continuous zone.
- Uses the [six Bluetooth rules](references/bluetooth.md) with 8–10 m spacing, staggered narrow roads, dual-sided wide roads and separate floors.
- Checks UWB visibility, geometry and synchronization by mode. Closed perimeter grids with 2–4 neighbors apply only to explicit grid estimates.
- In orthogonal grids, rejects diagonal links, X-shaped crossings, and crowded triangle repair clusters.
- Excludes toilets and every user-defined no-deployment area.
- Writes beacon symbols, links, and Simplified-Chinese statistics to dedicated CAD layers.
- Produces previews, JSON summaries, DWG/DXF deliverables, and audit results.

### Required confirmation before calculation

At the start of a project, resolve these inputs once.

1. Whether the project uses one beacon technology or a disjoint mixed-zone assignment.
2. Bluetooth defaults to 8–10 m unless explicitly overridden. Specify UWB mode, dimension and applicable channel. The effective range is at most 50 m.
3. The UWB, Bluetooth, or exclusion owner of every selected color, room, or closed polygon.
4. The CAD-unit-to-metre relationship. Ask the user whenever scale cannot be established reliably.
5. Toilets, roads, offices, warehouses, tanks, and any other excluded areas.

In grid areas spacing may be shorter than the confirmed maximum, but never longer. Interior intervals should remain close to the maximum and should be shortened only for perimeter closure, narrow areas, corners, or obstacle avoidance.

### DWG/DXF without a risk-color reference

Ask the user how to classify:

- Rooms: UWB, Bluetooth, or excluded.
- Equipment areas: UWB, Bluetooth, or excluded.
- Open areas: UWB, Bluetooth, or excluded.
- Toilets and other no-deployment zones.

Recommend user-drawn closed polylines. Fully automatic local interpretation of an unmarked industrial drawing commonly takes about two hours and still requires manual review of rooms, walls, equipment boundaries, and open areas.

Recommended annotation layers:

| Layer | Purpose |
| --- | --- |
| `LOC_ZONE_UWB` | Closed deployment polygons for UWB |
| `LOC_ZONE_BL` | Closed deployment polygons for Bluetooth |
| `LOC_ZONE_EXCLUDE` | Toilets and other excluded areas |
| `LOC_ZONE_NOTE` | Room, equipment, open-area, and special-requirement notes |

### Output layers

| Layer | Content |
| --- | --- |
| `LOC_UWB_BEACON` | UWB circles with centered `UWB` text |
| `LOC_UWB_LINK` | UWB synchronization links or legacy grid edges |
| `LOC_BL_BEACON` | Bluetooth circles with centered `BL` text |
| `LOC_BL_LINK` | Bluetooth grid links |
| `LOC_BEACON_STATS` | Simplified-Chinese summary for single-type projects |
| `LOC_UWB_STATS` | UWB summary for mixed projects |
| `LOC_BL_STATS` | Bluetooth summary for mixed projects |

### Installation

Clone the repository into the Codex Skills directory:

```powershell
git clone https://github.com/Darling5/place-location-beacons.git "$env:USERPROFILE\.codex\skills\place-location-beacons"
```

Install local Python dependencies and run the offline preflight:

```powershell
python -m pip install -r requirements.txt
python scripts/preflight_local.py
```

If no local AutoCAD, ODA converter, or other DWG reader is available, export the drawing to ASCII DXF on a CAD-equipped local machine. Never use an online DWG converter.

### Example prompt

```text
Use $place-location-beacons to process this DWG locally.
Use Bluetooth in blue low-risk zones with standard 8–10 m spacing, and 2D UWB TDOA in red, orange, and yellow zones.
Exclude toilets. Generate a preview and quantity summary before writing the DWG.
```

### Typical workflow

1. Confirm beacon technologies, zone ownership, spacing, exclusions, and CAD scale.
2. Inspect DWG/DXF and optional PDF references locally.
3. Apply the BL road, mounting and floor rules. Generate an enclosed grid only for grid areas.
4. Check spacing and exclusions. Validate 2–4 node degree, crossings and complete coverage in grids.
5. Present clean and numbered previews with the same map, legend and three-column summary. Wait for approval.
6. Write layered results to a new DWG/DXF copy without overwriting the source.
7. Reopen and audit beacon, label, link, and statistics counts.

The output is an engineering layout draft. Verify mounting feasibility, equipment obstruction, walls, and radio line of sight before field installation.

### Field notes

A post-mortem of a coal-fired power plant general-layout deployment: no-wall-penetration and four-anchors-per-room rules, room detection on general layout drawings (closed-polygon prefilter plus zoomed-render visual confirmation), exclusion-color symbol-safety dilation, R2018 DXF export, and writing deliverables directly with ezdxf. See [`references/field-notes-coal-plant-2026-09.md`](references/field-notes-coal-plant-2026-09.md).

## Troubleshooting / 故障排查

If the runtime raises an `UnknownError` with a message like `Type validation failed` and the payload contains a `billing.summary` object, treat it as an upstream agent/runtime schema mismatch rather than a problem in the local beacon-planning scripts.

This repository only processes DWG/DXF/PDF/image files locally and does not call any billing endpoint. When this happens:

1. Retry the request in a fresh agent turn.
2. Use a supported chat/completions-capable model and ensure the agent runtime is current.
3. If the error persists, switch to a different model or restart the agent session.
4. Keep all project artifacts local; do not upload DWG/DXF/PDF to online converters or remote notebooks.

## Repository structure / 仓库结构

```text
place-location-beacons/
├── SKILL.md
├── agents/openai.yaml
├── references/
│   ├── bluetooth.md
│   ├── deployment-rules.md
│   ├── field-notes-coal-plant-2026-09.md
│   ├── intake-and-local-processing.md
│   └── manual-zone-annotation.md
├── scripts/
│   ├── plan_bluetooth.py
│   ├── outputs.py
│   ├── bluetooth.py
│   ├── render_preview.py
│   ├── audit_beacons.lsp
│   ├── export_dwg_texts.lsp
│   ├── merge_beacon_plans.py
│   ├── place_beacons.lsp
│   ├── plan_reference_mask.py
│   ├── preflight_local.py
│   ├── register_pdf_to_dwg.py
│   └── validate_project_config.py
└── requirements.txt
```

For agent execution rules, see [`SKILL.md`](SKILL.md). / 机器执行规则请参阅 [`SKILL.md`](SKILL.md)。
