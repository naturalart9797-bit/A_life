"""
flower_v013 (ユーザーがウェイトを調整した版) → flower_v014 の更新

ウェイトは調整済みのものを変えない。やるのは以下だけ:
  1. 左半身のウェイトを右半身へミラー (.L → .R)。点々と塗り残された頂点があればそこだけ埋める
  2. 頭の IK: 頭の位置のコントローラー head_ctrl を動かすと首が曲がって頭がついてくる
  3. 回転のしやすさ: 回転の基準をローカルに / FK 骨は XYZ オイラー (各骨の X が主な曲げの軸)
  4. コントローラーを骨と重ならない向きに (hand_ik は手首から横、head_ctrl は頭の付け根から後ろ)
  5. 背骨: spine を曲げると上の背骨もついてくる / 背骨・首・頭に回転範囲の制限
  6. 親指は回転の制限を外す
  7. IK/FK の自動切り替え: FK の骨を選ぶと FK、IK のコントローラーを選ぶと IK に
     (今のポーズを引き継ぐので飛ばない)。ファイル内のスクリプト fairy_rig_ui.py で動く

使い方: blender -b flower_v013.blend --python update_v014.py -- flower_v014.blend
"""

import bpy
import sys
import math
from mathutils import Vector, kdtree

R = math.radians


def swap_side(name):
    if name.endswith('.L'):
        return name[:-2] + '.R'
    if name.endswith('.R'):
        return name[:-2] + '.L'
    return name


def mode(m):
    bpy.ops.object.mode_set(mode=m)


def set_active(o):
    for s in bpy.context.view_layer.objects:
        s.select_set(False)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)


# ================================================================ 1. ウェイト
def fill_holes(ob, arm, gap=0.3):
    """点々と塗り残された頂点 (周りの頂点すべてより gap 以上低い / ウェイトなし) だけを
    周りの平均で埋める。それ以外のウェイトには触らない"""
    me = ob.data
    deform = {b.name for b in arm.data.bones if b.use_deform}
    names = {g.index: g.name for g in ob.vertex_groups}
    nb = [[] for _ in me.vertices]
    for e in me.edges:
        a, b = e.vertices
        nb[a].append(b)
        nb[b].append(a)
    W = [{names[g.group]: g.weight for g in v.groups if names[g.group] in deform}
         for v in me.vertices]
    fixed = []
    for i, w in enumerate(W):
        if me.vertices[i].co.x < -1e-5 or not nb[i]:
            continue                                  # 右側はミラーで上書きするので左と中心だけ
        keys = set(w) | {k for j in nb[i] for k in W[j]}
        hole = sum(w.values()) < 1e-4
        for k in keys:
            ns = [W[j].get(k, 0.0) for j in nb[i]]
            if min(ns) - w.get(k, 0.0) > gap:
                hole = True
        if hole:
            for k in keys:
                avg = sum(W[j].get(k, 0.0) for j in nb[i]) / len(nb[i])
                if avg > 1e-4:
                    ob.vertex_groups[k].add([i], avg, 'REPLACE')
            fixed.append(i)
    return fixed


def mirror_weights(ob):
    me = ob.data
    kd = kdtree.KDTree(len(me.vertices))
    for v in me.vertices:
        kd.insert(v.co, v.index)
    kd.balance()
    names = {g.index: g.name for g in ob.vertex_groups}
    for g in list(names.values()):
        if swap_side(g) not in ob.vertex_groups:
            ob.vertex_groups.new(name=swap_side(g))
    n = miss = 0
    for v in me.vertices:
        if v.co.x >= -1e-5:
            continue
        co, idx, d = kd.find((-v.co.x, v.co.y, v.co.z))
        if d > 1e-5:
            miss += 1
            continue
        for g in list(v.groups):
            ob.vertex_groups[g.group].remove([v.index])
        for g in me.vertices[idx].groups:
            ob.vertex_groups[swap_side(names[g.group])].add([v.index], g.weight, 'REPLACE')
        n += 1
    return n, miss


# ================================================================ 2〜6. リグ
def add_bone(arm, name, head, tail, parent, roll_axis, coll):
    eb = arm.data.edit_bones.get(name) or arm.data.edit_bones.new(name)
    inv = arm.matrix_world.inverted()
    eb.head, eb.tail = inv @ Vector(head), inv @ Vector(tail)
    eb.align_roll(inv.to_3x3() @ Vector(roll_axis))
    eb.parent = arm.data.edit_bones[parent]
    eb.use_connect = False
    eb.use_deform = False
    bc = arm.data.collections.get(coll) or arm.data.collections.new(coll)
    bc.assign(eb)
    return eb


def follow_bone(arm, name, src, parent):
    """src と同じ位置・向きの隠し骨 (parent の子)。コントローラーの向きを src に渡すため"""
    eb = arm.data.edit_bones
    f = eb.get(name) or eb.new(name)
    f.head, f.tail, f.roll = eb[src].head.copy(), eb[src].tail.copy(), eb[src].roll
    f.parent = eb[parent]
    f.use_connect = False
    f.use_deform = False
    arm.data.collections['MCH'].assign(f)


