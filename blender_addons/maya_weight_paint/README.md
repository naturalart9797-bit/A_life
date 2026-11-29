# Maya-style Weight Paint (Blender アドオン)

Maya の **Paint Skin Weights Tool** の操作感を Blender のウェイトペイントで再現するアドオンです。
Blender 4.2 以降 (5.0 で動作確認) 対応。

## インストール
1. `maya_weight_paint` フォルダを zip にする (`maya_weight_paint.zip`)
2. Blender: `編集 > プリファレンス > アドオン(エクステンション) > ▼ > ディスクからインストール` で zip を選択
3. 3D ビューの サイドバー (N) に **Maya Weights** タブが出ます

## 使い方
1. スキンメッシュ (Armature モディファイア付き) を選択
2. サイドバーの **Paint Skin Weights** ボタン (または `オブジェクト` メニュー) を押す
   → アーマチュアも同時に選択された状態でウェイトペイントに入り, 自動正規化が ON になります

## Maya との対応表
| Maya | このアドオン |
|---|---|
| Influences リスト (階層表示, ロック) | Influences リスト (階層ツリー / 🔒 / 検索 / 非デフォーム非表示) |
| Paint operation: Replace / Add / Scale / Smooth | 同じ 4 ボタン (Blender のブラシの Mix / Add / Multiply / Blur に自動切替) |
| Profile (Gaussian / Soft / Solid) | 同じ 3 種 (ブラシ減衰カーブに反映) |
| Value / Opacity | Value / Opacity スライダー + 0, 0.25, 0.5, 0.75, 1 のクイックボタン |
| Flood | Flood (選択頂点, マスク無しなら全頂点。ロックを尊重して他インフルエンスへ比例配分) |
| B + ドラッグ (ブラシサイズ) | **B** を押しながらドラッグ |
| N + ドラッグ (Value) | **Shift+B** を押しながらドラッグ (N はサイドバー切替のため) |
| (Opacity 調整) | **Ctrl+B** を押しながらドラッグ |
| U マーキングメニュー | **U** でパイメニュー (操作切替 / Value 0, 0.5, 1 / Flood) |
| インフルエンスの選択 | リストでクリック (ボーンも同時に選択) / **Ctrl+Shift+クリック** でカーソル下の最大インフルエンス |
| Color Ramp / Grayscale 表示 | Display: Blender / Grayscale / Color Ramp |
| Mirror Skin Weights | Mirror Skin Weights (X, 左右名入替) |
| Prune Small Weights | Prune (しきい値指定) |
| Normalize Weights | Normalize Weights |
| Hammer Skin Weights | Hammer (選択頂点を周囲の平均に) |
| Copy / Paste Vertex Weight | Copy / Paste (グループ名で対応するので別メッシュにも貼れる) |
| Max Influences | Limit (最大インフルエンス数) |
| Component Editor | Selected Vertex Weights パネル (選択頂点の平均ウェイト一覧) |

## Pose Test (塗りながら動かして確認)
サイドバーの **Pose Test** 欄で, アクティブなインフルエンス (リストで選んでいるボーン) をその場で回せます。
ウェイトペイントモードのまま回るので, 曲げた状態を見ながらそのまま塗り直せます。

| 操作 | 内容 |
|---|---|
| **R** | マウスを左右にドラッグして回転。X / Y / Z で軸切替, Ctrl で 5° スナップ, クリックで確定, 右クリック / Esc で元に戻す |
| Rotate X / Y / Z スライダー | 角度を数値で指定 |
| **Ctrl+R** (Start Swing) | 自動スイング: ボーンが往復し続けるので, 動いている状態を見ながら塗れる。もう一度押すと止まって元の角度に戻る |
| 0 → Angle / ± Angle | 片側に曲げる (ヒジ・ヒザ) / 両側に振る (肩・首) |
| Follow Active Influence | ON にするとリストや Ctrl+Shift+クリックでボーンを切り替えたとき, スイングするボーンも切り替わる |
| **Alt+R** | 全ボーンのポーズをリセット |
| Pose / Rest Position | ポーズ状態と初期状態を切り替えて比較 |

## 注意
- Display の Grayscale / Color Ramp は Blender のプリファレンス「ウェイトのカラーレンジ」を書き換えます。元に戻すには **Blender** を選んでください。
- Flood / Hammer / Copy / Paste で頂点を限定したいときは, ウェイトペイントの **頂点マスク** か編集モードで頂点を選択してください。
- ペイント中 (ブラシのストローク) の正規化は Blender 標準の「自動正規化」が担当します (ロックされたグループは変化しません)。
