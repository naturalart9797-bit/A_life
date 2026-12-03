"""
コントローラー (カーブの形が付いた骨) の回転モードをクォータニオン → オイラー (XYZ) にする
アニメーションでポーズを付けるとき、ジンバルで 1 つの軸を回すとその軸の値だけが変わるように

使い方:
  blender -b bug_v022_rig.blend --python rig_bug_euler.py -- bug_v022_rig.blend

- 今のポーズの向きは変えずに値を変換する
- クォータニオンでキーが打たれている骨はそのまま (ログに出す。キーを変換するには別の手順が必要)
"""
import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None
ORDER = "XYZ"   # Y (骨の長さ方向のひねり) を真ん中に: ひねりは少ないのでジンバルロックが起きにくい

arm = bpy.data.objects["bug_rig"]
keyed = set()
ad = arm.animation_data
if ad and ad.action:
    for layer in ad.action.layers:
        for st in layer.strips:
            for cb in st.channelbags:
                for fc in cb.fcurves:
                    if fc.data_path.endswith("rotation_quaternion") and '"' in fc.data_path:
                        keyed.add(fc.data_path.split('"')[1])

changed, skipped = [], []
for p in arm.pose.bones:
    if p.custom_shape is None or p.rotation_mode != "QUATERNION":
        continue
    if p.name in keyed:
        skipped.append(p.name)
        continue
    q = p.rotation_quaternion.copy()
    p.rotation_mode = ORDER
    p.rotation_euler = q.to_euler(ORDER)
    changed.append(p.name)
print("[rig_bug_euler] to", ORDER, ":", len(changed), "bones")
if skipped:
    print("[rig_bug_euler] skipped (quaternion keys):", skipped)

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
