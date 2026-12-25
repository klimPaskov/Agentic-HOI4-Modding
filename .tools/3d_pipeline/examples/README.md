# Three-axle cargo truck

`cargo_truck.glb` is an original example made for this kit. Its cab, covered load bed, chassis, axles, six wheels and material maps were constructed in code. The GLB contains 3,038 triangles and its own textures. It contains no parts, pictures or animations from the game. It uses the [kit licence](../../../LICENSE).

From the kit root, with the [local 3D tools](../../../docs/3d-setup.md), Blender 5.2 and a local game installation available, run

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py motorised .tools/3d_pipeline/examples/cargo_truck.glb hauler --work ../truck-work
```

Look at the axle spacing and cab movement in `../truck-work/hauler/review`. Add `--videos` if FFmpeg is installed. See [the military unit commands](../../../docs/3d-military-units.md) for installing a model.
