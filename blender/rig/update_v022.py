"""
flower_v021 → flower_v022 の更新

  1. 首と頭の連動 (頭を回すと首も回る) を外す。背骨の連動は v018 で外し済み
  2. IK/FK の切り替えを 3D ビューのサイドバー (N) →「Fairy Rig」タブのボタンに
     (左腕・右腕・頭それぞれにスライダーと「FK にする」「IK にする」。今のポーズを保ったまま切り替え)
     骨を選ぶと自動で切り替わる仕組み (タイマー) は外す

使い方: blender -b flower_v021.blend --python update_v022.py -- flower_v022.blend
"""

import bpy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402


def remove_neck_follow(arm):
    pb = arm.pose.bones
    removed = []
    for n in ('neck', 'head'):
        for c in list(pb[n].constraints):
            if c.name in ('follow head FK', 'follow head IK', 'spine follow', 'chest share'):
                removed.append(f'{n}:{c.name}')
                pb[n].constraints.remove(c)
    bones = [n for n in ('MCH-head_rot', 'MCH-neck_follow') if n in arm.data.bones]
    for n in bones:
        arm.pose.bones[n].driver_remove('rotation_euler')
    if bones:
        base.set_active(arm)
        base.mode('EDIT')
        for n in bones:
            arm.data.edit_bones.remove(arm.data.edit_bones[n])
        base.mode('POSE')
        removed += [f'bone {n}' for n in bones]
    return removed


UI_SCRIPT = r'''
"""Fairy Rig パネル: 3D ビューのサイドバー (N) →「Fairy Rig」
左腕・右腕・頭の IK / FK を切り替える。ボタンは今のポーズを保ったまま切り替える"""
import bpy
from mathutils import Vector

RIG = 'fairy_rig'
PARTS = {
    'ARM_L': ('左腕', 'IK_FK_L'),
    'ARM_R': ('右腕', 'IK_FK_R'),
    'HEAD': ('頭', 'head_IK'),
}


def _rig(context):
    ob = context.object
    if ob and ob.type == 'ARMATURE' and ob.name.startswith(RIG):
        return ob
    return bpy.data.objects.get(RIG)


def _ev(context, arm):
    return arm.evaluated_get(context.evaluated_depsgraph_get()).pose.bones


def _set(context, pb, m):
    pb.matrix = m
    context.view_layer.update()


def _key(context, arm, bones, prop):
    if not context.scene.tool_settings.use_keyframe_insert_auto:
        return
    f = context.scene.frame_current
    arm.keyframe_insert(f'["{prop}"]', frame=f)
    for n in bones:
        pb = arm.pose.bones[n]
        pb.keyframe_insert('location', frame=f)
        pb.keyframe_insert('rotation_euler' if pb.rotation_mode != 'QUATERNION'
                           else 'rotation_quaternion', frame=f)


def to_fk(context, arm, part):
    prop = PARTS[part][1]
    chain = (['neck', 'head'] if part == 'HEAD'
             else [f'{b}.{part[-1]}' for b in ('upper_arm', 'forearm', 'hand')])
    ep = _ev(context, arm)
    mats = [ep[n].matrix.copy() for n in chain]
    arm[prop] = 0.0
    context.view_layer.update()
    for n, m in zip(chain, mats):
        _set(context, arm.pose.bones[n], m)
    _key(context, arm, chain, prop)


def to_ik(context, arm, part):
    prop = PARTS[part][1]
    ep = _ev(context, arm)
    bones = arm.data.bones
    pb = arm.pose.bones
    if part == 'HEAD':
        rel = bones['head_ctrl'].matrix_local.inverted() @ bones['MCH-head_ctrl'].matrix_local
        m = ep['head'].matrix.copy() @ rel.inverted()
        arm[prop] = 1.0
        context.view_layer.update()
        _set(context, pb['head_ctrl'], m)
        _key(context, arm, ['head_ctrl'], prop)
        return
    s = part[-1]
    hand_m = ep[f'hand.{s}'].matrix.copy()
    rel = bones[f'hand_ik.{s}'].matrix_local.inverted() @ bones[f'MCH-hand_ik.{s}'].matrix_local
    up = ep[f'upper_arm.{s}'].head.copy()
    fo = ep[f'forearm.{s}'].head.copy()
    ha = ep[f'hand.{s}'].head.copy()
    pm = ep[f'arm_pole.{s}'].matrix.copy()
    d = fo - (up + ha) / 2
    if d.length < 1e-6:
        d = Vector((0, 1, 0))
    pm.translation = fo + d.normalized() * 0.25
    arm[prop] = 1.0
    context.view_layer.update()
    _set(context, pb[f'hand_ik.{s}'], hand_m @ rel.inverted())
    _set(context, pb[f'arm_pole.{s}'], pm)
    _key(context, arm, [f'hand_ik.{s}', f'arm_pole.{s}'], prop)


class FAIRY_OT_switch(bpy.types.Operator):
    """今のポーズを保ったまま IK / FK を切り替える"""
    bl_idname = 'fairy_rig.switch'
    bl_label = 'IK/FK 切り替え'
    bl_options = {'REGISTER', 'UNDO'}

    part: bpy.props.EnumProperty(items=[(k, v[0], '') for k, v in PARTS.items()])
    to: bpy.props.EnumProperty(items=[('FK', 'FK', ''), ('IK', 'IK', '')])

    def execute(self, context):
        arm = _rig(context)
        if arm is None:
            self.report({'ERROR'}, 'fairy_rig が見つかりません')
            return {'CANCELLED'}
        (to_fk if self.to == 'FK' else to_ik)(context, arm, self.part)
        return {'FINISHED'}


class FAIRY_PT_rig(bpy.types.Panel):
    bl_label = 'Fairy Rig'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Fairy Rig'

    @classmethod
    def poll(cls, context):
        return _rig(context) is not None

    def draw(self, context):
        arm = _rig(context)
        col = self.layout.column()
        for part, (label, prop) in PARTS.items():
            box = col.box()
            v = arm.get(prop, 0.0)
            box.label(text=f'{label}: {"IK" if v > 0.5 else "FK"}')
            box.prop(arm, f'["{prop}"]', text='IK ↔ FK', slider=True)
            row = box.row(align=True)
            op = row.operator('fairy_rig.switch', text='FK にする')
            op.part, op.to = part, 'FK'
            op = row.operator('fairy_rig.switch', text='IK にする')
            op.part, op.to = part, 'IK'


CLASSES = (FAIRY_OT_switch, FAIRY_PT_rig)


def register():
    # 前の版の自動切り替え (タイマー / ハンドラ) が残っていれば止める
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, '__name__', '') == 'on_update':
            bpy.app.handlers.depsgraph_update_post.remove(h)
    for c in CLASSES:
        try:
            bpy.utils.unregister_class(getattr(bpy.types, c.__name__))
        except Exception:
            pass
        bpy.utils.register_class(c)


register()
'''


def install_ui(arm):
    old = bpy.data.texts.get('fairy_rig_ui.py')
    if old:
        bpy.data.texts.remove(old)
    t = bpy.data.texts.new('fairy_rig_ui.py')
    t.from_string(UI_SCRIPT)
    t.use_module = True
    if 'auto_IK_FK' in arm:
        del arm['auto_IK_FK']


def main(out_path):
    arm = bpy.data.objects['fairy_rig']
    print('[v022] removed neck follow:', remove_neck_follow(arm))
    install_ui(arm)
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v022] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])
