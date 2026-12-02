"""
flower_v014 (ユーザーが左半身のリグ・ウェイトを調整した版) → flower_v015 の更新

  1. 左半身の骨の位置・ロールを右半身にミラー (手の IK 用の隠し骨も手に合わせ直す)
  2. 左半身のウェイトを右半身にミラー (左・中心のウェイトは変えない。点々と塗り残しがあれば埋める)
  3. 指の連動: 骨ごとにヒンジ軸 (手のひら側へ曲がる軸) を求めて、その軸で .02/.03 をついてこさせる
     (親指は今のロールだとローカル Z、ほかの指は X)
  4. 首: 頭を回すと首も 30% 回る (FK で head を回しても、IK で head_ctrl を回しても)
  5. 背骨: chest を回すと spine / spine.001 / chest に 1/3 ずつ分かれて全体がやわらかく曲がる
  6. IK/FK の自動切り替えを、選択中の骨を 0.25 秒ごとに見る方式に (確実に切り替わる)

使い方: blender -b flower_v014.blend --python update_v015.py -- flower_v015.blend
"""

import bpy
import os
import sys
import math
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_v014 as base                          # noqa: E402  (ミラー・骨の追加などを再利用)

R = math.radians
FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')


# ================================================================ 1. 骨のミラー
def mirror_bones(arm):
    base.set_active(arm)
    base.mode('EDIT')
    eb = arm.data.edit_bones
    W = arm.matrix_world
    inv = W.inverted()
    M = lambda v: Vector((-v.x, v.y, v.z))
    n = 0
    for b in list(eb):
        if not b.name.endswith('.L') or b.name.startswith('MCH'):
            continue
        r = eb.get(b.name[:-2] + '.R')
        if r is None:
            continue
        z = (W.to_3x3() @ b.z_axis).normalized()
        r.head = inv @ M(W @ b.head)
        r.tail = inv @ M(W @ b.tail)
        r.align_roll(inv.to_3x3() @ M(z))
        n += 1
    # 手の IK の隠し骨は手と同じ位置・向きに
    for s in 'LR':
        h, f = eb[f'hand.{s}'], eb[f'MCH-hand_ik.{s}']
        f.head, f.tail, f.roll = h.head.copy(), h.tail.copy(), h.roll
    f = eb['MCH-head_ctrl']
    f.head, f.tail, f.roll = eb['head'].head.copy(), eb['head'].tail.copy(), eb['head'].roll
    base.mode('POSE')
    return n


def fix_pole_angles(arm):
    """骨を動かしたので、レストで腕がねじれない IK の pole_angle を計算し直す"""
    B = arm.data.bones
    out = {}
    for s in 'LR':
        up, fo, pole = B[f'upper_arm.{s}'], B[f'forearm.{s}'], B[f'arm_pole.{s}']
        axis = up.tail_local - up.head_local
        normal = (fo.tail_local - up.head_local).cross(pole.head_local - up.head_local)
        proj = normal.cross(axis)
        x = up.matrix_local.col[0].to_3d()
        ang = x.angle(proj)
        if x.cross(proj).angle(axis) < 1:
            ang = -ang
        arm.pose.bones[f'forearm.{s}'].constraints['IK'].pole_angle = ang
        out[s] = round(math.degrees(ang), 1)
    return out


# ================================================================ 3. 指の連動
def hinge_axis(arm, bone_name, s, finger):
    """手のひら側へ曲げるときの回転軸に一番近いローカル軸 ('X' or 'Z') と、その向き (+1/-1)"""
    B = arm.data.bones
    hand = B[f'hand.{s}']
    palm = -hand.matrix_local.col[2].to_3d().normalized()
    b = B[bone_name]
    d = (b.tail_local - b.head_local).normalized()
    if finger == 'thumb':
        tgt = B[f'middle.01.{s}'].head_local + palm * 0.01
        want = (tgt - b.tail_local).normalized()
    else:
        want = palm
    h = d.cross(want).normalized()
    x = h.dot(b.matrix_local.col[0].to_3d())
    z = h.dot(b.matrix_local.col[2].to_3d())
    return ('X', 1 if x > 0 else -1) if abs(x) >= abs(z) else ('Z', 1 if z > 0 else -1)


