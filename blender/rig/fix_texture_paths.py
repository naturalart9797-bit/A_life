"""
テクスチャのパスを元の場所 (絶対パス) に戻す

元の flower_v008.blend はテクスチャを //../../texture/ (相対パス) で参照していた。
元の .blend は E:/creature/flower/blender/flower/ にあったので、実際の場所は E:/creature/flower/texture/。
ダウンロードフォルダなど別の場所で開くと相対パスがずれる (C:/Users/texture/ など) ので、
どこで開いても見つかるよう絶対パスにする。

使い方: blender -b in.blend --python fix_texture_paths.py -- out.blend [テクスチャのフォルダ]
"""

import bpy
import os
import sys

DEFAULT_DIR = 'E:/creature/flower/texture/'


def fix(tex_dir=DEFAULT_DIR):
    tex_dir = tex_dir.replace('\\', '/').rstrip('/') + '/'
    changed = []
    for img in bpy.data.images:
        if img.source not in ('FILE', 'TILED') or img.packed_file:
            continue
        name = os.path.basename(img.filepath.replace('\\', '/'))
        new = tex_dir + name
        if img.filepath != new:
            img.filepath = new
            changed.append((img.name, new))
    return changed


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    out = argv[0]
    for name, path in fix(argv[1] if len(argv) > 1 else DEFAULT_DIR):
        print('[tex]', name, '->', path)
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True, relative_remap=False)
    print('[tex] saved', out)
