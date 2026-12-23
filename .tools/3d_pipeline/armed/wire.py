"""wire.py <separated unit folder> <slug> <out folder> [--scale 0.8] [--under custom] [--sounds move,attack,death]: a unit ready to copy into a mod.

Writes the models, clips and textures under gfx/models/units, the mesh and entity text, and CREDITS.md. The blow sounds when the weapon is
furthest out, the fall when the body lands, both read from the clips."""
import argparse,re,shutil,sys; from pathlib import Path; import numpy as np
from PIL import Image
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B
ap=argparse.ArgumentParser(); ap.add_argument("src",type=Path); ap.add_argument("slug"); ap.add_argument("out",type=Path); ap.add_argument("--scale",type=float,default=0.8); ap.add_argument("--under",default="custom"); ap.add_argument("--sounds",default="infantry_move_animation,metal_impact,impact_low"); ap.add_argument("--shot",default="infantry_rifle_attack"); ap.add_argument("--table",type=Path); ap.add_argument("--gun",type=Path,help="weapon.json of a unit with a gun: flash and sound at its muzzle"); ap.add_argument("--country",help="tag of a country whose infantry wears this model"); ap.add_argument("--mount",type=Path,help="folder with the mount's .mesh, clips and textures: he is hung on its Saddle_Node"); ap.add_argument("--mount-slug"); a=ap.parse_args()
u=a.slug; meshes=sorted(a.src.glob("*.mesh"),key=lambda f:len(f.name)); old=meshes[0].stem; dst=a.out/"gfx/models/units"/a.under/u; dst.mkdir(parents=True,exist_ok=True); ent=a.out/"gfx/entities"; ent.mkdir(parents=True,exist_ok=True)
roles=[r for r in ("idle","move","attack","defend","retreat","death") if (a.src/f"{old}_{r}.anim").is_file()]; parts=[""]+[f"_{f.stem[len(old)+1:]}" for f in meshes[1:]]
for p in parts: shutil.copyfile(a.src/f"{old}{p}.mesh",dst/f"{u}{p}.mesh")
for r in roles: shutil.copyfile(a.src/f"{old}_{r}.anim",dst/f"{u}_{r}.anim")
for t in ("diffuse","normal","specular"): shutil.copyfile(next(a.src.glob(f"*{t}.dds")),dst/f"{u}_{t}.dds")
own={}
for p in parts[1:]:  # a weapon or shield file brings its own paint: colour from its picture, a flat normal map, the even gloss of worn wood and iron
    q=a.src/f"{p[1:]}.png"
    if q.is_file():
        im=Image.open(q).convert("RGB"); side=min(1024,max(128,2**round(np.log2(max(im.size))))); im=im.resize((side,side),Image.LANCZOS); own[p]=f"{u}{p}"; im.convert("RGBA").save(dst/f"{u}{p}_diffuse.dds",pixel_format="DXT5")
        for t,c in (("normal",(0,127,0,127)),("specular",(0,56,0,90))): Image.new("RGBA",(64,64),c).save(dst/f"{u}{p}_{t}.dds",pixel_format="DXT5")
m=D.load_mesh(meshes[0]); names=[b.split(":")[-1] for b in m.bones]; bind=np.linalg.inv(m.inverse_bind)
def track(role,bone):
    an=D.load_anim(a.src/f"{old}_{role}.anim"); M=D.skinning_matrices(m,an); i=names.index(bone); return an,np.array([(x[i]@bind[i])[:3,3] for x in M])
an,h=track("attack","Weapon"); strike=int(np.argmin(h[:,2]))/an.fps
if "String" in names: q_=np.linalg.norm(track("attack","String")[1]-track("attack","Shield")[1],axis=1); strike=int(np.where(q_>0.9*q_.max())[0].max())/an.fps  # the moment the string is let go
an,h=track("death","Head"); low=h[:,1]; land=int(np.argmax(low<low[-1]+0.06*(low[0]-low[-1])))/an.fps
if a.mount:  # on a mount the saddle carries him: his height over the ground is his own and the saddle's together
    from check_unit import Mount
    ride=Mount(a.mount,m); an=D.load_anim(a.src/f"{old}_death.anim"); M_=ride.carry("death",D.skinning_matrices(m,an)); i_=names.index("Spine01" if "Spine01" in names else "Spine"); low=np.array([(x[i_]@bind[i_])[1,3] for x in M_]); land=int(np.argmax(low<low[-1]+0.06*(low[0]-low[-1])))/an.fps