def finger_follow(arm):
    pb = arm.pose.bones
    report = {}
    for s in 'LR':
        for f in FINGERS:
            for k in (2, 3):
                me, par = f'{f}.{k:02d}.{s}', f'{f}.{k - 1:02d}.{s}'
                base.remove_named(pb[me], 'curl follow')
                pa, ps = hinge_axis(arm, par, s, f)
                ca, cs = hinge_axis(arm, me, s, f)
                c = pb[me].constraints.new('TRANSFORM')
                c.name = 'curl follow'
                c.target, c.subtarget = arm, par
                c.owner_space = c.target_space = 'LOCAL'
                c.map_from = c.map_to = 'ROTATION'
                c.from_rotation_mode = 'XYZ'
                lim = math.pi
                for ax in 'xyz':
                    setattr(c, f'from_min_{ax}_rot', -lim)
                    setattr(c, f'from_max_{ax}_rot', lim)
                    setattr(c, f'to_min_{ax}_rot', 0.0)
                    setattr(c, f'to_max_{ax}_rot', 0.0)
                # 親のヒンジ軸の回転 → 自分のヒンジ軸へ (向きをそろえる)
                sign = ps * cs
                setattr(c, f'map_to_{ca.lower()}_from', pa)
                setattr(c, f'to_min_{ca.lower()}_rot', -lim * sign)
                setattr(c, f'to_max_{ca.lower()}_rot', lim * sign)
                c.mix_mode_rot = 'ADD'
                c.influence = 0.8 if f == 'thumb' else 1.0
                # 制限より前に
                pb[me].constraints.move(len(pb[me].constraints) - 1, 0)
                report[me] = f'{pa}->{ca}{"+" if sign > 0 else "-"}'
    return report


# ================================================================ 4. 首 / 5. 背骨
def drive_rotation(arm, dst, src):
    """dst の回転 (XYZ) = src のポーズの回転値 (ドライバー。src の子でも循環しない)"""
    p = arm.pose.bones[dst]
    p.rotation_mode = 'XYZ'
    p.driver_remove('rotation_euler')
    for i in range(3):
        d = p.driver_add('rotation_euler', i).driver
        d.type = 'AVERAGE'
        v = d.variables.new()
        v.type = 'SINGLE_PROP'
        v.targets[0].id = arm
        v.targets[0].data_path = f'pose.bones["{src}"].rotation_euler[{i}]'


def add_mch(arm, name, src, parent):
    base.set_active(arm)
    base.mode('EDIT')
    base.follow_bone(arm, name, src, parent)
    base.mode('POSE')


