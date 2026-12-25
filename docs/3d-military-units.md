# Build a military unit from local models

Run one command from the kit root. The command builds the game files in a new folder, reopens them for checks and makes review pictures. The game stays closed. You can try the two examples below without a provider account or credits.

Start with [the 3D setup](3d-setup.md) and its Python packages. On Windows the examples use `py -3.13`. On macOS or Linux use the Python command in the kit environment. Tanks, guns, planes, ships and trucks need Blender 5.2 and a local game installation for scale, motion and effects. The rifleman and cavalry use the included free movements and Python.

The commands use HOI4 Blender Tools when its Python package or Blender extension is available. If you have an extracted copy, set `HOI4_BLENDER_TOOLS` to the folder containing `hoi4_blender_tools/worker.py`. In PowerShell, use `$env:HOI4_BLENDER_TOOLS = (Resolve-Path "../hoi4-blender-tools").Path` when you keep that folder next to the kit. The setting applies to this terminal and its child processes. If the nominated folder is wrong, correct the path before running the build. With no setting or add-on, the rider and rifleman can still use the built-in writer. Existing Blender installs with `io_pdx_mesh` can still use that exporter.

## Try the included models

From the folder that contains `.tools`, run either line.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py rifleman .tools/3d_pipeline/armed/example/soldier.glb sentry --weapon .tools/3d_pipeline/armed/example/rifle.glb --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py motorised .tools/3d_pipeline/examples/cargo_truck.glb hauler --work ../unit-work
```

Open `../unit-work/sentry/review` or `../unit-work/hauler/review`. Add `--videos` to the build for a silent `review/motion.mp4` if FFmpeg with libx264 is on PATH. The preview shows the exported meshes and clips from three angles. The front and side views show the ground or waterline. For ships, a tint keeps the submerged shape visible. Check effects, sound, crew and transitions between states in the game.

## Use your own models

Put the GLBs in the current folder or supply paths to them. Quote paths with spaces. The examples below use the same order for every kind, with a different output name for each build.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py rifleman soldier.glb scout --weapon rifle.glb --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py tank tank.glb light_tank --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py artillery gun.glb field_gun --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py plane plane.glb bomber --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py ship ship.glb escort --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py motorised truck.glb cargo_lorry --work ../unit-work
py -3.13 -B .tools/3d_pipeline/unit.py cavalry rider.glb lancer --weapon lance.glb --mount horse.glb --work ../unit-work
```

| Kind | What to export | Default target for a country | What to watch |
| --- | --- | --- | --- |
| [Rifleman](3d-armed-soldier.md) | Rigged body with closed empty fists, separate rifle in metres | `infantry` | Both grips, the butt at the shoulder and the path of the rifle after release |
| Tank | Textured tank with distinguishable hull, turret, barrel and tracks | `light_armor` | Turret seam, recoil and the tread scrolling past the wheel hubs. The hull stays grounded and the wreck settles visibly. A painted silhouette without a distinct tread needs different geometry. |
| Artillery | Towed gun with two wheels, shield and clear barrel, without crew | `artillery_brigade` | Check that only wheel parts turn on the axle, the rear supports clear the ground while towing and the barrel can recoil through the shield. |
| Plane | Complete airframe with embedded textures | `medium_plane_airframe` | Both wings and markings, moving blades when fitted |
| Ship | Hull with a clear bow, stern and waterline | `destroyer` | Bow direction, scale, waterline and sinking |
| Motorised | Unarmed road truck, two or more matching axles, tyres clear of the steps, bed and mudguards | `motorized` | The converter can cut wheels from a single skin. Watch the hubs turn and the cab ride on the suspension. A spare stays put. |
| [Cavalry](3d-cavalry.md) | Rigged rider, separate lance or rifle, standing horse with saddle and stirrups | `cavalry` | Boots on both treads, seat through the stride, weapon clear of the horse and a separate landing |

Use `--shield shield.glb` with a mounted lancer. For a different vehicle target, give `--country TAG --sub-unit ID`. A plane takes the equipment ID. Choose the appropriate reference size with `--size-reference`. If a model faces backwards, give the correct front in Blender coordinates, for example `--front=+y`. Use `--game "path to Hearts of Iron IV"` when the kit cannot find the installation. For all options run `unit.py KIND --help` with the same Python command as above.

## Install after checks

Use a fresh name and keep the work folder outside the mod. Names such as `infantry`, `tanks` and `transport` already belong to game files or models. This example assigns the included rifleman to France's infantry.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py rifleman .tools/3d_pipeline/armed/example/soldier.glb line_infantry --weapon .tools/3d_pipeline/armed/example/rifle.glb --work ../unit-work --country FRA --mod "../my-mod" --videos
```

- Without `--country`, the result is a standalone entity. With `--country`, the build also prepares the country sprite. The country must have the relevant units or equipment in play.
- The builder looks up the country's sprite names in the game and its installed DLC. A file such as `gfx/entities/zz_line_infantry.asset` sorts after the original definitions. It includes the base sprite and uses the same model for matching equipment levels, alternative uniforms, snow and desert variants it finds. Guns and trucks keep their country's crew, including separate winter or desert uniforms. The build log lists the exact sprite names.
- A rifleman or rider can also be built without the game folder. In that case the command warns that it can only assign the base sprite and cannot check all game names. Use `--game` for a complete lookup before distributing the mod.
- Without `--mod`, everything stays under `--work`. The `for_mod` folder contains the staged game files. With `--mod`, the command checks for `descriptor.mod`, existing names and files, then installs only after a pass. It leaves stats and counters alone.
- `log.txt` records the build. If something fails, read the first error, correct the source or option it names and choose a fresh name or work folder. Existing output stays intact.
- For a roster, keep the same work directory and give each model a unique name. Assign a country sprite once per target. To try several candidates for the same country, stage them with `--country` and leave out `--mod`.

Before repeating a design across a roster, compare the map sheet to a stock unit and watch every action. Large detail budgets can cost several times the triangle count of a stock unit. In normal play, check the selected country sprite again after a change of equipment or weather. Also check size, particle positions, sound timing and performance. An offline pass cannot establish those results.

## If you still need a model

Use the [picture and generation guide](3d-units.md#presets). For a soldier request closed empty fists, export the rigged humanoid without clips and keep the weapon separate. A mounted unit needs a separate horse. The vehicle presets use a textured GLB. The [example truck](../.tools/3d_pipeline/examples/README.md) and single-surface versions of the same design were tested offline. A truck generated by a provider still needs a trial.

Keep the reference, original GLBs and build log outside the mod. Check the rights to each source before distributing a model. The kit reads the installed game locally. Keep game files out of the kit.
