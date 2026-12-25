"""Review sheets for a static or rigid-part model (building, landmark, ship, vehicle, plane, artillery) from `tripo/static_model.py`.

    py -3.13 -B .tools/3d_pipeline/tripo/static_sheets.py <model folder> --model-kind vehicle --out <job folder>/review

Two Blender starts, one after the other (a caller can gate them one by one with `--only close|game`):

- `close`: `review_unit.render` at 512 px: every clip from front, left, back, right, the map camera and below, with
  the diagnostics sheets, and `REVIEW_REQUEST.md` with the quality bar of `config/visual_review_prompt.md`, the
  checklist and the kind's fixed notes (`KIND_NOTES`: what the kind is, so a reviewer does not judge a tank by a
  soldier's feet).
- `preview`: `sheets/preview_size.png`, six frames per action from the designer camera beside the reference in idle or rest.
- `game`: `sheets/game_size.png` (and a 3x nearest-neighbour copy): the model and the vanilla model its size and entity
  come from, side by side in the map camera and the front view, at the pixels a metre a vanilla soldier gets on the
  map (60 px for `humanoid_unit`'s runtime height, as `weapon_sheets.py`). The vanilla model is the one nearest the kind's
  median size (`size.nearest`). Each is drawn at its runtime size (mesh
  size times entity scale), so the sheet shows whether the model reads, and is as big as vanilla's, at game size.

Give `REVIEW_REQUEST.md` and the sheets, and nothing else, to a fresh reviewer, and record the reply with
`review_unit.py <model folder> --out <job folder>/review --record reply.md`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

import numpy as np

import review_unit
from lib import heavy_job
from lib.map_scale import PX_PER_METRE
from lib import static_kinds as sk

# The pixels a metre of runtime size gets at game size: a vanilla soldier (humanoid_unit's source height 7.351824 at
# entity scale 0.8, config/asset_profiles.json) is 60 px tall on the map camera (weapon_sheets.GAME_HEIGHT_PX).
RENDER_SIZE, SHARE = 256, 1.45
# The close-up of the rest pose: two three-quarter views from the front and the back, framed tight, at 1024 px, so a
# long thin model (a ship, a plane) shows its small parts (a mast, gun stubs) larger than on the six-view sheets.
CLOSE_ANGLES = {"front_quarter": [35, 20], "back_quarter": [215, 20]}
CLOSE_SIZE, CLOSE_SHARE = 1024, 1.05
WATER_ALPHA = 0.6
KIND_NOTES = {
    "vehicle": [
        "This is a WW2 light tank, a vehicle made of rigid parts (hull, turret, gun). It has no feet: for item 5, its tracks rest on the green disc.",
        "The turret turns and the gun recoils by design. In idle the whole tank stands turned 45 degrees from its heading for the whole clip and only the turret moves, as every vanilla tank idle does (33 of 33).",
        "In the move the hull and running gear rock nose up and down on their suspension by a few degrees, as vanilla tank moves do (GER light tank up to 3.6 degrees).",
        "In the move clip the tread pattern on the tracks scrolls along the track runs, as vanilla tanks' tracks do.",
        "In the death clip the turret is blown off the hull and lands beside it, as vanilla tanks' death does: a turret leaving the hull there is the intended look.",
    ],
    "plane": [
        "This is a WW2 single-engine fighter. In game it flies. It is rendered just above the green disc. It has no feet, so item 5 does not apply.",
        "The propeller spins by design: between frames the blades are at different angles.",
    ],
    "ship": [
        "This is a WW2 warship. The green disc is the water surface: the hull below it is under water in game and hidden there.",
        "It is sized to the length of vanilla's destroyer. Its beam, superstructure and colours are its own design.",
        "The ship rocks on the water in idle. Like vanilla's support ship and freighter it has no attack clip: in game the shot shows as muzzle and water effects.",
        "The green disc is drawn see-through, so the hull under the water shows darker through it.",
        "In idle the ship only bobs gently on the water, as vanilla's destroyer does. In the death clip it tips up steeply and sinks, as vanilla's destroyer does. The whole hull is one rigid part.",
    ],
    "motorised": [
        "This is an unarmed transport truck. The game adds the infantryman through its motorized frame.",
        "Every road wheel turns in move. The cab rocks on the suspension and the tyres stay on the ground.",
    ],
    "artillery": [
        "This towed field gun has a carriage, a barrel and two wheels. At rest the tyres and the ends of the trails touch the green disc.",
        "The game attaches the crew beside the gun.",
        "When towed, the wheels turn, the carriage rocks and the rear spades should clear the ground.",
        "In the attack the barrel recoils back along its own bore and runs out again, and the whole gun kicks back on its trail, as vanilla's does. A barrel sliding into its cradle there is the intended look.",
        "Vanilla's towed gun has no death clip: its death plays the idle.",
    ],
    "building": ["This is a static map building with no animation: the rest pose is its only clip. It stands on the green disc. It has no feet, so item 5 means its base meets the ground."],
    "landmark": ["This is a static landmark (a monument) with no animation: the rest pose is its only clip. It stands on the green disc. It has no feet, so item 5 means its base meets the ground."],
}


# The kit's default tank is one rigid body on the hull bone (`turret_cut` off): the notes above describe a cut tank, and a reviewer
# who reads them fails a one-piece tank for the turret that does not fly off (three fresh reviews in a row, 2026-12-18).
UNCUT_VEHICLE_NOTES = [
    "This is a WW2 light tank made as ONE rigid body by design (hull, turret and gun together on the hull bone), as many published tanks are. It has no feet: for item 5, its tracks rest on the green disc.",
    "The turret does not turn and the gun does not recoil on their own, by design. In idle the tank stands turned 45 degrees from its heading, as every vanilla tank idle does, and stays still.",
    "In the move the whole tank rocks nose up and down on its suspension by a few degrees, as vanilla tank moves do (GER light tank up to 3.6 degrees).",
    "In the attack the whole tank pitches back with the shot, as vanilla's tank attack moves its hull. The shot itself shows in the game as the muzzle flash and smoke.",
    "Check that the wreck reads as disabled with the turret still on the hull.",
]


# A plane with no blade disc at its nose (twin-engined, a glazed nose) is one rigid body with no propeller part, so its notes
# must not promise a spinning propeller (the plane notes described only a single-engine fighter, 2026-12-18).
NO_PROPELLER_PLANE_NOTES = [
    "This is a WW2 plane with no propeller at its nose (twin-engined, or a glazed nose). In game it flies. It is rendered just above the green disc. It has no feet, so item 5 does not apply.",
    "This mesh has no weighted propeller. If visible blades do not spin, check their separation from the engine cowling.",
]


def weighted_bones(folder: Path) -> set:
    """The bones any vertex of the unit's meshes is weighted to."""

    from lib import pdx_binary

    found = set()
    for mesh_path in sorted(folder.glob("*.mesh")):
        for shape in pdx_binary.read(mesh_path).child("object").children:
            skeleton = shape.child("skeleton")
            names = [joint.name for joint in skeleton.children] if skeleton is not None else []
            for mesh in (node for node in shape.children if node.name == "mesh"):
                skin = mesh.child("skin")
                if skin is None:
                    continue
                for index, weight in zip(skin.properties.get("ix", []), skin.properties.get("w", [])):
                    if float(weight) > 0 and 0 <= int(index) < len(names):
                        found.add(names[int(index)])
    return found


