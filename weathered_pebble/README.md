# Weathered Pebble Generator (風化石ジェネレーター)

Blender 3.6+ / 4.x / 5.x add-on that generates weathered pebbles and stones.

## Install
Edit > Preferences > Add-ons > Install from Disk... > `weathered_pebble.zip` and enable it.

## Use
- 3D Viewport > Add (Shift+A) > Mesh > **Weathered Pebble**
- or Sidebar (N) > **Pebble** tab > Single Pebble / Scatter 20
- Adjust all parameters in the "Adjust Last Operation" panel (F9).

## Parameters
- **Preset**: Rugged rock (default look) / River / Beach / Field stone / Limestone
- **Seed / Count / Spread**: variation and scattering on the ground (3D cursor height)
- **Shape**: Elongation, Thickness, Lumpiness, Fracture Facets (count, depth, irregularity), Chips
- **Weathering**: Body Erosion, Edge Rounding (of fracture edges), Pits (dissolution holes), Surface Grain
- **Material**: base color, mottling, speckles, cavity dirt, edge wear, soil dust on top faces, lichen, bump
  (uses the `Weathering` color attribute: R = cavity, G = convex edges)
