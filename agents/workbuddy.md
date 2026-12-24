# WorkBuddy 本地执行

明确要求高阶场景识图内测时，先按[场景调用步骤](scene.md)执行。

打开包含 SKILL.md 的技能根目录，按用户说的任务选一个模板。先用当前 Python 环境做一次自检。仅处理合成图时可以直接在工作区演练。

```sh
python scripts/check_examples.py 02_roads
```

正常结果是 BL 初排 17 个，状态待核。遇到缺包时运行 `python -m pip install -r requirements.txt`，再用同一个解释器重试。Mac 将 python 换成 python3。

## 可复制到新任务的指令

> 使用本地 place-location-beacons 技能。先读 SKILL.md。按用户目的选择 examples 中的一个目录，只参考该目录的 README 和对应配置。图片和 PDF 先按 07_images 运行识图，证据不足才补问实长。CAD 核对真实输入的空间、比例和来源句柄。运行 scripts/run.py，显式指定 --task。直接给出本次返回的答复、结果路径及待核项。不能运行时请说明原因。禁止提交图纸给在线转换器或把现场数据抄入聊天。缺失值不套用示例。

生产数据请在受控本机运行脚本。托管助手仅使用经允许分享的摘要，不能默认其聊天或终端回显属于本地。只给助手执行所需的最小范围。配置和结果用不同路径。

## 出错时

读取 `错误.代码` 和 `错误.字段`。按[统一恢复规则](generic.md)处理。使用 DeepSeek 时再采用[精简提示](deepseek.md)。这些文件是调用指南，不会修改 WorkBuddy 设置或自动切换模型。