def kind_notes(folder: Path, kind: str) -> List[str]:
    if kind == "vehicle":
        cut = weighted_bones(folder) & {"turret", "barrel_base"}
        death = next(folder.glob("*_death.anim"), None)
        notes = list(KIND_NOTES[kind] if cut else UNCUT_VEHICLE_NOTES)
        if death:
            mesh = death.with_name(death.stem.removesuffix("_death") + ".mesh")
            notes[-1] = sk.tank_end_note(mesh, death) + " Check that the wreck reads as disabled at map size."
        if cut and not any(mesh.with_name(f"{mesh.stem}_tracks_diffuse.dds").is_file() for mesh in folder.glob("*.mesh")):
            notes[-2] = "The tread pattern stays fixed to this hull. Check its ground contact as the suspension rocks."
        return notes
    if kind == "plane":
        bones = weighted_bones(folder)
        if "propeller_right" in bones:
            return ["A twin-engine aircraft. Each propeller turns on its own shaft. Inspect both hubs and the clearance to the fuselage."]
        if "propeller" not in bones:
            return list(NO_PROPELLER_PLANE_NOTES)
    return list(KIND_NOTES[kind])


def close_review(folder: Path, kind: str, out: Path, notes: List[str]) -> List[Path]:
    # the disc is the game's ground (a ship's water) at z = 0, where the route puts it
    # a ship's water is see-through (60 % opaque), so the hull under it shows as it sinks
    sheets = review_unit.render(folder, None, out, None, review_unit.REVIEW_STEP, count=5, size=512, diagnostics=True, notes=kind_notes(folder, kind) + notes, checklist=True, ground_z=0.0,
                                ground_alpha=WATER_ALPHA if kind == "ship" else 1.0,
                                texture_anim_speed=sk.tread_scroll(folder, sk.kind_contract(kind)), sun_shadow=False)
    mesh = sorted(folder.glob("*.mesh"))[0]
    index = render_rest(mesh, out / "closeup_tiles", [], views=tuple(CLOSE_ANGLES), size=CLOSE_SIZE, share=CLOSE_SHARE)
    row = index["clips"][0]["rows"][0]["tiles"]
    tiles = [Image.open(out / "closeup_tiles" / row[view]).convert("RGB") for view in CLOSE_ANGLES]
    image = Image.new("RGB", (sum(t.width for t in tiles), tiles[0].height + 20), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    for k, (tile, view) in enumerate(zip(tiles, CLOSE_ANGLES)):
        image.paste(tile, (k * tile.width, 20))
        draw.text((k * tile.width + 4, 4), f"rest close-up {view}", fill=(230, 230, 230), font=ImageFont.load_default())
    target = out / "sheets" / "rest_closeup.png"
    image.save(target)
    return sheets + [target]


def render_rest(mesh: Path, out: Path, texts: List[str], views=("hoi4", "front"), size: int = RENDER_SIZE, share: float = SHARE,
                ground_alpha: float = 1.0) -> dict:
    from tripo.weapon_sheets import OWNER_LOOK

    request = {
        "out": str(out.resolve()), "mesh": str(mesh.resolve()),
        "diffuse": review_unit.diffuse_maps(mesh.resolve(), texts), "specular": review_unit.specular_maps(mesh.resolve()),
        "pbr": True, "clips": [], "views": list(views), "view_angles": CLOSE_ANGLES, "diagnostic_views": [], "size": size, "ortho_share": share,
        "ground_z": 0.0, "ground_alpha": ground_alpha, "sun_shadow": False,
        "backdrop": OWNER_LOOK["backdrop"], "ground_radius": OWNER_LOOK["ground_radius"],
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / "request.json"
    path.write_text(json.dumps(request, indent=1), encoding="utf-8", newline="\n")
    completed = heavy_job.run([str(review_unit.find_blender()), "-b", "--python", str(review_unit.BLENDER_SCRIPT), "--", str(path.resolve())],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
    if "REVIEW_RENDERED" not in completed.stdout:
        raise SystemExit("Blender did not finish the renders: " + (completed.stdout + completed.stderr)[-1500:])
    return json.loads((out / "index.json").read_text(encoding="utf-8"))


def model_columns(tile: Image.Image) -> tuple:
    """The first and last pixel columns the model covers in a tile: pixels unlike every colour on the tile's border
    (the magenta world and the ground disc both reach the border; the model does not)."""

    pixels = np.asarray(tile.convert("RGB")).astype(int)
    border = np.unique(np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]]), axis=0)
    distance = np.abs(pixels[:, :, None, :] - border[None, None, :, :]).sum(-1).min(axis=2)
    columns = np.nonzero((distance > 24).any(axis=0))[0]
    return (int(columns.min()), int(columns.max()) + 1) if len(columns) else (0, tile.width)


