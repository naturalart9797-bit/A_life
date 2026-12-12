# Moon Generator (Blender add-on)

Procedural moon: craters (power-law sizes, rims, flat floors, central peaks),
dark maria (seas), bright ray systems from young craters, lunar material,
and optional sun / camera / black sky for moon phases.

## Install
Edit > Preferences > Add-ons > Install... > `moon_generator.zip` > enable "Moon Generator".
(Blender 3.6 / 4.x)

## Use
- 3D Viewport: `Shift+A` > Mesh > **Moon**, or Sidebar (N) > Moon > Add Moon
- Change parameters in the "Adjust Last Operation" panel (F9)

| Parameter | Meaning |
|---|---|
| Radius / Subdivisions | size / mesh detail (icosphere 3-8) |
| Seed | different moon |
| Craters, Min/Max Size, Depth | crater count, angular size range, depth |
| Young Craters (Rays) | fraction of craters with bright rays |
| Maria Amount / Scale / Depth | dark sea coverage, size, depth |
| Phase Angle | 0 = full, 90 = half, 180 = new moon |

Mesh attributes `moon_height`, `moon_maria`, `moon_rays` are stored on the
mesh and used by the material (Attribute nodes).
