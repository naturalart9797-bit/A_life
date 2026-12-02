"""
テクスチャのパスを元の相対パス (//../../texture/…) に戻す

zip の中から .blend を直接開くと、Windows の一時フォルダ (AppData/Local/Temp) に展開され、
画像のパスがそこを指したまま保存されることがある。一時フォルダが消えるとテクスチャが表示されなくなるので、
そういうパスを元の相対パスに戻す。元の bug_v014.blend と同じフォルダに置けば表示される。

使い方:
  blender -b bug_v018_rig.blend --python fix_texture_paths.py -- bug_v018_rig.blend
"""
import bpy
import sys
import re

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None
TEXTURE_DIR = "//../../texture/"

for img in bpy.data.images:
    p = img.filepath.replace("\\", "/")
    if re.search(r"/AppData/Local/Temp/", p, re.I) and "/texture/" in p:
        new = TEXTURE_DIR + p.split("/texture/")[-1]
        print("[fix_texture_paths]", img.name, ":", img.filepath, "->", new)
        img.filepath = new

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
