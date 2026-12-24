"""Local JSON contracts. Do not coerce measurements or fetch external schemas."""

from functools import lru_cache
import json
from pathlib import Path
import re


class InputError(ValueError):
    def __init__(self, code, path, hint):
        super().__init__(f"{path} {hint}")
        self.detail = {"代码": code, "字段": path, "建议": hint}


@lru_cache(maxsize=None)
def validator(mode):
    from jsonschema import Draft202012Validator

    name = "response" if mode == "response" else "input"
    spec = json.loads(
        (Path(__file__).resolve().parents[1] / "schemas" / (name + ".schema.json")).read_text(
            encoding="utf-8"
        )
    )
    if mode != "response":
        spec.pop("oneOf")
        spec["$ref"] = "#/$defs/" + mode
    return Draft202012Validator(spec)


def validate(mode, data):
    error = next(validator(mode).iter_errors(data), None)
    if not error:
        return
    path = "$" + "".join(f"[{k}]" if isinstance(k, int) else "." + k for k in error.absolute_path)
    code = "SCHEMA"
    field = error.validator
    value = error.validator_value
    if field == "required":
        key = next(k for k in value if k not in error.instance)
        path += "." + key
        hint = "缺少必填字段，请从已确认资料补入"
    elif field == "additionalProperties":
        unknown = set(error.instance) - set(error.schema["properties"])
        path += "." + sorted(unknown)[0]
        hint = "未知字段，请核对字段名，勿删除未识别的现场约束"
    elif field in ("oneOf", "anyOf"):
        keys = [opt["required"][0] for opt in value if opt.get("required")]
        hint = ("只填一种" if field == "oneOf" else "至少填写一种") + "，可选 " + "、".join(keys)
    elif field == "dependentRequired":
        key = next(k for k in value if k in error.instance and any(v not in error.instance for v in value[k]))
        hint = key + " 还需提供 " + "、".join(value[key])
    elif field == "enum":
        hint = "请使用 " + "、".join(map(str, value))
    elif field == "type":
        hint = "请按要求提供 " + str(value) + "，不得增添单位或说明文字"
    elif field in ("minimum", "maximum", "exclusiveMinimum", "minItems", "maxItems"):
        hint = (
            {
                "minimum": "最小值",
                "maximum": "最大值",
                "exclusiveMinimum": "必须大于",
                "minItems": "至少需要的项数",
                "maxItems": "最多允许的项数",
            }[field]
            + " "
            + str(value)
        )
    else:
        hint = "请核对输入模板及互斥字段"
    raise InputError(code, path, hint)


def clean(text, log):
    """Only unwrap a single JSON fence and remove trailing commas outside strings."""
    match = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n\s*```\s*", text, re.S | re.I)
    if match:
        text = match.group(1)
        log.append("去除外层代码围栏")
    # Skip complete JSON strings, including escaped quotes, before matching a trailing comma.
    changed = False

    def replace(m):
        nonlocal changed
        if m[0] == "," and not text[: m.start()].rstrip().endswith(("[", "{", ":", ",")):
            changed = True
            return ""
        return m[0]

    text = re.sub(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])', replace, text)
    if changed:
        log.append("去除末尾多余逗号")
    return text


def diagnosis(exc):
    if isinstance(exc, InputError):
        return exc.detail
    if isinstance(exc, json.JSONDecodeError):
        return {
            "代码": "JSON",
            "字段": f"第{exc.lineno}行第{exc.colno}列",
            "建议": "检查 JSON 语法。仅围栏或尾逗号问题可用 --repair 重试一次",
        }
    message = str(exc)
    code = "INPUT"
    hint = "按报错核对源数据，勿修改现场数值以绕过校验"
    if isinstance(exc, ImportError):
        code, hint = "DEPENDENCY", "使用当前 Python 安装 requirements.txt"
    elif isinstance(exc, OSError):
        code, hint = "FILE", "检查本地文件路径及读写权限"
    elif "同步" in message or "可视" in message:
        code, hint = "COVERAGE", "复核遮挡、距离、站址和同步拓扑，禁止自动降低维度"
    elif "单位" in message or "比例" in message:
        code, hint = "SCALE", "用已知尺寸核实比例并确认图纸空间"
    elif "重复字段" in message:
        code, hint = "DUPLICATE", "同名字段只保留已确认的一项，禁止自动覆盖"
    return {"代码": code, "字段": "$", "建议": hint}
