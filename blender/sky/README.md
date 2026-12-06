# 空の雲 (flower_v032)

```
blender -b flower_v031.blend --python blender/sky/add_clouds.py -- flower_v032.blend
```

## コレクション `Clouds`

| 名前 | 役割 |
|---|---|
| `cloud_volume` | 雲の箱（マテリアル `cloud_mtl`） |
| `cloud_sun` | 雲だけを照らす太陽（ライトリンク）。Sky Texture の太陽に向きと色を合わせてある |
| `cloud_hole` | この Empty の中は雲が消える。カメラ → 花の視線に沿って置いてある |

## `cloud_mtl` の調整

| ノード | 内容 |
|---|---|
| Noise Texture の Scale | 雲の大きさ（小さいほど大きい） |
| Map Range「量」の From Min | 雲の量（下げると増える） |
| Multiply「濃さ」 | 雲の濃さ |
| Float Curve「高さ」 | 箱の下 → 上の雲のできにくさ。底はゆるやかにして、直線で切れないようにしてある |

風（Mapping の Location X）と形の変化（Noise の W）はフレームのドライバーです。

## コンポジット

ルックは v031 と同じです。空（背景）にだけ黒い輪郭線を出さないため、次だけ足しています。物のふちの線はそのままです。

Render Layers の Depth → Math（Less Than 100000 = 物がある所）→ Dilate/Erode（Size 8：物のふちから 8 ピクセルは線を残す）を、Color Ramp.001 の出力に Multiply で掛けて Mix.002 の Factor へ。Depth を使うため、ビューレイヤーの Z パスをオンにしています。