def neck_and_spine(arm):
    pb = arm.pose.bones
    # ---- 首: 頭の回転の 30% を首にも
    add_mch(arm, 'MCH-head_rot', 'head', 'torso')           # FK 用: head の回転値をドライバーで写す (首の子にすると循環するので torso の子)
    drive_rotation(arm, 'MCH-head_rot', 'head')
    add_mch(arm, 'MCH-neck_follow', 'neck', 'head_ctrl')    # IK 用: head_ctrl と一緒に回る首の向き
    neck = pb['neck']
    base.remove_named(neck, 'follow head FK', 'follow head IK')
    c = neck.constraints.new('COPY_ROTATION')
    c.name = 'follow head FK'
    c.target, c.subtarget = arm, 'MCH-head_rot'
    c.mix_mode = 'ADD'
    c.owner_space = c.target_space = 'LOCAL'
    d = c.driver_add('influence').driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.name = 'ik'
    v.type = 'SINGLE_PROP'
    v.targets[0].id = arm
    v.targets[0].data_path = '["head_IK"]'
    d.expression = '0.3 * (1 - ik)'
    c = neck.constraints.new('COPY_ROTATION')
    c.name = 'follow head IK'
    c.target, c.subtarget = arm, 'MCH-neck_follow'
    d = c.driver_add('influence').driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.name = 'ik'
    v.type = 'SINGLE_PROP'
    v.targets[0].id = arm
    v.targets[0].data_path = '["head_IK"]'
    d.expression = '0.3 * ik'
    # 並び: limit → follow FK → follow IK → head IK
    order = ['limit', 'follow head FK', 'follow head IK', 'head IK']
    for i, nm in enumerate(order):
        idx = [c.name for c in neck.constraints].index(nm)
        neck.constraints.move(idx, i)

    # ---- 背骨: chest の回転を 3 本に 1/3 ずつ
    add_mch(arm, 'MCH-chest_rot', 'chest', 'torso')
    drive_rotation(arm, 'MCH-chest_rot', 'chest')
    for n in ('spine.001', 'chest'):
        base.remove_named(pb[n], 'spine follow')
    for n in ('spine', 'spine.001'):
        p = pb[n]
        base.remove_named(p, 'chest share')
        c = p.constraints.new('COPY_ROTATION')
        c.name = 'chest share'
        c.target, c.subtarget = arm, 'MCH-chest_rot'
        c.mix_mode = 'ADD'
        c.owner_space = c.target_space = 'LOCAL'
        c.influence = 1 / 3
        p.constraints.move(len(p.constraints) - 1, 0)
    ch = pb['chest']
    base.remove_named(ch, 'chest share')
    c = ch.constraints.new('TRANSFORM')
    c.name = 'chest share'
    c.target, c.subtarget = arm, 'MCH-chest_rot'
    c.owner_space = c.target_space = 'LOCAL'
    c.map_from = c.map_to = 'ROTATION'
    c.from_rotation_mode = 'XYZ'
    for ax in 'xyz':
        setattr(c, f'from_min_{ax}_rot', -math.pi)
        setattr(c, f'from_max_{ax}_rot', math.pi)
        setattr(c, f'map_to_{ax}_from', ax.upper())
        setattr(c, f'to_min_{ax}_rot', math.pi * 2 / 3)      # 自分の回転から 2/3 を引く
        setattr(c, f'to_max_{ax}_rot', -math.pi * 2 / 3)
    c.mix_mode_rot = 'ADD'
    ch.constraints.move(len(ch.constraints) - 1, 0)
    for n in ('MCH-head_rot', 'MCH-neck_follow', 'MCH-chest_rot'):
        arm.data.collections['MCH'].assign(arm.data.bones[n])


