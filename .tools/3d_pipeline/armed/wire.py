"""wire.py <separated unit folder> <slug> <out folder> [--scale 0.8] [--under custom] [--sounds move,attack,death]: a unit ready to copy into a mod.

Writes the models, clips and textures under gfx/models/units, the mesh and entity text, and CREDITS.md. The blow sounds when the weapon is
furthest out, the fall when the body lands, both read from the clips."""
import argparse,re,shutil,sys; from pathlib import Path; import numpy as np
from PIL import Image
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B
from lib.model_dds import dxt5_bytes
from lib import unit_roster
ap=argparse.ArgumentParser(); ap.add_argument("src",type=Path); ap.add_argument("slug"); ap.add_argument("out",type=Path); ap.add_argument("--scale",type=float,default=0.8); ap.add_argument("--under",default="custom"); ap.add_argument("--sounds",default="infantry_move_animation,metal_impact,impact_low"); ap.add_argument("--shot",default="infantry_rifle_attack"); ap.add_argument("--table",type=Path); ap.add_argument("--gun",type=Path,help="weapon.json of a unit with a gun: flash and sound at its muzzle"); ap.add_argument("--country",help="tag of a country whose infantry wears this model")
ap.add_argument("--land-seconds", type=float, help="impact in the combined rider and horse scene, in seconds")
ap.add_argument("--game", type=Path, help="game folder for country variants and reserved names")
a = ap.parse_args()
try:
    roster = unit_roster.plan(a.slug, a.country, "infantry", unit_roster.game_folder(a.game))
except ValueError as error:
    sys.exit(str(error))
u=a.slug; meshes=sorted(a.src.glob("*.mesh"),key=lambda f:len(f.name)); old=meshes[0].stem; dst=a.out/"gfx/models/units"/a.under/u; dst.mkdir(parents=True,exist_ok=True); ent=a.out/"gfx/entities"; ent.mkdir(parents=True,exist_ok=True)
roles=[r for r in ("idle","move","attack","defend","retreat","death") if (a.src/f"{old}_{r}.anim").is_file()]; parts=[""]+[f"_{f.stem[len(old)+1:]}" for f in meshes[1:]]
for p in parts: shutil.copyfile(a.src/f"{old}{p}.mesh",dst/f"{u}{p}.mesh")
for r in roles: shutil.copyfile(a.src/f"{old}_{r}.anim",dst/f"{u}_{r}.anim")
for t in ("diffuse","normal","specular"): shutil.copyfile(next(a.src.glob(f"*{t}.dds")),dst/f"{u}_{t}.dds")
own={}
for p in parts[1:]:  # a weapon or shield file brings its own paint: colour from its picture, a flat normal map, the even gloss of worn wood and iron
    q=a.src/f"{p[1:]}.png"
    if q.is_file():
        im=Image.open(q).convert("RGB")
        side=min(1024,max(128,2**round(np.log2(max(im.size)))))
        own[p]=f"{u}{p}"
        (dst/f"{u}{p}_diffuse.dds").write_bytes(dxt5_bytes(im.resize((side,side),Image.LANCZOS)))
        for t,c in (("normal",(0,127,0,127)),("specular",(0,56,0,90))):
            (dst/f"{u}{p}_{t}.dds").write_bytes(dxt5_bytes(Image.new("RGBA",(64,64),c)))
m=D.load_mesh(meshes[0]); names=[b.split(":")[-1] for b in m.bones]; bind=np.linalg.inv(m.inverse_bind)
def track(role,bone):
    an=D.load_anim(a.src/f"{old}_{role}.anim"); M=D.skinning_matrices(m,an); i=names.index(bone); return an,np.array([(x[i]@bind[i])[:3,3] for x in M])
an,h=track("attack","Weapon"); strike=int(np.argmin(h[:,2]))/an.fps
if "String" in names: q_=np.linalg.norm(track("attack","String")[1]-track("attack","Shield")[1],axis=1); strike=int(np.where(q_>0.9*q_.max())[0].max())/an.fps  # the moment the string is let go
an,h=track("death","Head"); low=h[:,1]; land=int(np.argmax(low<low[-1]+0.06*(low[0]-low[-1])))/an.fps
if a.land_seconds is not None:
    if not 0 <= a.land_seconds <= (an.frames - 1) / an.fps:
        ap.error("--land-seconds must fall within the death clip")
    land = a.land_seconds
shots = []
if a.gun:
    import json
    from armed.gun_clips import SHOTS
    from armed.stock_fit import muzzle_frame
    from lib import pdx_write

    info = json.loads(a.gun.read_text(encoding="utf-8"))
    prop = D.load_mesh(a.src / f"{old}_weapon.mesh")
    inverse = m.inverse_bind[names.index("Weapon")]
    try:
        tip, quaternion = muzzle_frame(prop.positions, inverse, info, m.height)
    except ValueError as error:
        ap.error(str(error))
    body = dst / f"{u}.mesh"
    root = B.read(body)
    loc = root.child("locator")
    if loc is None:
        loc = B.PdxNode("locator", 1, {}, [])
        root.children.append(loc)
    point = {"p": tip.tolist(), "q": quaternion.tolist(), "pa": ["Weapon"]}
    loc.children.append(B.PdxNode("muzzle", 2, point, []))
    pdx_write.write(body, root)
    an = D.load_anim(a.src / f"{old}_attack.anim")
    shots = [x * (an.frames - 1) / an.fps for x in SHOTS]
    print("Muzzle from", "marker" if "muzzle" in info else "barrel tip", tip.round(4).tolist())
