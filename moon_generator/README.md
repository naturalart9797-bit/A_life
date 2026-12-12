# Moon Generator (Blender add-on)

Realistic procedural moon. The add-on only creates the moon object
(no lights, camera or world are added).

## What it generates
- Height + albedo maps (equirectangular, 1K / 2K / 4K), packed into the .blend
- Saturated, eroded highlands: thousands of old degraded craters
- Large craters with flat floors, terraced walls and central peaks
- Impact basins flooded with dark basaltic maria (near side), ghost craters, wrinkle ridges
- Younger crisp craters, a few ray craters (Tycho-like) with bright streaks
- Equirectangular UVs (seam- and pole-safe), material with Oren-Nayar diffuse,
  bump from the detail map + procedural micro craters

## Install
Edit > Preferences > Add-ons > Install... > `moon_generator.zip` > enable "Moon Generator".
(Blender 3.6 / 4.x)

## Use
- 3D Viewport: `Shift+A` > Mesh > **Moon**, or Sidebar (N) > Moon > Add Moon
- Change parameters in the "Adjust Last Operation" panel (F9)
- Generation takes ~10-30 s at 2K (more at 4K). Lower "Texture" while tweaking.
- The maria-rich near side faces -Y (Front view, Numpad 1).

| Parameter | Meaning |
|---|---|
| Radius / Seed | size / different moon |
| Texture | map resolution (detail of small craters) |
| Mesh Segments | geometry resolution |
| Relief | height exaggeration |
| Craters / Largest Crater | crater count / max angular radius |
| Erosion of Old Craters | how softened old craters are |
| Impact Basins / Maria Amount | number of basins / dark sea coverage |
| Ray Craters / Ray Strength | young craters with bright rays |
| Albedo / Micro Detail | overall brightness / sub-texture bump detail |
