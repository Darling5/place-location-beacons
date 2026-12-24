# 通用助手调用约定

明确要求高阶场景识图内测时，先按[场景调用步骤](scene.md)执行。

模型负责选择场景和整理已知字段。几何、点位和数量由本地程序生成。每次只读[一个示例](../examples/README.md)。不要把上一个项目的字段值、句柄或输出路径带到新任务。

```sh
python scripts/run.py "source.dxf" --task BL --rules "input.json" --out "output/plan.json"
```

JPG、PNG、PDF 先按[图片流程](../references/images.md)本地识图，证据不足才问实长。

纯实测 JSON 直接替换第一个路径并去掉 --rules。任务名按用户意图替换。退出码 0 表示计算完成，查看状态决定是否待核。退出码 2 的数量和结果均为 null。旧结果可能仍存在，只使用当前调用返回的路径。

| 错误代码 | 恢复动作 |
| --- | --- |
| ARGS、TASK | 核对任务与命令，禁止从新布点回退到清点 |
| FILE、DEPENDENCY | 检查路径、当前 Python 环境和 requirements.txt |
| JSON | 仅外围代码围栏、尾逗号可加 --repair 一次，查看修复记录。其他问题按行列修正输入副本 |
| DUPLICATE | 核对重复字段来源，不取最后一个覆盖 |
| SCHEMA | 用错误字段路径定位模板。只改确有依据的键名或类型，未知测量值保持缺失并报告 |
| PAGE | 按原图指定一页，重新导出该页底图，核对图幅及 DPI |
| CAD、SCALE | 核对真实图元、布局、原图版本和已知尺寸。不能用经验补比例 |
| COVERAGE、INPUT | 呈现具体失败原因，核对测点、安装面、遮挡、几何及同步。不能为了通过而放宽阈值 |

相同输入失败后禁止无条件重复调用。仅在修正了实际错误时重新计算。未完成时返回当前错误和缺少的资料。

输入使用 [JSON Schema](../schemas/input.schema.json)。标准输出最后一行遵循[响应约束](../schemas/response.schema.json)，详细结果另存。业务程序直接读取机器字段，避免从聊天文本提取数字。