def edit_rig(arm):
    set_active(arm)
    mode('EDIT')
    eb = arm.data.edit_bones
    W = arm.matrix_world
    inv = W.inverted()
    # 前の版の視線ターゲットが残っていれば消す
    for n in ('head_target', 'MCH-neck_target'):
        if n in eb:
            eb.remove(eb[n])
    # --- hand_ik: 手首から手の甲側へ横向き (手・指の骨と重ならない)
    for s in 'LR':
        hand = eb[f'hand.{s}']
        h_w = W @ hand.head
        y = (W.to_3x3() @ (hand.tail - hand.head)).normalized()
        side = y.cross(Vector((0, 0, 1))).normalized()
        if side.y < 0:
            side = -side
        ik = eb[f'hand_ik.{s}']
        ik.head = inv @ h_w
        ik.tail = inv @ (h_w + side * 0.07)
        ik.align_roll(inv.to_3x3() @ Vector((0, 0, 1)))
        follow_bone(arm, f'MCH-hand_ik.{s}', f'hand.{s}', f'hand_ik.{s}')
    # --- 頭の IK: 頭の付け根 (首の先) から後ろ向きのコントローラー
    head = eb['head']
    hh = W @ head.head
    add_bone(arm, 'head_ctrl', hh, hh + Vector((0, 0.12, 0)), 'torso', (0, 0, 1), 'Head IK')
    follow_bone(arm, 'MCH-head_ctrl', 'head', 'head_ctrl')
    mode('POSE')


def driver_from_prop(con, arm, prop):
    d = con.driver_add('influence').driver
    d.type = 'AVERAGE'
    v = d.variables.new()
    v.type = 'SINGLE_PROP'
    v.targets[0].id = arm
    v.targets[0].data_path = f'["{prop}"]'


def limit(pbone, x, y, z, name='limit'):
    remove_named(pbone, name)
    c = pbone.constraints.new('LIMIT_ROTATION')
    c.name = name
    c.owner_space = 'LOCAL'
    c.use_limit_x = c.use_limit_y = c.use_limit_z = True
    c.min_x, c.max_x = -R(x), R(x)
    c.min_y, c.max_y = -R(y), R(y)
    c.min_z, c.max_z = -R(z), R(z)
    c.use_transform_limit = True
    return c


def remove_named(pbone, *names):
    for c in list(pbone.constraints):
        if c.name in names:
            pbone.constraints.remove(c)


def pose_rig(arm):
    pb = arm.pose.bones
    # --- 手: 手の向きを持つ隠し骨をコピー
    for s in 'LR':
        pb[f'hand.{s}'].constraints['IK hand'].subtarget = f'MCH-hand_ik.{s}'
    # --- 回転: FK 骨は XYZ オイラー
    fk = ['spine', 'spine.001', 'chest', 'neck', 'head', 'torso', 'root', 'head_ctrl']
    fk += [f'{b}.{s}' for s in 'LR' for b in ('shoulder', 'upper_arm', 'forearm', 'hand',
                                              'hand_ik', 'arm_pole')]
    for n in fk:
        pb[n].rotation_mode = 'XYZ'
    # --- 背骨: spine を曲げると spine.001 / chest もついてくる
    for child, parent in (('spine.001', 'spine'), ('chest', 'spine.001')):
        p = pb[child]
        remove_named(p, 'spine follow')
        c = p.constraints.new('COPY_ROTATION')
        c.name = 'spine follow'
        c.target, c.subtarget = arm, parent
        c.mix_mode = 'ADD'
        c.owner_space = c.target_space = 'LOCAL'
        c.influence = 0.5
    # --- 回転範囲の制限 (X = 前後, Y = ねじり, Z = 左右)
    for n in ('spine', 'spine.001', 'chest'):
        limit(pb[n], 40, 35, 30)
    limit(pb['neck'], 45, 50, 35)
    limit(pb['head'], 55, 70, 40)
    # --- 頭の IK: head_ctrl の位置へ首が曲がり、頭は head_ctrl の向きになる
    for n in ('neck', 'head'):
        remove_named(pb[n], 'look at', 'head IK', 'head rot')
    arm['head_IK'] = 1.0
    arm.id_properties_ui('head_IK').update(
        min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
        description='1 = head_ctrl を動かすと首が曲がって頭がついてくる / 0 = 首と頭を回す (FK)')
    c = pb['neck'].constraints.new('IK')
    c.name = 'head IK'
    c.target, c.subtarget = arm, 'head_ctrl'
    c.chain_count = 1
    driver_from_prop(c, arm, 'head_IK')
    c = pb['head'].constraints.new('COPY_ROTATION')
    c.name = 'head rot'
    c.target, c.subtarget = arm, 'MCH-head_ctrl'
    driver_from_prop(c, arm, 'head_IK')
    # --- 親指は回転の制限を外す
    for s in 'LR':
        for k in (1, 2, 3):
            remove_named(pb[f'thumb.{k:02d}.{s}'], 'finger limit')


