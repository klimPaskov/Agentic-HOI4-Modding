"""separate.py <unit folder with .mesh and .anim> <out folder>: one exported model becomes body, weapon and shield, each its own .mesh, the
props in their bone's own space, so an entity attached to bone Weapon or Shield sits where the single model had it. Checks every frame."""
import copy,sys,shutil; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_binary as B, pdx_write as W, pdx_deform as D
src,out=Path(sys.argv[1]),Path(sys.argv[2]); out.mkdir(parents=True,exist_ok=True); mp=next(src.glob("*.mesh")); stem=mp.stem; full=D.load_mesh(mp)
root=B.read(mp)
def show(n,d=0):
    if d<5: print("  "*d+n.name,{k:(len(v) if isinstance(v,(list,tuple)) and len(v)>4 else v) for k,v in n.attributes.items()} if hasattr(n,"attributes") else vars(n).keys())
    for c in n.children[:6 if d>2 else 99]: show(c,d+1)
if "-v" in sys.argv: show(root)
def cut(keep_bones,drop_bones,name,bone=None):
    """The triangles whose three corners follow `keep_bones` (or none of `drop_bones`), as their own file."""
    r=copy.deepcopy(root); ob=r.child("object"); total=0
    for sh in list(ob.children):
        sk=sh.child("skeleton"); local={int(j.properties["ix"][0]):j.name for j in sk.children}
        for m in [x for x in sh.children if x.name=="mesh"]:
            pr=m.properties; n=len(pr["p"])//3; ix=np.array(m.child("skin").properties["ix"]).reshape(n,4); w=np.array(m.child("skin").properties["w"]).reshape(n,4); w=np.where(ix>=0,w,-1)
            lead=np.array([local.get(int(ix[i,w[i].argmax()]),"") for i in range(n)]); on=np.isin(lead,keep_bones) if keep_bones else ~np.isin(lead,drop_bones)
            T=np.array(pr["tri"],int).reshape(-1,3); mixed=on[T].any(1)&~on[T].all(1); T=T[on[T].all(1)]; mixes.append(int(mixed.sum()))
            used=np.unique(T); re=np.full(n,-1); re[used]=np.arange(len(used)); total+=len(T)
            if not len(T): sh.children.remove(m); continue
            for k,v in list(pr.items()):
                if k=="tri": pr[k]=[int(x) for x in re[T].ravel()]
                elif len(v)%n==0 and len(v)>=n: pr[k]=[float(x) for x in np.array(v).reshape(n,-1)[used].ravel()]
            s=m.child("skin")
            if bone is None:
                for k in("ix","w"): v=np.array(s.properties[k]).reshape(n,4)[used].ravel(); s.properties[k]=[int(x) for x in v] if k=="ix" else [float(x) for x in v]
            else:
                I=full.inverse_bind[full.bones.index(bone)]; R=I[:3,:3]/np.cbrt(abs(np.linalg.det(I[:3,:3])))
                pr["p"]=[float(x) for x in (np.array(pr["p"]).reshape(-1,3)@I[:3,:3].T+I[:3,3]).ravel()]; pr["n"]=[float(x) for x in (np.array(pr["n"]).reshape(-1,3)@R.T).ravel()]
                if "ta" in pr: ta=np.array(pr["ta"]).reshape(-1,4); ta[:,:3]=ta[:,:3]@R.T; pr["ta"]=[float(x) for x in ta.ravel()]
                m.children.remove(s)
            q=np.array(pr["p"]).reshape(-1,3)
            if len(pr.get("boundingsphere",[]))==4: mid=(q.min(0)+q.max(0))/2; pr["boundingsphere"]=[float(x) for x in mid]+[float(np.linalg.norm(q-mid,axis=1).max())]
            bb=m.child("aabb")
            if bb: bb.properties["min"]=[float(x) for x in q.min(0)]; bb.properties["max"]=[float(x) for x in q.max(0)]
        if bone is not None: sh.children.remove(sk); sh.name=name
        if not any(x.name=="mesh" for x in sh.children): ob.children.remove(sh)
    if bone is not None and r.child("locator"): r.child("locator").children.clear()
    W.write(out/f"{name}.mesh",r); return total
mixes=[]; has=[b for b in("Weapon","Shield") if b in full.bones and (full.joints[np.arange(len(full.joints)),full.weights.argmax(1)]==full.bones.index(b)).any()]; tri={}
tri["body"]=cut(None,has,stem)
for b in has: tri[b]=cut([b],None,f"{stem}_{b.lower()}",b)
print("triangles",tri,"sum",sum(tri.values()),"of",len(full.triangles),"| triangles across the cut:",mixes)
body=D.load_mesh(out/f"{stem}.mesh"); print("body keeps bones:",[b for b in has if b in body.bones],"of",len(body.bones),len(full.bones))
lead=full.joints[np.arange(len(full.joints)),full.weights.argmax(1)]; worst=0
for a in sorted(src.glob("*.anim")):
    an=D.load_anim(a); M=D.skinning_matrices(full,an); shutil.copyfile(a,out/a.name)
    for b in has:
        i=full.bones.index(b); used=np.unique(full.triangles[(lead==i)[full.triangles].all(1)]); q=np.array(D.load_mesh(out/f"{stem}_{b.lower()}.mesh").positions)
        for k in range(0,len(M),max(1,len(M)//12)):
            bone=M[k][i]@np.linalg.inv(full.inverse_bind[i]); P=D.skin(full,M[k])[used]; worst=max(worst,float(np.abs(q@bone[:3,:3].T+bone[:3,3]-P).max()))
print("worst distance between the attached prop and the single model, share of height: %.6f"%(worst/full.height))
for f in src.glob("*.dds"): shutil.copyfile(f,out/f.name)
# the game's wiring: the body's entity attaches each prop to its bone, as vanilla's soldier attaches his rifle to Right_Hand_node
u=stem; g=["objectTypes = {"]; e=[]
for nm in [u]+[f"{u}_{b.lower()}" for b in has]:
    g+=[f'\tpdxmesh = {{',f'\t\tname = "{nm}_mesh"',f'\t\tfile = "gfx/models/units/{u}/{nm}.mesh"']
    if nm==u: g+=[f'\t\tanimation = {{ id = "{r}" type = "{u}_{r}_animation" }}' for r in ("idle","move","attack","defend","retreat","death")]
    g+=["\t}"]
g+=["}"]
for r in ("idle","move","attack","defend","retreat","death"): e+=[f'animation = {{ name = "{u}_{r}_animation" file = "{u}_{r}.anim" }}']
for b in has: e+=["entity = {",f'\tname = "{u}_{b.lower()}_entity"',f'\tpdxmesh = "{u}_{b.lower()}_mesh"',"\tscale = 1.0","}"]
e+=["entity = {",f'\tname = "{u}_entity"',f'\tpdxmesh = "{u}_mesh"','\tdefault_state = "idle"']
e+=[f'\tstate = {{ name = "{r}" animation = "{r}" animation_blend_time = {0.0 if r=="move" else 0.3} animation_speed = 1.0{" looping = no" if r=="death" else ""} }}' for r in ("idle","move","attack","defend","retreat","death")]
e+=[f'\tattach = {{ name = "{b.lower()}" {b} = "{u}_{b.lower()}_entity" }}' for b in has]+["\tscale = 0.8","}"]
(out/f"{u}.gfx").write_text("\n".join(g)+"\n",encoding="utf-8",newline="\n"); (out/f"{u}.asset").write_text("\n".join(e)+"\n",encoding="utf-8",newline="\n")

for f in src.glob("*.png"): shutil.copyfile(f,out/f.name)
