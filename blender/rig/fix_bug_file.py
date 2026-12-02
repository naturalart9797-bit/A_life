"""
bug ファイルの修正 (テクスチャのパス・リグの位置)

1. テクスチャ: 画像のパスを TEXTURE_DIR (E:/creature/flower/texture/) の同じ名前のファイルに付け替える
   (zip から直接開いたときに Windows の一時フォルダを指したまま保存されていたため)
2. 位置: bug_rig オブジェクトを原点に戻す (v015 で上に 0.122 ずれていて、足が地面から浮いていた)
   メッシュは bug_rig の子なので一緒に戻る。カメラ・TwistedSpear はそのまま

使い方:
  blender -b bug_v018_rig.blend --python fix_bug_file.py -- bug_v018_rig.blend [テクスチャのフォルダ]
"""
import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_PATH = argv[0] if argv else None
TEXTURE_DIR = (argv[1] if len(argv) > 1 else "E:/creature/flower/texture").replace("\\", "/").rstrip("/") + "/"

for img in bpy.data.images:
    if img.source not in {"FILE", "TILED"} or not img.filepath:
        continue
    name = img.filepath.replace("\\", "/").split("/")[-1]
    new = TEXTURE_DIR + name
    if img.filepath != new:
        print("[fix_bug_file]", img.name, ":", img.filepath, "->", new)
        img.filepath = new

rig = bpy.data.objects["bug_rig"]
if rig.location.length > 1e-6:
    print("[fix_bug_file] bug_rig location", tuple(rig.location), "-> (0, 0, 0)")
    rig.location = (0, 0, 0)

if OUT_PATH:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_PATH, relative_remap=False)