# ================================================================ 7. IK/FK 自動切り替え
UI_SCRIPT = r'''
"""fairy_rig: 骨を選ぶと IK / FK が自動で切り替わる
  FK の骨 (upper_arm / forearm / hand / neck / head) を選ぶ → FK (今のポーズを FK の骨に写す)
  IK のコントローラー (hand_ik / arm_pole / head_ctrl) を選ぶ → IK (コントローラーを今の位置へ)
fairy_rig のプロパティ auto_IK_FK を 0 にすると自動切り替えを止める"""
import bpy
from mathutils import Matrix, Vector

RIG = 'fairy_rig'
_state = {'last': None, 'busy': False}


def _ev(arm):
    return arm.evaluated_get(bpy.context.evaluated_depsgraph_get()).pose.bones


def _set_world(pb, m):
    pb.matrix = m
    bpy.context.view_layer.update()


def _to_fk(arm, chain, prop):
    if arm.get(prop, 0) < 0.5:
        return
    ep = _ev(arm)
    mats = [ep[n].matrix.copy() for n in chain]
    arm[prop] = 0.0
    bpy.context.view_layer.update()
    for n, m in zip(chain, mats):
        _set_world(arm.pose.bones[n], m)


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
    mid = (up + ha) / 2
    d = fo - mid
    if d.length < 1e-6:
        d = Vector((0, 1, 0))
    pole_pos = fo + d.normalized() * 0.25
    pm = ep[f'arm_pole.{s}'].matrix.copy()      # 評価済みデータは更新前に全部読んでおく
    pm.translation = pole_pos
    _set_world(pb[f'hand_ik.{s}'], hand_m @ rel.inverted())
    _set_world(pb[f'arm_pole.{s}'], pm)
    arm[prop] = 1.0


def _head_to_ik(arm):
    if arm.get('head_IK', 1) > 0.5:
        return
    ep = _ev(arm)
    bones = arm.data.bones
    rel = bones['head_ctrl'].matrix_local.inverted() @ bones['MCH-head_ctrl'].matrix_local
    _set_world(arm.pose.bones['head_ctrl'], ep['head'].matrix.copy() @ rel.inverted())
    arm['head_IK'] = 1.0


def on_update(scene, depsgraph=None):
    if _state['busy']:
        return
    arm = bpy.data.objects.get(RIG)
    ctx = bpy.context
    if arm is None or getattr(ctx, 'mode', '') != 'POSE' or ctx.object is not arm:
        _state['last'] = None
        return
    if arm.get('auto_IK_FK', 1) < 0.5:
        return
    act = arm.data.bones.active
    name = act.name if act else None
    if name == _state['last']:
        return
    _state['last'] = name
    if not name:
        return
    _state['busy'] = True
    try:
        for s in 'LR':
            if name in (f'upper_arm.{s}', f'forearm.{s}', f'hand.{s}'):
                _to_fk(arm, [f'upper_arm.{s}', f'forearm.{s}', f'hand.{s}'], f'IK_FK_{s}')
            elif name in (f'hand_ik.{s}', f'arm_pole.{s}'):
                _arm_to_ik(arm, s)
        if name in ('neck', 'head'):
            _to_fk(arm, ['neck', 'head'], 'head_IK')
        elif name == 'head_ctrl':
            _head_to_ik(arm)
    finally:
        _state['busy'] = False


def register():
    for h in list(bpy.app.handlers.depsgraph_update_post):
        if getattr(h, '__name__', '') == 'on_update' and h.__module__ == __name__:
            bpy.app.handlers.depsgraph_update_post.remove(h)
    bpy.app.handlers.depsgraph_update_post.append(on_update)


register()
'''


def install_ui(arm):
    t = bpy.data.texts.get('fairy_rig_ui.py') or bpy.data.texts.new('fairy_rig_ui.py')
    t.from_string(UI_SCRIPT)
    t.use_module = True        # ファイルを開いたときに自動で登録 (スクリプトの自動実行を許可した場合)
    arm['auto_IK_FK'] = 1.0
    arm.id_properties_ui('auto_IK_FK').update(
        min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
        description='1 = 骨を選ぶと IK/FK が自動で切り替わる / 0 = 手動 (IK_FK_L / IK_FK_R / head_IK)')


def main(out_path):
    fairy = bpy.data.objects['fairy_geo']
    arm = bpy.data.objects['fairy_rig']
    holes = fill_holes(fairy, arm)
    print(f'[v014] filled unpainted holes: {len(holes)} verts')
    n, miss = mirror_weights(fairy)
    print(f'[v014] mirrored weights to {n} right-side verts (unmatched {miss})')
    edit_rig(arm)
    pose_rig(arm)
    install_ui(arm)
    mode('OBJECT')
    bpy.context.scene.transform_orientation_slots[0].type = 'LOCAL'
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=True, relative_remap=False)
    print('[v014] saved', out_path)


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if len(argv) >= 2:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        main(argv[1])
    else:
        main(argv[0])