# ================================================================ 6. IK/FK 自動切り替え (タイマー)
UI_SCRIPT = r'''
"""fairy_rig: 骨を選ぶと IK / FK が自動で切り替わる (0.25 秒ごとに選択中の骨を確認)
  FK の骨 (upper_arm / forearm / hand / neck / head) を選ぶ → FK (今のポーズを FK の骨に写す)
  IK のコントローラー (hand_ik / arm_pole / head_ctrl) を選ぶ → IK (コントローラーを今の位置へ)
fairy_rig のプロパティ auto_IK_FK を 0 にすると自動切り替えを止める"""
import bpy
from mathutils import Vector

RIG = 'fairy_rig'
_state = {'last': None}


def _vl():
    vl = getattr(bpy.context, 'view_layer', None)
    return vl or bpy.context.scene.view_layers[0]


def _ev(arm):
    return arm.evaluated_get(_vl().depsgraph).pose.bones


def _update():
    _vl().update()


def _set_world(pb, m):
    pb.matrix = m
    _update()


def _to_fk(arm, chain, prop):
    if arm.get(prop, 0) < 0.5:
        return
    ep = _ev(arm)
    want = [ep[n].matrix.copy() for n in chain]
    arm[prop] = 0.0
    _update()
    pbs = [arm.pose.bones[n] for n in chain]
    # 連動 (首が頭についてくる等) があっても合うように数回合わせ込む
    cur = [m.copy() for m in want]
    for _ in range(30):
        done = True
        for i, n in enumerate(chain):              # 根元から順に 1 本ずつ合わせる
            _set_world(pbs[i], cur[i])
            got = _ev(arm)[n].matrix
            err = want[i].to_quaternion() @ got.to_quaternion().inverted()
            if err.angle > 1e-4:
                done = False
                m = err.to_matrix().to_4x4() @ cur[i].to_3x3().to_4x4()
                m.translation = cur[i].translation
                cur[i] = m
        if done:
            break
    for p, m in zip(pbs, cur):
        _set_world(p, m)


def _head_to_fk(arm):
    """頭: IK → FK。FK では首が頭の回転に 30% ついてくるので、その分を首から引いておく"""
    if arm.get('head_IK', 0) < 0.5:
        return
    ep = _ev(arm)
    want_n, want_h = ep['neck'].matrix.copy(), ep['head'].matrix.copy()
    pb = arm.pose.bones
    fol = pb['neck'].constraints.get('follow head FK')
    arm['head_IK'] = 0.0
    if fol:
        fol.mute = True
    _update()
    _set_world(pb['neck'], want_n)
    _set_world(pb['head'], want_h)
    if fol:
        fol.mute = False
        w = 0.3
        bn, bh = pb['neck'].rotation_euler, pb['head'].rotation_euler
        pb['neck'].rotation_euler = (bn[0] - w * bh[0], bn[1] - w * bh[1], bn[2] - w * bh[2])
    _update()


def _arm_to_ik(arm, s):
    prop = f'IK_FK_{s}'
    if arm.get(prop, 1) > 0.5:
        return
    ep = _ev(arm)
    pb = arm.pose.bones
    bones = arm.data.bones
    hand_m = ep[f'hand.{s}'].matrix.copy()
    rel = bones[f'hand_ik.{s}'].matrix_local.inverted() @ bones[f'MCH-hand_ik.{s}'].matrix_local
    up, fo, ha = (ep[f'upper_arm.{s}'].head.copy(), ep[f'forearm.{s}'].head.copy(),
                  ep[f'hand.{s}'].head.copy())
    pm = ep[f'arm_pole.{s}'].matrix.copy()
    d = fo - (up + ha) / 2
    if d.length < 1e-6:
        d = Vector((0, 1, 0))
    pm.translation = fo + d.normalized() * 0.25
    _set_world(pb[f'hand_ik.{s}'], hand_m @ rel.inverted())
    _set_world(pb[f'arm_pole.{s}'], pm)
    arm[prop] = 1.0
    _update()


def _head_to_ik(arm):
    if arm.get('head_IK', 1) > 0.5:
        return
    ep = _ev(arm)
    bones = arm.data.bones
    rel = bones['head_ctrl'].matrix_local.inverted() @ bones['MCH-head_ctrl'].matrix_local
    m = ep['head'].matrix.copy() @ rel.inverted()
    _set_world(arm.pose.bones['head_ctrl'], m)
    arm['head_IK'] = 1.0
    _update()


def tick():
    try:
        arm = bpy.data.objects.get(RIG)
        if arm is None or arm.mode != 'POSE' or arm.get('auto_IK_FK', 1) < 0.5:
            _state['last'] = None
            return 0.25
        act = arm.data.bones.active
        pbn = arm.pose.bones.get(act.name) if act else None
        sel = getattr(pbn, 'select', None)            # Blender 5: 選択はポーズボーン側
        if sel is None:
            sel = getattr(act, 'select', True)
        name = act.name if act and sel else None
        if name == _state['last']:
            return 0.25
        _state['last'] = name
        if not name:
            return 0.25
        for s in 'LR':
            if name in (f'upper_arm.{s}', f'forearm.{s}', f'hand.{s}'):
                _to_fk(arm, [f'upper_arm.{s}', f'forearm.{s}', f'hand.{s}'], f'IK_FK_{s}')
            elif name in (f'hand_ik.{s}', f'arm_pole.{s}'):
                _arm_to_ik(arm, s)
        if name in ('neck', 'head'):
            _head_to_fk(arm)
        elif name == 'head_ctrl':
            _head_to_ik(arm)
    except Exception as e:                      # 失敗しても Blender の操作は止めない
        print('fairy_rig_ui:', e)
    return 0.25


def register():
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, '__name__', '') == 'on_update':
            bpy.app.handlers.depsgraph_update_post.remove(h)
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=0.25, persistent=True)


register()
'''


def install_ui(arm):
    t = bpy.data.texts.get('fairy_rig_ui.py') or bpy.data.texts.new('fairy_rig_ui.py')
    t.from_string(UI_SCRIPT)
    t.use_module = True
    if 'auto_IK_FK' not in arm:
        arm['auto_IK_FK'] = 1.0


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    print('[v015] mirrored bones:', mirror_bones(arm))
    print('[v015] IK pole angles:', fix_pole_angles(arm))
    holes = base.fill_holes(fairy, arm)
    print(f'[v015] filled unpainted holes: {len(holes)} verts')
    n, miss = base.mirror_weights(fairy)
    print(f'[v015] mirrored weights to {n} right-side verts (unmatched {miss})')
    print('[v015] finger follow axes:', finger_follow(arm))
    neck_and_spine(arm)
    install_ui(arm)
    base.mode('OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v015] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])
