# 3D quick start: from a picture to a unit in the game

**Already have a GLB?** Go straight to [the seven military unit commands](3d-military-units.md). Try the included soldier and rifle or the cargo truck first. They need no account or credits. Use the picture steps below when you need a new model. The [full guide](3d-units.md) covers custom work.

**Before the first unit.** Set up once with [Set up the 3D workflow](3d-setup.md). On Windows, the tested platform, tick **3D models workflow** in HOI4 Agentic Setup and leave the optional Meshy key empty to use Tripo. On macOS and Linux, Setup does not offer it yet, so follow [macOS and Linux](3d-setup.md#macos-and-linux). Then run the check and fix every FAIL line it shows:

```powershell
py -3.13 .tools/3d_pipeline/doctor.py
```

(On macOS and Linux: `python .tools/3d_pipeline/doctor.py` inside the kit's Python environment.)

Make a Tripo account with the [Tripo referral link](https://studio.tripo3d.ai/?utm_source=creator_invite&utm_medium=linkcopy&utm_campaign=referral_landing_page&invite_code=WZ7AIS&uid=2251799817726814), which gives sign-up benefits, and sign in to it in your browser. [Reaching Tripo](3d-setup.md#reaching-tripo) lists the four ways the agent can use it: Tripo Studio MCP connected in your coding client (the first choice, no browser to drive), your Chrome driven by the agent, the website by hand with the agent guiding you, or the Tripo API. Meshy is a supported provider too, but Tripo is recommended for better, more reliable results. No Tripo account yet? Sign up through [the kit's invite link](3d-resources.md#tripo-sign-up) for sign-up benefits. A free account can try the route. A paid plan gives private models, commercial use and enough credits for a roster. Your agent never types your password.

## 1. Choose the type

Say "make a 3D unit from this picture" and give your agent the picture and a few words about it. It answers a few plain questions from the picture (what it is, how many legs, wings, a weapon and in which hand, its size, a rider) and `tripo/pick_preset.py` turns them into the preset by fixed rules. It then shows you one sentence to confirm, with the cost on the card and on the Canvas, for example: "A fighter with an axe: humanoid with a weapon (preset armed_humanoid). The card costs about 80 to 200 credits, the Canvas workflow Armed unit about 95 to 215, cap 200. Right?" Say yes, or correct it. The presets:

| You want | Preset | Credits |
| --- | --- | --- |
| A soldier-sized body on two legs with empty hands | `humanoid` | 50 to 170 |
| A soldier-sized body on two legs with a weapon | `armed_humanoid` | 80 to 200 |
| A two-legged body much bigger than a soldier, armed or not | `large_creature` | 50 to 200 |
| A two-legged body with wings | `winged_humanoid` | 50 to 200 |
| A four-legged body with wings | `winged_quadruped` | 30 |
| A four-legged mount with a rider | `mount_with_rider` | 80 to 100 for both |
| A four-legged body without wings or a rider | `quadruped` | 30 |
| A tank or armoured car | `tank` | 65 to 130 |
| A transport truck | `motorised` | 45 to 110 |
| A towed gun, plane, ship, building or landmark | `artillery`, `plane`, `ship`, `building`, `landmark` | 45 to 110 |

Each preset holds every Tripo setting, the clips to try, the checks and a credit cap, so you never set a value by hand. Every unit type of your mod gets its own animations: a free clip another unit of the mod already uses is out, and the card plans the unit's own made clip for that state (20 credits each). That is the top of each range. Your agent tells you the cap and asks you to approve it once. Some types are not proven yet: the agent says so before you spend. The one list of what is proven is the table at the top of [3D units](3d-units.md).

## 2. Make the picture from references

Tripo builds the model from one clean picture. That picture is made from references, never from a text prompt alone:

- The subject's own reference: your drawing, or the mod's art.
- For something real (a tank, a ship, a castle), real photos or drawings your agent finds, from public-domain or openly licensed sources.

Your agent writes the job with `tripo/new_job.py`, listing every reference. Then, in Tripo's free **Image** tool, you (or the agent) give it the references and the sentence from the card. The card asks for a pose Tripo can rig: arms a little away from the body, hands empty, full body, plain background. Compare the picture with your art detail by detail, and approve it. Nothing is simplified: every detail of the art stays.

## 3. Run the card, or the Canvas workflow

Your agent writes the card with `tripo/make_card.py`. It lists only the steps your type needs, with every setting and price filled in.

- **By MCP.** With Tripo Studio MCP connected, the agent makes the same steps through Tripo's own tools (`tripo/mcp_plan.py`). Each preset clip then costs about 10 credits, and the agent shows you the MCP total beside the website total first. See [By MCP](3d-units.md#by-mcp-tripo-studio-mcp).
- **By hand.** Follow the card in Tripo: model, rig, the free preset clips, export. About ten minutes a model. Check the price on each button before you press it. Press each paid button once.
- **By agent.** The agent follows the same card in your Chrome through Claude in Chrome, while you stay signed in.
- **On Tripo's Agentic Canvas.** The same steps as nodes on one page, for accounts that have the Canvas. It costs 15 credits more a model. See [3D units on the Agentic Canvas](3d-canvas.md).

Save the export where the card says. The free steps then start.

## 4. Let the agent wire it in

The agent runs the rest on your PC, for free:

1. It picks the best clip for each role (idle, move, attack, defend, retreat, death) by measuring them and by how they read at the size the map shows them.
2. Blender turns the model into HOI4's `.mesh`, `.anim` and texture files at vanilla's size.
3. The checks run. A failed check names its free fix.
4. A reviewer that did not make the unit looks at renders at map size and close up.
5. The agent writes the entity and the unit's graphics into your mod, and makes the unit usable from the game's own definitions. It asks you one question for this at the start: should the model replace the game's model of a unit for one country (or graphical culture), or be a new unit of its own? For a country, the game's unit keeps its stats, name, counters and sounds and only that country shows your model. For a new unit, the agent copies the game's matching unit (a light tank copies `light_armor`) with your model, a name you choose and the game's counter art. Either way, the route ends at a unit your mod can use.

Then start the game and look at your unit on the map. If something looks wrong, tell the agent what you see. [When something fails](3d-units.md#when-something-fails) lists the usual fixes.
