# An armed soldier with one command

A soldier made in one piece with his rifle breaks as soon as he moves: the hands tear and the gun bends. This command keeps them apart. The gun is its own model on a bone of its own, both fists close round it, and the arms follow the gun in every clip. It takes a rigged body and a gun and makes the finished unit: two models, six clips (idle, move, attack, defend, retreat, death), textures, game text, muzzle flash and shot sound.

It needs no Blender and costs nothing. Only the body costs Tripo credits, if you make a new one.

**What is proven.** Riflemen, on the example body and on one body in a long coat. The measured check and pictures decide. No unit of this command has been seen in the game yet, so look at the flash, the sound and the size when you next play. Swords, spears, bows and riders are not part of the command yet.

## What you need

1. **A body** as GLB with Tripo's humanoid skeleton (its bones are called `mixamorig:Hips`, `mixamorig:LeftHand` and so on). He stands upright, both fists closed and empty, with no weapon in the model and no clips. Arms and hands do not touch the coat. The [picture](3d-units.md#1-a-3d-ready-picture), [model](3d-units.md#3-model-tripo-30-credits) and [rig](3d-units.md#4-rig-tripo-20-credits) steps of the main guide make one, with one difference: ask for closed fists in the picture.
2. **A gun** as GLB in metres. The muzzle points to +Y and the sights to +Z. The file has three named nodes: `grip` (the right hand, behind the trigger), `fore` or `grip_2` (the left hand, under the front of the stock) and `muzzle`.
3. **Python 3.13** with the packages of the 3D workflow ([Set up the 3D workflow](3d-setup.md)). `doctor.py` tells you what is missing.

## Try it with the example

The kit brings a soldier and a rifle, so you can see the whole way first. Run the command from the main folder of the kit, the one that holds `.tools`. Take a work folder outside your mod.

```powershell
py -3.13 -B .tools/3d_pipeline/armed/soldier.py .tools/3d_pipeline/armed/example/soldier.glb my_rifleman .tools/3d_pipeline/armed/example/rifle.glb --work ../armed-work
```

On macOS and Linux, write `python` in place of `py -3.13`. It takes two to five minutes with the pictures. On a PC that is busy, set `CLIP_JOBS=1` in the environment: it then uses one process in place of four. The end reads `PASS my_rifleman`, and the pictures are in `../armed-work/my_rifleman/review`.

**Where the example comes from.** The soldier was made for this kit with Tripo from an own drawing. The rifle was built from two public domain photos of a Springfield Model 1903 in the National Museum of American History, by way of Wikimedia Commons. The movements are free clips under CC0. You may use all of it in your own mod. The exact sources stand in [the example's note](../.tools/3d_pipeline/armed/example/README.md) and [the note on the clips](../.tools/3d_pipeline/armed/clips/README.md).

## Your own soldier, into the mod

```powershell
py -3.13 -B .tools/3d_pipeline/armed/soldier.py <body.glb> <name> <gun.glb> --work ../armed-work --mod <mod folder> --country <TAG>
```

- `<name>` is new, in small letters and underscores.
- `--country` gives the model to the infantry of that country. Without it, the entity is only called `<name>_entity`.
- `--metres 1.9` says how tall he is, when he is not a man of 1.8 m. The gun is made in metres and keeps its true size beside him.

The map shows him as soon as the country exists in the mod or the game, with land and with infantry divisions. A tag alone shows nothing.

Nothing is copied into the mod before the check says `PASS`. A country that has an infantry model already, or a name that is taken, stops the command before it starts.

## Look at him

The check measures, but it has no taste. Open two pictures in the `review` folder:

- `hands.png`: both fists with the gun from four sides, one row for each clip. Nothing else is drawn, so nothing stands in front. Look at the four sides together: from one side the fingers only begin, from the next they lie round the wood and meet the thumb. Nothing is torn, and the gun does not run through a finger.
- `map_size.png`: all clips as large as on the map. You see at once what he does, the gun passes through nothing, and the dead man lies on the ground.

Then let a reviewer who did not build him look at the same pictures, with the reference picture beside them. He is finished after that.

## When the check says FAIL

Each line names the clip, the fault and the worst frame.

| The line says | Cause | What helps |
| --- | --- | --- |
| `fist is open` | The fist of the body is not closed. | A body with closed fists. With one good hand, `--mirror Right` puts the mirror image of the left hand on the right arm, `--mirror Left` the other way round. |
| `hand is inside his body or gear` | A big pouch or a stiff coat hangs where the hand carries the gun. | A body whose pouches lie closer or further back. |
| `runs through his legs` or `trunk` | A very wide coat, or a gun thicker than the fist. | `--thick 0.8` makes a gun thinner where it is held. Otherwise a body with a closer coat. |
| `torn` | Skin or cloth is pulled apart, because an arm has grown together with the coat. | Make the body again with the arms away from it. |
| `loose pieces leave the body` | A buckle, pouch or button is a piece of its own and follows another bone. | The command ties such pieces to the surface below them. If one is left, join it to the coat in the picture. |

A name is used up after a try. Take another one, or move the old folder away. `log.txt` in the folder of the unit holds the output of every step.

## How it works

The fist is a tunnel, and its axis is measured from the finger joints and the skin. The gun is laid into the right one, and the skin closes softly on its surface. For each clip the gun is placed first: at the shoulder when he fires, low when he stands, across the chest when he walks. Then both arms are bent so that the hands lie on their places. A search moves the gun by the least that keeps it out of coat, leg and cheek, the same for the whole clip, so that nothing shakes. Legs and trunk take their movement from [free clips](../.tools/3d_pipeline/armed/clips/README.md).

`check_unit.py <unit folder>` runs the check alone. It looks at every clip for open fists, a gun that leaves a hand or runs through the body, hands that dip into coat or gear, bent wrists, torn skin, jerks, loose pieces and a dead man above the ground.