flash="".join(f'\n\t\tevent = {{ time = {x:.2f} node = "muzzle" particle = "rifle_muzzle_particle" keep_particle = yes light = "muzzle_flash" sound = {{ soundeffect = "infantry_rifle_attack" }} }}' for x in shots)+"\n\t" if shots else ""
g=["# Mesh, weapon and shield of one unit. The entity hangs the weapon and the shield on the body's own bones.","objectTypes = {"]
for p in parts:
    g+=["\tpdxmesh = {",f'\t\tname = "{u}{p}_mesh"',f'\t\tfile = "gfx/models/units/{a.under}/{u}/{u}{p}.mesh"']
    for s in B.read(dst/f"{u}{p}.mesh").child("object").children:
        for k,_ in enumerate([x for x in s.children if x.name=="mesh"]): g+=["\t\tmeshsettings = {",f'\t\t\tname = "{s.name}"',f"\t\t\tindex = {k}",f'\t\t\ttexture_diffuse = "{own.get(p,u)}_diffuse.dds"',f'\t\t\ttexture_normal = "{own.get(p,u)}_normal.dds"',f'\t\t\ttexture_specular = "{own.get(p,u)}_specular.dds"','\t\t\tshader = "PdxMeshAdvanced"',"\t\t}"]
    if not p: g+=[f'\t\tanimation = {{ id = "{i}" type = "{u}_{r}_animation" }}' for i,r in [(r,r) for r in roles]+[("support_attack","attack"),("training","idle")]]
    g+=["\t}"]
g+=["}"]; (ent/f"{u}.gfx").write_text("\n".join(g)+"\n",encoding="utf-8",newline="\n")
mv,at,de=a.sounds.split(","); bow_sound=at!="metal_impact"; ev=lambda t,s:f'\n\t\tevent = {{ time = {t:.2f} sound = {{ soundeffect = "{s}" }} }}\n\t'
e=["# Animations"]+[f'animation = {{ name = "{u}_{r}_animation" file = "{u}_{r}.anim" }}' for r in roles]; (dst/f"{u}.asset").write_text("\n".join(e)+"\n",encoding="utf-8",newline="\n"); e=[]
for p in parts[1:]: e+=["entity = {",f'\tname = "{u}{p}_entity"',f'\tpdxmesh = "{u}{p}_mesh"',"\tscale = 1.0","}",""]
st=lambda n,x,extra="",snd="":f'\tstate = {{ name = "{n}" animation = "{n}" animation_blend_time = {x} animation_speed = 1.0{extra}{snd or " "}}}'
step=f'\n\t\tevent = {{ sound = {{ soundeffect = "{mv}" }} }}\n\t'
e+=["entity = {",f'\tname = "{u}_entity"',f'\tpdxmesh = "{u}_mesh"','\tdefault_state = "idle"',st("idle",0.3),st("move",0.5,"",step),st("attack",0.2,' looping = no next_state = "attack"',flash or ev(strike,at if "String" not in names else a.shot)),st("defend",0.3,"",ev(0.9,at) if "String" not in names and not shots else ""),st("support_attack",0.3,"",flash or ev(strike,at if "String" not in names else a.shot)),st("retreat",0.3,"",step),st("death",0.3," looping = no",ev(land,de)),st("training",0.3)]
e+=[f'\tattach = {{ name = "{p[1:]}" {p[1:].capitalize()} = "{u}{p}_entity" }}' for p in parts[1:]]+[f"\tscale = {a.scale}","}"]
if a.country:  # the game looks for a country's own infantry under this name
    k_=len(e)-1-e[::-1].index(f'\tname = "{u}_entity"')-1; e+=["",*e[k_:]]; e[len(e)-1-e[::-1].index(f'\tname = "{u}_entity"')]=f'\tname = "{a.country}_infantry_entity"'
(ent / roster.filename).write_text(roster.variants("\n".join(e)), encoding="utf-8", newline="\n")
roster.verify(a.out)
if review := roster.report():
    print(review)
(a.out/"CREDITS.md").write_text("# Credits for the animations\n\nThe unit animations use and change clips from these free collections, all released under CC0:\n\n- Mesh2Motion by Scott Petrovic, https://github.com/Mesh2Motion/mesh2motion-app\n- Universal Animation Library by Quaternius, https://quaternius.com\n- KayKit Character Pack Adventurers by Kay Lousberg, https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0\n",encoding="utf-8",newline="\n")
if a.table: shutil.copyfile(a.table,a.out/"ANIMATION-SOURCES.md")
for f in [*ent.glob("*"),dst/f"{u}.asset"]: t=re.sub(r'"[^"]*"|#.*','',f.read_text(encoding="utf-8")); assert t.count("{")==t.count("}"),f
used=set(re.findall(r'"(gfx/[^"]+)"',(ent/f"{u}.gfx").read_text(encoding="utf-8"))); assert all((a.out/x).is_file() for x in used),used
print("shots at " + ", ".join(f"{time:.2f} s" for time in shots) if shots else f"strike at {strike:.2f} s")
print(f"body lands at {land:.2f} s")
print("\n".join(sorted(str(x.relative_to(a.out)) for x in a.out.rglob("*") if x.is_file())))