shots=[]
if a.gun:  # the muzzle is a named point on the weapon's bone, as on the game's own rifles, where it lies in front of the barrel, looking along -Z
    j_=__import__("json").loads(a.gun.read_text(encoding="utf-8")); wm=D.load_mesh(a.src/f"{old}_weapon.mesh"); I_=m.inverse_bind[names.index("Weapon")]; R_=I_[:3,:3]/np.cbrt(abs(np.linalg.det(I_[:3,:3]))); d_=R_@np.array(j_["line"]); d_/=np.linalg.norm(d_); t_=R_@np.array(j_["top"]); t_-=(t_@d_)*d_; t_/=np.linalg.norm(t_); s_=wm.positions@d_; tip=wm.positions[s_>s_.max()-0.01*m.height]; tip=(tip.max(0)+tip.min(0))/2; tip+=d_*(s_.max()+0.004*m.height-tip@d_)
    from scipy.spatial.transform import Rotation as Ro
    X_=np.stack([np.cross(t_,-d_),t_,-d_],1); q_=Ro.from_matrix(X_).as_quat(); body=dst/f"{u}.mesh"; root=B.read(body); loc=root.child("locator")
    if loc is None: loc=B.PdxNode("locator",1,{},[]); root.children.append(loc)
    loc.children.append(B.PdxNode("muzzle",2,{"p":[float(v) for v in tip],"q":[float(v) for v in q_],"pa":["Weapon"]},[])); from lib import pdx_write as W_; W_.write(body,root); an=D.load_anim(a.src/f"{old}_attack.anim"); shots=[x*(an.frames-1)/an.fps for x in (0.10,0.43,0.76)]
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
if a.mount:  # the unit's entity is the mount, he is a figure on its saddle, as the game builds its cavalry. The mount's files are the same in every unit that rides it
    mp=next(a.mount.glob("*.mesh")); q=a.mount_slug; mm=D.load_mesh(mp); md=a.out/"gfx/models/units"/a.under/q; md.mkdir(parents=True,exist_ok=True); shutil.copyfile(mp,md/f"{q}.mesh"); have=[r for r in ("idle","move","attack","defend","retreat","death") if list(a.mount.glob(f"*_{r}.anim"))]
    for r in have: shutil.copyfile(next(a.mount.glob(f"*_{r}.anim")),md/f"{q}_{r}.anim")
    for t in ("diffuse","normal","specular"): shutil.copyfile(min(a.mount.glob(f"*{t}.dds"),key=lambda f:len(f.name)),md/f"{q}_{t}.dds")
    e=[x.replace(step,' ') for x in e]  # the horse walks, not he
    k=0.834*mm.height/m.height; e=[x.replace(f'name = "{u}_entity"',f'name = "{u}_rider_entity"').replace(' looping = no next_state = "attack"',"") for x in e]; e[e.index(f"\tscale = {a.scale}")]=f"\tscale = {k:.4f}"
    ms=lambda n,c,x,extra="",snd="":f'\tstate = {{ name = "{n}" animation = "{c}" animation_blend_time = {x} animation_speed = 1.0{extra}{snd or " "}}}'
    e+=["","entity = {",f'\tname = "{u}_entity"',f'\tpdxmesh = "{q}_mesh"','\tdefault_state = "idle"',ms("idle","idle",0.3),ms("move","move",0.3,"",'\n\t\tevent = { sound = { soundeffect = "horse_walking" } }\n\t'),ms("attack","retreat",0.3),ms("support_attack","retreat",0.3),ms("defend","idle",0.3),ms("retreat","retreat",0.3),ms("training","idle",0.3),ms("death","death",0.3," looping = no"),f'\tattach = {{ name = "rider" Saddle_Node = "{u}_rider_entity" }}',f"\tscale = {a.scale/k:.4f}","}"]
    mg=["# A mount. Every unit that rides it uses this one mesh.","objectTypes = {","\tpdxmesh = {",f'\t\tname = "{q}_mesh"',f'\t\tfile = "gfx/models/units/{a.under}/{q}/{q}.mesh"']
    for sh in B.read(mp).child("object").children:
        for n_,_ in enumerate([x for x in sh.children if x.name=="mesh"]): mg+=["\t\tmeshsettings = {",f'\t\t\tname = "{sh.name}"',f"\t\t\tindex = {n_}"]+[f'\t\t\ttexture_{t} = "{q}_{t}.dds"' for t in ("diffuse","normal","specular")]+['\t\t\tshader = "PdxMeshAdvanced"',"\t\t}"]
    mg+=[f'\t\tanimation = {{ id = "{r}" type = "{q}_{r}_animation" }}' for r in have]+["\t}","}"]; (ent/f"{q}.gfx").write_text("\n".join(mg)+"\n",encoding="utf-8",newline="\n"); (md/f"{q}.asset").write_text("\n".join(["# Animations"]+[f'animation = {{ name = "{q}_{r}_animation" file = "{q}_{r}.anim" }}' for r in have])+"\n",encoding="utf-8",newline="\n")
if a.country:  # the game looks for a country's own infantry under this name
    k_=len(e)-1-e[::-1].index(f'\tname = "{u}_entity"')-1; e+=["",*e[k_:]]; e[len(e)-1-e[::-1].index(f'\tname = "{u}_entity"')]=f'\tname = "{a.country}_infantry_entity"'
(ent/f"{u}.asset").write_text("\n".join(e)+"\n",encoding="utf-8",newline="\n")
(a.out/"CREDITS.md").write_text("# Credits for the animations\n\nThe unit animations use and change clips from these free collections, all released under CC0:\n\n- Mesh2Motion by Scott Petrovic, https://github.com/Mesh2Motion/mesh2motion-app\n- Universal Animation Library by Quaternius, https://quaternius.com\n- KayKit Character Pack Adventurers by Kay Lousberg, https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0\n",encoding="utf-8",newline="\n")
if a.table: shutil.copyfile(a.table,a.out/"ANIMATION-SOURCES.md")
for f in [*ent.glob("*"),dst/f"{u}.asset"]: t=re.sub(r'"[^"]*"|#.*','',f.read_text(encoding="utf-8")); assert t.count("{")==t.count("}"),f
used=set(re.findall(r'"(gfx/[^"]+)"',(ent/f"{u}.gfx").read_text(encoding="utf-8"))); assert all((a.out/x).is_file() for x in used),used
print("strike at %.2f s, body lands at %.2f s"%(strike,land)); print("\n".join(sorted(str(x.relative_to(a.out)) for x in a.out.rglob("*") if x.is_file())))
