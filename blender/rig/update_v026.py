"""
flower_v025 → flower_v026 の更新

ジンバルで回すと、触っていない軸に 0.00001° 程度の値が入る。これは Blender が回転を数値に
変換するときの浮動小数点の誤差で、リグの設定では消せない (全コントローラー 3 軸で確認: 最大 0.000009°)。
そこで「Fairy Rig」パネルに、この誤差を 0 にそろえるボタンを追加する。
  - 「値の誤差を整える」: 選択中の骨 (なければ全コントローラー) の回転を 0.0001° 単位、
    位置を 0.000001 単位に丸める (9.9999997° → 10°、-0.0000004° → 0°)
  - 「自動で整える」をオンにすると、操作のたびに選択中の骨を自動で丸める
リグの骨・コンストレイント・ウェイトは変えない。

使い方: blender -b flower_v025.blend --python update_v026.py -- flower_v026.blend
"""
import bpy
import sys

ADD = r'''

# ---------------------------------------------------------------- ジンバルの誤差を 0 に
import math as _math

ROT_DIGITS = 4        # 回転は 0.0001° 単位に丸める
LOC_DIGITS = 6        # 位置は 0.000001 単位に丸める


def clean_bones(bones):
    """ジンバルの誤差 (例: 9.9999997° / -0.0000004°) を丸めて 10° / 0° にする"""
    n = 0
    for pb in bones:
        if pb.rotation_mode in ('QUATERNION', 'AXIS_ANGLE'):
            continue
        r = pb.rotation_euler
        for i in range(3):
            v = _math.radians(round(_math.degrees(r[i]), ROT_DIGITS))
            if v == 0.0:
                v = 0.0                                   # -0 も 0 に
            if abs(v - r[i]) > 1e-12 or (r[i] == 0.0 and _math.copysign(1, r[i]) < 0):
                r[i] = v
                n += 1
        for i in range(3):
            v = round(pb.location[i], LOC_DIGITS) + 0.0
            if abs(v - pb.location[i]) > 1e-12:
                pb.location[i] = v
                n += 1
    return n


class FAIRY_OT_clean(bpy.types.Operator):
    """回転・位置の値をきれいに丸める (ジンバルで回したときの誤差を消す)"""
    bl_idname = 'fairy_rig.clean_values'
    bl_label = '値の誤差を整える'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = _rig(context)
        if arm is None:
            return {'CANCELLED'}
        sel = [p for p in arm.pose.bones if getattr(p, 'select', False)]
        bones = sel or [p for p in arm.pose.bones if p.custom_shape]
        n = clean_bones(bones)
        self.report({'INFO'}, f'{n} 個の値を整えました')
        return {'FINISHED'}


_busy = [False]


def _auto_clean(scene, depsgraph=None):
    if _busy[0]:
        return
    arm = bpy.data.objects.get(RIG)
    if arm is None or arm.mode != 'POSE' or not arm.get('auto_clean', 0):
        return
    _busy[0] = True
    try:
        clean_bones([p for p in arm.pose.bones if getattr(p, 'select', False)])
    finally:
        _busy[0] = False


class FAIRY_PT_clean(bpy.types.Panel):
    bl_label = 'ジンバルの誤差'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Fairy Rig'
    bl_parent_id = 'FAIRY_PT_rig'

    def draw(self, context):
        arm = _rig(context)
        col = self.layout.column()
        col.operator('fairy_rig.clean_values', icon='BRUSH_DATA')
        col.prop(arm, '["auto_clean"]', text='自動で整える', toggle=True)


def _register_clean():
    for c in (FAIRY_OT_clean, FAIRY_PT_clean):
        try:
            bpy.utils.unregister_class(getattr(bpy.types, c.__name__))
        except Exception:
            pass
        bpy.utils.register_class(c)
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, '__name__', '') == '_auto_clean':
            bpy.app.handlers.depsgraph_update_post.remove(h)
    bpy.app.handlers.depsgraph_update_post.append(_auto_clean)


_register_clean()
'''


def main(out_path):
    arm = bpy.data.objects['fairy_rig']
    t = bpy.data.texts['fairy_rig_ui.py']
    src = t.as_string()
    if 'FAIRY_OT_clean' not in src:
        t.from_string(src + ADD)
    t.use_module = True
    arm['auto_clean'] = 0
    arm.id_properties_ui('auto_clean').update(
        min=0, max=1, description='1 = 操作のたびに選択中の骨の値の誤差 (ジンバルで回したとき) を自動で整える')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v026] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])
