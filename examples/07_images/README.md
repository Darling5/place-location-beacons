# 07 无标注平面图与两页 PDF

在技能根目录安装 requirements.txt 后运行。下面的命令只生成合成图，Windows 可把 python3 换成 python。

```sh
python3 scripts/make_image_demo.py
python3 scripts/run.py output/image-demo/yard.jpg --task 识图 --preview output/image-demo/scale.png
python3 scripts/run.py output/image-demo/two-pages.pdf --task 识图 --out output/image-demo/pages.json
python3 scripts/run.py output/image-demo/yard.png --task BL --rules examples/07_images/road.json --preview output/image-demo/bl.png --numbered output/image-demo/bl-id.png
python3 scripts/run.py output/image-demo/two-pages.pdf --task UWB --rules examples/07_images/uwb.json --preview output/image-demo/uwb.png --numbered output/image-demo/uwb-id.png
```

| 检查对象 | 预期结果 |
| --- | --- |
| JPG 和 PDF 第一页 | 设计值 20 px/m，按两个集装箱和三辆车估算，偏差在 2.5% 内 |
| PDF 第二页 | 两段带刻线的尺寸由本机 OCR 读取，约 10 px/m |
| [PNG 道路](road.json) | 交错初排 7 个，使用估算比例，待核 |
| [PDF 第 1 页 TOF](uwb.json) | 已知 48 米标定线，蓝1 色区，选址 3 台，待核 |

正式项目只参考字段结构。先按[识图说明](../../references/images.md)导出本页底图，核对比例和范围后填写自己的配置。若把示例净宽从 120 改成 200 像素，误差区间将跨过 10 米，程序会停止并要求复核。单独运行图片回归测试可用 `python3 -m pytest tests/test_images.py -q`，需安装 pytest。
