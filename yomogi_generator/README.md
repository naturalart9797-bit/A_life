# Yomogi Generator (ヨモギ生成アドオン)

Blender でヨモギ (*Artemisia indica* var. *maximowiczii*) をプロシージャル生成するアドオンです。

## インストール
1. `Edit > Preferences > Add-ons` → 右上の ▼ → **Install from Disk...**
2. `yomogi_generator.zip` を選択し、有効化

対応: Blender 3.6 以降 (4.x / 5.x)

## 使い方
- `3D ビュー > Add (Shift+A) > Mesh > ヨモギ (Yomogi)`
- またはサイドバー (N キー) の **ヨモギ** タブから「春 / 夏 / 秋」ボタン
- 生成後、左下の「調整」パネルでシード・草丈・葉の切れ込み・色などを変更できます

## 主なパラメータ
| 項目 | 内容 |
|---|---|
| 季節 | 春 = 若芽とロゼット / 夏 = 成長 / 秋 = 円錐花序と頭花 |
| 茎の本数・広がり半径 | 地下茎で広がる群生の規模 |
| 裂片数・切れ込みの深さ・前傾・鋸歯 | 羽状深裂の葉の形 |
| 中肋の折れ・縁の反り・葉先の垂れ | 葉の立体感 |
| 下葉の枯れ | 下の葉を茶色く (シェーダー属性 `yomogi_dry`) |
| ディテール | 葉・茎のポリゴン密度 |

## マテリアル
- `Yomogi_Leaf`: 表は緑、裏は綿毛の銀白色 (Backfacing で切替) + Sheen + 透過
- `Yomogi_Stem`: 根元の紫褐色 → 先端の緑 (属性 `yomogi_h`)
- `Yomogi_Flower`: 頭花

メッシュ属性 `yomogi_h` / `yomogi_var` / `yomogi_dry` と UV を持つので、独自シェーダーにも流用できます。
