"""Generated text DXFs only. No CAD installation, project data or network."""

from unittest.mock import patch

import ezdxf
import pytest

from scripts.cad_inventory import open_drawing
from scripts.scene_detect import cad_features


def drawing(
    tmp_path, *, version="R2004", codec="gbk", page=b"gb2312", layer="道路试验"
):
    path = tmp_path / "drawing.dxf"
    doc = ezdxf.new(version)
    doc.layers.add(layer)
    model = doc.modelspace()
    for y in (0, 6):
        model.add_line((0, y), (70, y), dxfattribs={"layer": layer})
    model.add_text("gb2312", dxfattribs={"layer": layer})
    if codec != "utf-8":
        doc.encoding = codec
    doc.saveas(path, encoding=codec)
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    old = b"ANSI_936" if codec == "gbk" else b"ANSI_1252"
    assert old in raw
    path.write_bytes(raw.replace(old, page, 1))
    return path


@pytest.mark.parametrize("version", ["R2000", "R2004"])
@pytest.mark.parametrize("page", [b"gb2312", b"GB2312"])
def test_detects_only_the_header_alias(tmp_path, version, page):
    path = drawing(tmp_path, version=version, page=page)
    original = path.read_bytes()
    doc, issues = open_drawing(path)
    assert path.read_bytes() == original
    assert "道路试验" in doc.layers
    assert doc.encoding == "gbk"
    assert "ANSI_936" in issues[0]
    assert doc.modelspace().query("TEXT")[0].dxf.text == "gb2312"
    roads = cad_features(doc, "Model", 1).finish()["道路"]
    assert len(roads) == 1
    assert roads[0]["等级"] == "较强" and roads[0]["净宽"] == 6


@pytest.mark.parametrize(
    "version,codec,page,layer",
    [
        ("R2007", "utf-8", b"gb2312", "道路试验"),
        ("R2018", "utf-8", b"GB2312", "道路试验"),
        ("R2004", "gbk", b"ANSI_936", "道路试验"),
        ("R2004", "cp1252", b"ANSI_1252", "Français"),
    ],
)
def test_preserves_standard_decoding_and_ignores_entity_text(
    tmp_path, version, codec, page, layer
):
    path = drawing(tmp_path, version=version, codec=codec, page=page, layer=layer)
    path.write_bytes(b"999\ngb2312\n" + path.read_bytes())
    original = path.read_bytes()
    doc, issues = open_drawing(path)
    assert not issues
    assert doc.modelspace()[0].dxf.layer == layer
    assert doc.modelspace().query("TEXT")[0].dxf.text == "gb2312"
    assert path.read_bytes() == original


def test_gb2312_appearing_before_version_and_recovery(tmp_path):
    path = drawing(tmp_path)
    raw = path.read_bytes()
    # Old converters may put the version at the end of HEADER.
    version = b"  9\n$ACADVER\n  1\nAC1018\n"
    assert version in raw
    raw = raw.replace(version, b"", 1).replace(
        b"  0\nENDSEC", version + b"  0\nENDSEC", 1
    )
    original = raw.replace(b"\n", b"\r\n")
    path.write_bytes(original)
    with patch.object(ezdxf, "readfile", side_effect=ezdxf.DXFStructureError):
        doc, issues = open_drawing(path)
    assert "道路试验" in doc.layers
    assert "恢复读取" in issues[-1]
    assert doc.modelspace().query("TEXT")[0].dxf.text == "gb2312"
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "source,replacement,reason",
    [
        (b"$ACADVER", b"$UNKNOWN", "图头版本"),
        (b"AC1018\n", b"AC1018\n  9\n$ACADVER\n  1\nAC1021\n", "图头版本"),
        (b"gb2312\n", b"gb2312\n  9\n$DWGCODEPAGE\n  3\nANSI_1252\n", "冲突"),
        ("道路试验".encode("gbk"), b"invalid\xff", "无法按 GBK 解码"),
    ],
)
def test_ambiguous_or_malformed_data_is_diagnostic(
    tmp_path, source, replacement, reason
):
    path = drawing(tmp_path)
    bad = path.read_bytes().replace(source, replacement, 1)
    path.write_bytes(bad)
    with pytest.raises(ValueError, match=reason):
        open_drawing(path)
    assert path.read_bytes() == bad
