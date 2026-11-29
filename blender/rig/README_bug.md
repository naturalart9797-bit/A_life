# bug_v014 リグ

`bug_v014_rig.blend` は、`bug_v014.blend` に `rig_bug.py` を実行して作ったファイルです。

```
blender -b bug_v014.blend --python rig_bug.py -- bug_v014_rig.blend <butterfly_proboscis の親フォルダ>
```

画像は相対パス（`//../../texture/…`）のままなので、元ファイルと同じフォルダに置いてください。
メッシュの形・UV・マテリアル・カメラ・`TwistedSpear` には触っていません（レストポーズで元と同じ形）。

## 直したところ
- 骨の名前を整理（下の表）。アーマチュアは `bug_rig`
- 左側（`.L`）を右側（`.R`）にミラー
- 体幹（`hips`〜`head`）を x = 0 にそろえ、ロールを 0 に
- 手足・指・触角のロールは、曲がる面に合わせて計算（X 軸まわりの回転で曲がる）。翅は Z 軸が翅の面の法線
- 指は前腕の子になっていたので、手首（`hand`）の子に付け替え
- 前の口吻リグの残り（骨のない `proboscis.*` 頂点グループ、`MCH-proboscis_aim`、空のコレクション）を消して作り直し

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
| `proboscis_ctrl` | （アドオン） | 口吻。N パネルの `extend`（0 = 巻く / 1 = 伸びる）、`aim` |
| `proboscis.000〜059` | （アドオン） | 口吻の変形用（直接は回さない） |

左右とも `.L` / `.R` 付き。ボーンコレクション：`Root` `Torso` `Arms FK` `Fingers` `Legs FK` `IK` `Antennae` `Wings` `Proboscis`。

- **IK / FK の切り替え**：`foot_ik.L` などを選び、N パネル →「アイテム」→「プロパティ」の `ik_fk`（1 = IK、0 = FK）
- 口吻の目標は Empty `proboscis_target`（`bug_grp` 内、`bug_rig` の子）。花などに置くと先端がそこへ届きます

## ウェイト
- `body_geo`：体幹・腕・指・脚の骨だけで自動ウェイト。触角・翅・口の骨は入っていないので、それらを動かしても体は動きません
- `wing_geo1` / `wing_geo2`：左右それぞれ `wing.L` / `wing.R` に 100%
- `antena_geo`：触角の骨に沿って隣どうしでブレンド
- `eye_geo`：`head` に 100%
- `straw_geo`：butterfly_proboscis アドオンの「Rig This Mesh」（`head` の子、60 本、B-Bone）
- 自動ウェイトなので、ももの付け根など大きく曲げる所はウェイトペイントで整えてください。`rig_bug.py` を再実行するとウェイトは上書きされます
