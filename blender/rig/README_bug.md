# bug_v014 リグ

`bug_v014_rig.blend` は、`bug_v014.blend` に `rig_bug.py` を実行して作ったファイルです。

```
blender -b bug_v014.blend --python rig_bug.py -- bug_v014_rig.blend
```
アドオンは不要です。

画像は相対パス（`//../../texture/…`）のままなので、元ファイルと同じフォルダに置いてください。
メッシュの形・UV・マテリアル・カメラ・`TwistedSpear` には触っていません（レストポーズで元と同じ形）。

## 直したところ
- 骨の名前を整理（下の表）。アーマチュアは `bug_rig`
- 左側（`.L`）を右側（`.R`）にミラー
- 体幹（`hips`〜`head`）を x = 0 にそろえ、ロールを 0 に
- 手足・指・触角のロールは、曲がる面に合わせて計算（X 軸まわりの回転で曲がる）。翅は Z 軸が翅の面の法線
- 指は前腕の子になっていたので、手首（`hand`）の子に付け替え
- 前の口吻リグの残り（骨のない `proboscis.*` 頂点グループ、`MCH-proboscis_aim`、空のコレクション）を消して、アドオンを使わないリグで作り直し

## 骨
| 骨 | 元の名前 | 操作 |
|---|---|---|
| `root` | （追加） | 全体の移動（足元） |
| `hips` `spine.01` `spine.02` `chest` `neck` `head` | root_bone / spine1_bone / spine2_bone / spine1 / neck_bone / head_bone | 体幹 FK。`hips` は移動も可（IK の足は地面に残る） |
| `clavicle` `upper_arm` `forearm` `hand` | shoulder / shoulder_bone / arm_bone / arm_bone.001 | 腕 FK |
| `finger1.01〜03`（内側）`finger2.01〜03`（外側） | hand1a〜c / hand2a〜c | 指 FK |
| `thigh` `shin` `foot` `toe` | leg_bone / knee_bone / ankle_bone / toe_bone | 脚 FK |
| `foot_ik` `knee_pole` | （追加） | 脚の IK（足首の位置と向き / ひざの向き） |
| `hand_ik` `elbow_pole` | （追加） | 腕の IK（手首の位置と向き / ひじの向き） |
| `antenna.01〜10` | antena1〜10_bone | 触角 |
| `wing` | wing_bone | 翅（X 回転 = 羽ばたき、Y 回転 = ひねり） |
| `proboscis_base` | （追加） | 口の付け根。回すと口全体の向きが変わる |
| `proboscis_uncoil` | （追加） | ほどくスライダー（口の前の小さい骨）。G → Y で 0〜0.05 動かすと根元から順にほどけて伸びる |
| `proboscis_bend.01〜04` | （追加） | 口を 4 区間に分けた曲げ。X 回転 = 巻く向きに曲げる、Z 回転 = 横に曲げる |
| `proboscis.01〜51` | （追加） | 口の変形用。全部同じ長さの B-Bone（ドライバーで動くので直接は回さない） |

左右とも `.L` / `.R` 付き。ボーンコレクション：`Root` `Torso` `Arms FK` `Fingers` `Legs FK` `IK` `Antennae` `Wings` `Proboscis` `Proboscis Deform`。

- **IK / FK の切り替え**：`foot_ik.L` などを選び、N パネル →「アイテム」→「プロパティ」の `ik_fk`（1 = IK、0 = FK）

## 口（ほどいて伸ばす）
- **ほどく**：`proboscis_uncoil` を選んで G → Y。0 で元の巻いた形、0.05 で伸びきる（それ以上・横には動かない）。キーを打てばアニメーションになります
- 根元から先端へ、ほどける境目が波のように進みます。伸びきっても少しだけ反りが残ります
- **曲げ**：`proboscis_bend.01`（根元側）〜`04`（先端側）を R → X / R → Z。その区間の骨に均等に分配されるので、なめらかに曲がります。ほどく途中でも使えます
- **向き**：`proboscis_base` を回す
- **しくみ**：変形用の骨 51 本は、メッシュの筒の中心線（輪の中心）に沿って全部同じ長さで並べ、16 分割の B-Bone（ベンディボーン）にしています。骨 1 本が両隣に合わせて曲線で曲がるので、関節で折れません。各骨の回転はドライバー（Simple Expression。スクリプトの自動実行は不要）で、`proboscis_uncoil` の位置と `proboscis_bend` の回転から計算しています
- 調整用の値（`rig_bug.py` の「9. 口」の先頭にある `PROB_…` など）：骨 1 本の最大の曲がり（本数を決める）、B-Bone の分割数、曲げコントロールの数、伸ばしたときの反り、ほどける境目の幅、スライダーの移動量

## ウェイト
- `body_geo`：体幹・腕・指・脚の骨だけで自動ウェイト。触角・翅・口の骨は入っていないので、それらを動かしても体は動きません
- `wing_geo1` / `wing_geo2`：左右それぞれ `wing.L` / `wing.R` に 100%
- `antena_geo`：触角の骨に沿って隣どうしでブレンド
- `eye_geo`：`head` に 100%
- `straw_geo`：`proboscis.01〜51` に、筒に沿った位置で 1 本ずつ 100%（B-Bone どうしがなめらかにつなぐ）
- 自動ウェイトなので、ももの付け根など大きく曲げる所はウェイトペイントで整えてください。`rig_bug.py` を再実行するとウェイトは上書きされます
