# Moon Generator (Blender add-on)

Fully procedural moon. No baked textures: everything is a node setup you can tweak.
Creates only the moon object (no lights / camera / world).

## Install
Edit > Preferences > Add-ons > Install... > `moon_generator.zip` > enable "Moon Generator".
(Blender 3.6 - 5.x)

## Use
- `Shift+A` > Mesh > **Moon**
- Select the moon > Sidebar (N) > **Moon** tab: all parameters are shown there and update live.
  The same inputs are on the "Moon Surface" group node in the Shader Editor.
- Cycles renders true displacement (Subdivision modifier, render level); EEVEE uses it as bump.
- Maria / basins face -Y (Front view, Numpad 1); the far side is cratered highland.

## Parameters
| Group | Inputs |
|---|---|
| General | Seed, Relief |
| Craters | Crater Scale, Density, Size, Depth, Small Crater Amount |
| Maria | Mare Amount, Softness, Scale, Near Side Bias, Mare Crater Reduction |
| Color | Highland Color, Mare Color, Mare Color 2, Albedo Variation |
| Young Craters / Rays | Fresh Crater Brightness, Fresh Crater Fraction, Ray Strength, Ray Density, Ray Length |
| Emission | Emission Strength, Emission Tint (the surface is an Emission shader: it glows in its own colour, no light needed) |