def _points(mesh: Path):
    """The rendered (not `Collision`) points of a mesh, in Blender space."""

    from lib import pdx_deform

    loaded = pdx_deform.load_mesh(mesh)
    visible = ~loaded.collision if len(loaded.collision) else slice(None)
    return np.array([sk.to_blender(p) for p in loaded.positions[visible]])


def _span(mesh: Path) -> float:
    """The rest pose's largest side, which the review camera frames (`review_render.py`: ortho scale = span x share)."""

    from lib import pdx_deform

    loaded = pdx_deform.load_mesh(mesh)
    visible = ~loaded.collision if len(loaded.collision) else slice(None)
    return float((loaded.positions[visible].max(axis=0) - loaded.positions[visible].min(axis=0)).max())


def game_review(folder: Path, kind: str, out: Path, game: Path, size_reference: Optional[str] = None) -> Path:
    contract = sk.with_size_reference(sk.kind_contract(kind), size_reference)
    mesh = sorted(folder.glob("*.mesh"))[0]
    # the vanilla model nearest the kind's median size, at its own entity scale; the model at the reference entity's
    nearest = contract["size"]["nearest"]
    if kind == "landmark" and contract["size"].get("nearest_tall") and sk.tall_and_thin(_points(mesh)):
        nearest = contract["size"]["nearest_tall"]  # an obelisk is compared with a vanilla tower, not a palace
    reference = game / nearest["rel"]
    rows = []
    for label, path, texts in (("this model", mesh, []), (f"vanilla {reference.stem}", reference, review_unit.gfx_texts(game))):
        scale = contract["entity"]["scale"] if path == mesh else nearest["scale"]
        # a plane flies: its game-size tiles have no ground disc, so its drawn wingspan can be measured
        index = render_rest(path, out / "game_tiles" / ("model" if path == mesh else "vanilla"), texts, ground_alpha=0.0 if kind == "plane" else 1.0)
        names = index["clips"][0]["rows"][0]["tiles"]
        folder_tiles = out / "game_tiles" / ("model" if path == mesh else "vanilla")
        if kind == "plane":
            # a plane is compared by its wingspan: the front view's drawn width is set to the runtime wingspan, so
            # whatever else the renderer frames (a long fuselage, a locator) does not change the comparison
            left, right = model_columns(Image.open(folder_tiles / names["front"]))
            factor = sk.main_measure(_points(path), kind) * scale * PX_PER_METRE / max(right - left, 1)
        else:
            # the tile shows span x SHARE across RENDER_SIZE px; at game size it shows span x scale x PX_PER_METRE
            factor = scale * PX_PER_METRE * _span(path) * SHARE / RENDER_SIZE
        small = max(4, round(RENDER_SIZE * factor))
        tiles = [Image.open(folder_tiles / names[view]).convert("RGB").resize((small, small), Image.Resampling.LANCZOS) for view in ("hoi4", "front")]
        rows.append((label, tiles))
    font = ImageFont.load_default()
    cell = max(max(t.width for _l, ts in rows for t in ts), 90) + 8
    height = max(t.height for _l, ts in rows for t in ts) + 34
    image = Image.new("RGB", (cell * 2 + 8, height * len(rows)), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    for r, (label, tiles) in enumerate(rows):
        draw.text((4, r * height + 2), label, fill=(255, 220, 120), font=font)
        for c, (tile, view) in enumerate(zip(tiles, ("hoi4", "front"))):
            image.paste(tile, (c * cell + 4, r * height + 16))
            draw.text((c * cell + 4, r * height + 18 + tile.height), view, fill=(255, 255, 255), font=font)
    target = out / "sheets" / "game_size.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    image.resize((image.width * 3, image.height * 3), Image.Resampling.NEAREST).save(out / "sheets" / "game_size_x3.png")
    return target


def designer_review(folder: Path, kind: str, out: Path, game: Path, size_reference: Optional[str] = None) -> Path:
    """Compare six poses per action to the same class and scale used in the map sheet."""
    from tripo import weapon_sheets

    contract = sk.with_size_reference(sk.kind_contract(kind), size_reference)
    nearest = contract["size"]["nearest"]
    settings = weapon_sheets.preview_settings(None, None, contract["entity"]["scale"],
                                             str((game / nearest["rel"]).resolve()), nearest["scale"])
    extra = {"ground_z": 0., "ground_alpha": {"ship": WATER_ALPHA, "plane": 0.}.get(kind, 1.),
             "backdrop": weapon_sheets.OWNER_LOOK["backdrop"], "ground_radius": weapon_sheets.OWNER_LOOK["ground_radius"],
             "sun_shadow": False, "texture_anim_speed": sk.tread_scroll(folder, contract)}
    return weapon_sheets.preview_sheet(folder, out, settings=settings, extra=extra)


def add_game_sheet(out: Path) -> None:
    request = out / "REVIEW_REQUEST.md"
    if not request.is_file():
        return
    text = request.read_text(encoding="utf-8")
    marker = "Single tiles, if a sheet"
    extras = []
    for name, description in (
        ("rest_closeup", "Rest pose from the front and back"),
        ("game_size", "Map scale beside the reference"),
        ("game_size_x3", "The map comparison enlarged three times"),
        ("preview_size", "Six frames per action in the designer view, with the reference at the start of the first row"),
    ):
        path = (out / "sheets" / f"{name}.png").resolve()
        if path.is_file() and str(path) not in text:
            extras.append(f"- {description} in `{path}`")
    if extras and marker in text:
        request.write_text(text.replace(marker, "\n".join(extras) + "\n\n" + marker, 1), encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path, help="the model's folder (its .mesh, .anim and .dds files)")
    parser.add_argument("--model-kind", required=True, choices=sk.KINDS)
    parser.add_argument("--out", type=Path, required=True, help="the review folder (outside gfx/)")
    parser.add_argument("--only", choices=("close", "game", "preview"), help="render just the close-ups, map comparison or designer view")
    parser.add_argument("--note", action="append", default=[], help="a fixed note added to the kind's own (repeatable)")
    parser.add_argument("--game", type=Path, help="the game folder (default: the one .tools/lib/game.py finds)")
    parser.add_argument("--size-reference", metavar="MODEL", help="the vanilla model the job is sized to (the job's size_reference): the game-size sheet draws it")
    heavy_job.add_argument(parser)
    args = parser.parse_args(argv)
    heavy_job.apply(args)
    folder, out = args.folder.resolve(), args.out.resolve()
    if args.only in (None, "close"):
        close_review(folder, args.model_kind, out, args.note)
    if args.only != "close":
        from tripo.static_model import game_dir

        game = args.game or game_dir()
        if args.only != "preview":
            print(game_review(folder, args.model_kind, out, game, args.size_reference))
        if args.only != "game" and any(folder.glob("*.anim")):
            print(designer_review(folder, args.model_kind, out, game, args.size_reference))
    add_game_sheet(out)
    print(out / "REVIEW_REQUEST.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
