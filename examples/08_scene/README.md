# 08 从场景识别到分图初排

在仓库根目录安装 requirements.txt。命令只生成虚构图纸和配置，Windows 可将 python3 换成 python。示例生成器每次重建自己的测试文件，内含与新图匹配的室内核对码。

```sh
python3 scripts/make_scene_demo.py
python3 scripts/run.py output/scene-demo/scene.dxf --beta-scene --task 识图 --rules output/scene-demo/frame.json --preview output/scene-demo/objects.png
python3 scripts/run.py output/scene-demo/scene.dxf --beta-scene --task BL --rules output/scene-demo/frame.json --preview output/scene-demo/road.png --numbered output/scene-demo/road-id.png --out output/scene-demo/road.json
python3 scripts/run.py output/scene-demo/scene.dxf --beta-scene --task BL --rules output/scene-demo/inside.json --preview output/scene-demo/indoor.png --out output/scene-demo/indoor.json
python3 scripts/run.py output/scene-demo/scene.dxf --beta-scene --task UWB --rules output/scene-demo/tof.json --preview output/scene-demo/uwb.png --out output/scene-demo/uwb.json
python3 scripts/run.py output/scene-demo/floor.png --beta-scene --task 识图 --rules output/scene-demo/scale.json --preview output/scene-demo/scan.png
python3 scripts/run.py output/scene-demo/floor.pdf --beta-scene --task BL --rules output/scene-demo/scale.json --preview output/scene-demo/pdf.png
```

| 合成 CAD | 预期 |
| --- | --- |
| 识图 | 两段路、两栋建筑、一条墙线、一处楼梯、一处楼层标注。管线排除 |
| 全景 BL | 6 米路交错 9 个，10 米路双侧 14 个，共 23 个 |
| 室内 BL | 示例楼一层沿内侧初排 8 个，换层与内部覆盖待核 |
| UWB | 识别到的墙线和两栋建筑的外边界加入障碍，TOF 选址 3 台 |

PNG 和 PDF 是另一张合成图。文字识别可能受中文字体与渲染影响，按识别结果独立复核，禁止跨图套编号。需要中文字体时将 BEACON_FONT 指向本机字体文件。详见[场景说明](../../references/scene.md)。
