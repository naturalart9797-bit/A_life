# 輪郭線をペン画らしく (flower_v032)

```
blender -b flower_v031.blend --python blender/ink/update_lines.py -- flower_v032.blend
```

コンポジットの黒い線（Filter.001 → Color Ramp.001 → Mix.002）だけを変えています。ほかのノードは v031 のままです。

1. **細く鋭く**
   - Filter.001（Kirsch）が線を拾う元を、Kuwahara の後の絵から Kuwahara の前の絵（Render Layers の Image）に
   - Color Ramp.001 の位置を 0.5 → 0.9 に（薄い線を消して、くっきり）
2. **シルエットを太く**
   - Depth → Minimum（上限 10000、空の無限大の Depth で計算が壊れないように）→ Filter（Kirsch）→ Divide（÷ Depth）→ Color Ramp（0.4 → 0.8）→ Dilate/Erode（Feather、2 ピクセル）
   - これと 1 の線の大きい方（Maximum）を Mix.002 の Factor へ
   - Depth を使うので、ビューレイヤーの Z パスをオンにしています

調整：内側の線の量は Color Ramp.001、シルエットの出方は新しい Color Ramp、シルエットの太さは Dilate/Erode の Size。

`compare_v031_v032.jpg`：上段 = いつものカメラ（左 v031、右 v032）、中段 = 近くのテスト用カメラの v031、下段 = 同じカメラの v032
