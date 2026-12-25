# An armed soldier with one command

Start with a rigged soldier and a separate rifle. The kit fits both hands around the stock, makes six actions, then exports the body and gun as separate game models with textures, muzzle flash and shot events. Keeping the two models separate lets the rifle fall independently.

The local build needs Python. It uses no Blender, game launch or generation credits. The [military unit guide](3d-military-units.md) covers the common command and [cavalry](3d-cavalry.md) covers mounted rifles. Check the muzzle flash, sound and scale in normal play.

## What you need

1. **A body.** Use a GLB with a Mixamo-style skeleton such as `mixamorig:Hips` and `mixamorig:LeftHand`. Ask for a standing figure with empty, closed fists and the arms clear of the coat. Export the rigged mesh with a single texture atlas, embedded colour and normal maps and no weapons or animations. See [picture](3d-units.md#1-a-3d-ready-picture), [model](3d-units.md#3-model-tripo-30-credits-for-a-unit-with-legs-a-static-models-price-and-settings-are-on-its-card) and [rig](3d-units.md#4-rig-tripo-20-credits).
2. **A rifle.** Use a GLB with one textured mesh in metres. Apply object transforms and point the muzzle towards +Y and the sights towards +Z. Name the point behind the trigger `grip` and the left hand position under the stock `fore` or `grip_2`. Mark the `butt` and `muzzle` when authoring the model. The fitter can estimate the butt. A `muzzle` marker places the flash at the open end of the barrel, even with a bayonet fitted. Without it the builder uses the front of the mesh.
3. **Python 3.13** with the packages of the 3D workflow ([Set up the 3D workflow](3d-setup.md)). `doctor.py` tells you what is missing.

## Try it with the example

The kit includes a soldier and a rifle. From the folder that contains `.tools`, run this command with a work folder outside your mod.

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py rifleman .tools/3d_pipeline/armed/example/soldier.glb my_rifleman --weapon .tools/3d_pipeline/armed/example/rifle.glb --work ../armed-work
```

On macOS and Linux use `python` in the kit environment. Set `CLIP_JOBS=1` for one action at a time on a busy machine. A successful build prints `PASS my_rifleman`. The pictures are in `../armed-work/my_rifleman/review`. Add `--videos` to the build for a silent replay at export speed if FFmpeg is on PATH.

**Where the example comes from.** The soldier was made for this kit with Tripo from an original drawing. The rifle was built from two public domain photos of a Springfield Model 1903 in the National Museum of American History, by way of Wikimedia Commons. The movements are free clips under CC0. You may use all of it in your own mod. See [the example's note](../.tools/3d_pipeline/armed/example/README.md) and [the note on the clips](../.tools/3d_pipeline/armed/clips/README.md).

## Your own soldier, into the mod

```powershell
py -3.13 -B .tools/3d_pipeline/unit.py rifleman body.glb infantryman --weapon gun.glb --work ../armed-work --mod "../my-mod" --country FRA
```

- Use a new name starting with a small letter. Digits and underscores are allowed.
- Replace `FRA` with the country that uses the model. Omit `--mod` to stage the files without installing. Omit both `--country` and `--mod` to build a standalone entity.
- `--metres 1.9` sets the standing height to 1.9 m. The default is 1.8 m. The fitter uses this height to size the rifle relative to the body.

In the game, look for a deployed infantry division of that country. Zoom in until unit models appear and check which sprite the division uses.

The command checks for a conflicting infantry sprite or unit name before building. It copies the files only after the motion and file checks pass. With a local game folder, `--country FRA` covers the French infantry levels it finds, including `FRA_infantry_2_entity` and `FRA_infantry_3_entity`. See [country variants and file names](3d-military-units.md#install-after-checks).

## Review the result

Open the pictures in `review` and compare them with your source.

- `aim.png` shows the firing position, recoil and crouched defence. Check that the eye is level with the sights and the butt rests against the shoulder.
- `hands.png` shows both hands and cuffs from four sides for each action. Look for an index finger next to the trigger guard and a supporting fist around the fore-end. If the check reports no distinct guard, inspect the grip manually. A long lever can have a different shape from a loop.
- `map_size.png` shows all six actions from the side and at the map angle. A standard standing soldier measures 60 pixels in the side view. Rows marked `Scaled to fit` use a smaller scale. Watch `motion.mp4` too if you requested it. Check the support foot in retreat, the moment the rifle leaves the hands and the body's last movement. The detailed action sheets show the same poses from three angles.

Give a second reviewer the source picture and these views together. Check the motion at map size before making a full set of units.

## When the check says FAIL

A motion error gives the action and worst frame. A problem with the grip in the original mesh applies to every action. Fix the source and build into a fresh folder.

| The line says | Cause | What helps |
| --- | --- | --- |
| `trigger guard` | The index finger ends too far from the trigger loop or the loop cuts into the hand. | Move `grip` to the centre of the stock just behind the trigger. Keep the rifle in metres. |
| `sights away` | The front sight is above or below the estimated eye height. | Check the rifle orientation, the `butt` marker and the head and neck joints. |
| `fist is open` | The fist of the body is not closed. | Use a body with closed fists. If one hand is damaged, `--mirror Right` replaces it with a mirrored left hand. Use `--mirror Left` for the other side. |
| `hand is inside his body or gear` | A big pouch or a stiff coat hangs where the hand carries the gun. | Move the pouches closer to the body or further back. |
| `runs through his legs` or `trunk` | A very wide coat, or a gun thicker than the fist. | `--thick 0.8` makes a gun thinner where it is held. For wide coats, try a closer fit. |
| `torn` | Skin or cloth is pulled apart, because an arm has grown together with the coat. | Make the body again with the arms away from it. |
| `loose pieces leave the body` | A buckle, pouch or button is a piece of its own and follows another bone. | The command ties such pieces to the surface below them. If one is left, join it to the coat in the picture. |

If a build folder exists, choose another work directory or a new unit name. `log.txt` in the folder of the unit holds the output of every step.

## How it works

The fitter measures the usable stock behind the trigger guard and the width of the fore-end. It positions the rifle, then solves both arms by inverse kinematics. The attack and defence checks estimate eye height from the head joint. During movement the solver checks the weapon against every held pose, including the frame when a knee passes the stock.

The running stride uses the actual sole and leg lengths. In the fall, the shoulders recoil and the hands release. The solver compares falling paths against the moving soldier and keeps the landed gun still. It checks the movement of the hips and knees as the soldier falls and watches for the feet lifting again after landing.

The [free clips](../.tools/3d_pipeline/armed/clips/README.md) supply the underlying movement. After separating the rifle, the builder reattaches it on every frame and compares the result with the original pose. It also checks the staged files, textures and registrations. For an existing build, rerun the motion checks with `py -3.13 -B .tools/3d_pipeline/armed/check_unit.py ../armed-work/my_rifleman`. The original `armed/soldier.py BODY NAME GUN --work DIR` form still works.
