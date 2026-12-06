# 輪郭線を Line Art に (flower_v032)

```
blender -b flower_v031.blend --python blender/lineart/add_lineart.py -- flower_v032.blend
```

- オブジェクト `LineArt`（シーンの Line Art）を足した。メッシュの形から線を作るので、線はなめらかで、空には線が出ない
- 線の太さ：`LineArt` のモディファイアー → Line Art の「半径」（0.15）。Blender 単位なので、カメラが近づくと線は太くなる。カメラを近づけたショットでは小さくする
- コンポジット：黒い輪郭線を混ぜる `Mix.002` の Factor を、`Color Ramp.001`（Kirsch）から Line Art の線（Render Layers の Grease Pencil パス → Separate Color の Alpha）につなぎ替えた。線は今までの輪郭線と同じ所（Kuwahara の後、霞の前）に黒く入る。ほかのノードは v031 のまま
