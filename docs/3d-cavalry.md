# Mounted lancers and riflemen

Start with a standing horse, a rigged soldier and a separate weapon. One offline command builds the horse skeleton, fits the rider to the saddle and stirrups, and exports six paired animations. The horse carries the rider on `Saddle_Node`. The weapon stays rigid in the hand until the rider falls.

## Try it with your horse

Use [the 3D setup](3d-setup.md) and run this from the kit root. Supply your own `horse.glb` with a saddle and both stirrups. The [example soldier and rifle](../.tools/3d_pipeline/armed/example/README.md) are in the kit.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py cavalry .tools/3d_pipeline/armed/example/soldier.glb my_dragoon --weapon .tools/3d_pipeline/armed/example/rifle.glb --mount horse.glb --work ../mounted-work --videos
```

For a lancer with a shield and a country assignment, use your own files.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py cavalry rider.glb my_lancer --weapon lance.glb --mount horse.glb --shield shield.glb --country FRA --work ../mounted-work
```

On macOS or Linux use `python` in place of `py -3.13`. The name starts with a lower-case letter and can also contain digits and underscores. Each run needs a fresh name or work folder outside the mod. This step uses no Blender or generation credits. The kit supplies no horse, lance or shield.

## Choose the files

Use GLBs you have permission to use. Apply object transforms. Export indexed triangles with normals, UVs and embedded textures. Keep each object on a single material and texture atlas.

- **Horse**. Use an unrigged horse standing square with four separate hooves, +Y up, facing along a horizontal axis. Include the saddle and two stirrups in its mesh. Each iron needs a solid tread below the saddle flap, an open loop and a gap between the iron and the horse. The command turns sideways loops across the boots, fits their width to the rider and moves the irons out to clear the saddle blanket. A bare horse, a horse in mid-stride or a horse fused to a rider needs a different source. Keep a little space between the tail and hind legs.
- **Rider**. Follow [the armed soldier guide](3d-armed-soldier.md). Use a standing Tripo humanoid with closed empty fists, hands clear of the coat and both feet rigged through the toe joints. The horse and rider both need PBR colour and normal maps.
- **Lance**. Use a straight shaft in metres, tip along +Y. Place an empty node called `grip` at the right fist's intended position on the shaft. Without that marker the hand holds the lance near the butt. A separate shield is optional. Centre its back at the origin with the front along +Z and the top along +Y. The command fits a grip and strap on the left forearm.
- **Rifle**. Use metres, muzzle along +Y and sights along +Z. Add nodes named `grip`, `fore` (or `grip_2`) and `muzzle`. Both hands hold the rifle, so omit `--shield`. The command recognises rifle markers automatically. Use `--weapon-class lance` or `--weapon-class rifle` to specify the type.

## Check the result

Look for `PASS mounted checks` and the final game files path. Under `../mounted-work/my_dragoon/review`, start with `fit.png`. Check the seat and both knees. Open `stirrups.png` to check the soles and see each boot through its stirrup from four angles. Look at `hands.png` for the grip and `map_size.png` for the silhouette. Inspect each action from the front, back, sides, above and below. Add `--videos` for a silent `motion.mp4` from three angles with FFmpeg. Use `--no-pictures` to skip the stills.

| Action | Look for |
| --- | --- |
| Idle | The rider looks around while the horse shifts weight. |
| Move | The rider rises with the trot and the feet stay in the irons. |
| Attack | A lancer lowers the shaft on the first stride, thrusts on the second and recovers on the third. A rifleman braces in the saddle, brings the sights to eye height and fires from the shoulder. |
| Defend | The horse rears while the rider leans forward. A rifleman carries the weapon across his chest. |
| Retreat | The horse gallops and the rider glances back. |
| Death | Both boots slip out of the irons. The horse folds its legs, the rider lands beside it and the shield stays on the forearm. The lance strikes the ground butt first, then rolls flat. |

The check reopens the exported meshes and clips, compares frame counts and rates and applies both entity scales. It tests the grip and sole contact on every frame until release. It checks the hands, boots, knee joints, weapon and shield against the horse throughout the fall too. The shield rim should sit below the chin and clear the torso and thighs. The lance must advance relative to the saddle and point forward at impact. The check measures weapon clearance even after release. It compares each sole with the plate at rest and checks for metal inside the boot as the rider leaves the saddle. Some mesh intersections use sampled points. Read `check.json` for measurements and `log.txt` for conversion details. Check both sides by eye for a hidden stirrup arm or a rigid-looking stride.

For rifles, open `aim.png` to check the trigger hand, sights and shoulder before and during recoil. Use `hands.png` to inspect the fingers from both sides. The fitter uses the stock shape and the width of the closed fist. If the stock has no distinct trigger guard, check the grip marker by eye. The attack check estimates eye height from the head joint and compares it with the front sight through recoil. Helmets and unusual face proportions can make the estimate less accurate.

The video holds the camera steady within each action. Use the ground line in the two level views to check the landing. The view from above shows whether the fallen rider, weapon and horse finish clear of each other. The action sheets reframe each pose to show detail.

The map strip shows each pose in a 112-pixel square at the shared scale of 60 pixels per standing infantryman in side view. It applies both entity scales before turning the camera 25° and looking down at 55°. The angle foreshortens height. A forward-facing horse points toward the lower right.

The default standing rider measures 7.35 × 0.8 × 0.65 = 3.822 map units. The horse's back is scaled to about 3.676. The saddle itself can sit lower. `--metres 1.8` sets the rider's real height for matching weapons. `--height 7.35` and `--scale 0.8` set the rider mesh height and its scale relative to the horse. A boot that cannot reach the iron may need a larger rider or a closer saddle fit. `--thick` multiplies weapon thickness. `--mirror Left` repairs a damaged left fist from the right one.

## Put it in a mod

Add `--country FRA --mod ../my-mod` to a fresh build to install after the checks pass. Use the actual country tag and the folder containing `descriptor.mod`. Existing names and country assignments can block installation. To review before installing, build with `--country` alone and inspect the `for_mod` folder. Without a tag the model has its own entity name only.

The output includes the horse, rider, weapon, optional shield, mipmapped DDS textures, animations and game text. The builder assigns `FRA_cavalry_entity` and the [matching variants](3d-military-units.md#install-after-checks) it finds, such as `FRA_cavalry_2_entity`. The mod still needs cavalry divisions. The command keeps the game's cavalry counter and uses game sound identifiers, with muzzle effects on rifle shots. Support attack uses attack, and training uses idle. The rider's landing uses a pose from [Mesh2Motion's CC0 death-a clip](../.tools/3d_pipeline/armed/clips/README.md).

The offline checks have been run with two saddled horses, lances with and without a shield, and the example rifle. In-game scale, transitions, effects, sound and the country assignment still need a game check.
