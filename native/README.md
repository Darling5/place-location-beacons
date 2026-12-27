# Rust geometry kernel

## 米制 CAD 路缘

[路缘判别和逐段对照](curbs.md)记录同层断线接续、直线双向测宽、同心弧待核和大坐标回读。变宽、跨 10 米分界和等距多解需要分段复核。

## 现场重排和 UWB 视线复核

[现场约束和视线复算](field-and-rays.md)说明局部改点的边界、双核比对、单站失效几何检查和两组各 1,608 条视线的复测方法。

## 图单位草稿和换层候选

没有可靠尺寸时，蓝牙场景入口可以显式设置 `{"场景":{"图单位草稿":true}}`，使用 `--beta-scene --task BL`。仅对强证据的独立路缘返回 REF 参考端点，不计算米制间距，数量保持为空。已标定图纸按正常规则求解。缺少可靠路缘时返回空参考列表。

有楼层、楼梯和点位关系的 BL 数据可运行[换层复核](levels.md)。角色建议不等于现场确认，须按真实上下行及异层遮挡情况复测。

See [楼层和换层复核](levels.md) for the PB-16 floor and stair review, field checks and fallback behaviour.

## 路口联合初排

在已标定的蓝牙场景配置中设置 `{"场景":{"路口联合初排":true}}`，使用 `--beta-scene --task BL`。默认关闭。先读取整张图的邻路、障碍和图上标注，再批量复查候选的两条路缘。只对双方都入选的独立正交十字、丁字路口生成草稿。支路可止于近侧路缘或主路中心。楼层冲突、第三条干扰路、弯路、变宽等情况不自动补齐路口。

Rust 计算投影角点、支臂方向和坐标变换，直路求解器产生点列，按原投影和实存坐标分别检查角点、同臂间距和跨臂过密。草稿中的 `corners` 和 `runs` 引用同一组从零开始的 `points`，`anchors` 为校核坐标。输出只用于复核，需确认安装面、遮挡和实际通行条件。直路和草稿分开计数。缺少组件时保留可核实的独立路段，并提示缺失。

## 工作台和 Agent 共用的选区接口

源码版先在引擎根目录安装 Python 依赖和 `wasmtime==51.0.0`，按下文构建，再运行 `python scripts/scope_check.py native/sample.json`。工作台发布包已包含模块。请使用 Python 3.10 或更高版本。更改内核后需重新构建。

输入是 UTF-8 JSON。示例返回 keep、excluded、outside 和 6 米宽的候选路缘。点与选区使用同一底图的像素坐标，只算区域取并集，忽略区含边界且优先扣除。宿主保留原点号与顺序。选区只筛选本次蓝牙候选，边缘间距及覆盖仍需复核。

可选字段 pairs 只接受米制端点。输出中心线和宽度按 0.0000001 米取整，比较重叠长度等阈值时允许半格的浮点误差。该精度仅供数值计算，不能代表测绘精度。无足够证据时返回 null。该试算不替换现有道路识别。

标准输出为单个 JSON 对象。成功退出码为 0，输入无效为 2，组件不可用为 3。失败时保留上次记录，不得改成全图计算。

Build from the engine repository root with a stable Rust compiler and the [wasm32-unknown-unknown target](https://doc.rust-lang.org/rustc/platform-support/wasm32-unknown-unknown.html). The build is crate-free. With rustup the commands are

    rustup target add wasm32-unknown-unknown
    python native/build.py
    python -m pytest tests/test_scope_kernel.py

Set RUSTC to the compiler executable if needed. Run the build after changing scope.rs. The generated scripts/scope_kernel.wasm is a local build output. For source tests install the engine dependencies, pytest and [wasmtime](https://bytecodealliance.github.io/wasmtime-py/). The packaged application needs the Wasm component and runtime only. No compiler is needed at runtime.

## Guarantees and limits

- classify(points, regions) accepts image XY pairs and simple rings. Unclosed rings and a single repeated closing point work. Coordinates are rounded once to a grid of 0.000001 image units. The kernel compares integer cross products on that grid. Boundaries are inside. Include rings form a union and any exclusion takes precedence.
- Coordinates must be finite and between −10,000,000 and 10,000,000. Supply at most 50,000 points and 64 rings, each with 3 to 256 vertices excluding closure. The total vertex count cannot exceed 1,024. Its product with the point count cannot exceed 4,000,000.
- check_edges(pairs) accepts at most 10,000 straight edge pairs in metres. Each row contains the two endpoints of the first edge followed by the two endpoints of the other. It checks local projection in both directions and clips the centerline to the overlap in the first direction. No spatial search or road classification runs in this call. Interpret a missing result for an individual pair as insufficient evidence.
- The Python binding caches only immutable compiled code. Each call uses fresh host-isolated memory limited to 4 MiB and a fuel budget. Input problems raise ValueError. Missing components, incompatible ABI or a trapped kernel raise RuntimeError. Never silently recompute the full drawing after an error.

## ABI 1

The little-endian module has no imports. Use a separate instance for each request. Check scope_abi before writing to the exported memory. Inputs start at input_addr.

- scope_run expects point count, ring count, and total f64 words. Write point XY pairs, then each ring as mode (0 for include, 1 for exclude), vertex count, and XY pairs. On success, read one byte per point from result_addr. Codes 0, 1, 2 indicate keep, outside, excluded.
- edges_run expects pair count. Each pair uses eight f64 words. The call overwrites the first five words with centerline XY pairs and width. Zero width indicates no match.
- A nonzero status invalidates the entire output. Discard the instance after use.
