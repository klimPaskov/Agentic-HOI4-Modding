"""glb_to_mesh.py <rigged .glb> <out folder> <stem> [--height 7.35]: a game model straight from Tripo's rigged export, no Blender.

One .mesh with the body and its textures. Finger and end joints give their weight to the hand, foot or head they hang on, each point keeps its
four strongest joints, the figure is scaled to `height` units and stands on the ground at the origin, facing -Z, as the game's infantry."""
import argparse,io,json,struct,sys; from pathlib import Path; import numpy as np; from PIL import Image
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_binary as B, pdx_write as W, pdx_deform as D; from lib.tripo_arm_seat import get
KEEP=["Hips","LeftUpLeg","LeftLeg","LeftFoot","LeftToeBase","RightUpLeg","RightLeg","RightFoot","RightToeBase","Spine","Spine1","Spine2","LeftShoulder","LeftArm","LeftForeArm","LeftHand","Neck","Head","RightShoulder","RightArm","RightForeArm","RightHand","Weapon","Shield"]
OUT={"Spine1":"Spine01","Spine2":"Spine02","Neck":"neck"}  # the names the kit's exports use
ap=argparse.ArgumentParser(); ap.add_argument("glb",type=Path); ap.add_argument("out",type=Path); ap.add_argument("stem"); ap.add_argument("--height",type=float,default=7.35); ap.add_argument("--texture",type=int,default=1024); ap.add_argument("--without",nargs="*",default=[],help="names of meshes to leave out, such as a weapon that came with the body"); a=ap.parse_args(); a.out.mkdir(parents=True,exist_ok=True)
raw=a.glb.read_bytes(); jl=struct.unpack("<I",raw[12:16])[0]; doc=json.loads(raw[20:20+jl]); blob=bytearray(raw[28+jl:]); N=doc["nodes"]; sk=doc["skins"][0]; J=sk["joints"]; short=lambda i:N[i].get("name","").split(":")[-1]
ib=np.asarray(get(doc,blob,sk["inverseBindMatrices"])).astype(float).reshape(-1,4,4).transpose(0,2,1); rest={j:np.linalg.inv(m) for j,m in zip(J,ib)}; up={c:i for i,n in enumerate(N) for c in n.get("children",[])}
def home(j):  # the kept joint a finger, toe end or head end belongs to
    while j in up and short(j) not in KEEP: j=up[j]
    if short(j) not in KEEP: raise SystemExit(f"joint {short(j)} hangs on no known joint")
    return j
def local(n):
    if "matrix" in n: return np.array(n["matrix"],float).reshape(4,4).T
    from scipy.spatial.transform import Rotation as R
    m=np.eye(4); m[:3,:3]=R.from_quat(n.get("rotation",[0,0,0,1])).as_matrix()*np.array(n.get("scale",[1,1,1])); m[:3,3]=n.get("translation",[0,0,0]); return m
used=[j for j in J if short(j) in KEEP]; missing=[k for k in KEEP[:22] if k not in [short(j) for j in used]]
if missing: raise SystemExit(f"the rig has no {', '.join(missing)}: export it with Tripo's humanoid rig")
parts=[]
for n in N:
    if "mesh" not in n or "skin" not in n or doc["meshes"][n["mesh"]].get("name") in a.without: continue
    for p in doc["meshes"][n["mesh"]]["primitives"]:
        g=lambda k:np.asarray(get(doc,blob,p["attributes"][k])); P,No,U=g("POSITION").astype(float),g("NORMAL").astype(float),g("TEXCOORD_0").astype(float); ji,w=g("JOINTS_0").astype(int),g("WEIGHTS_0").astype(float); w=w/np.maximum(w.sum(1,keepdims=True),1e-9); T=np.asarray(get(doc,blob,p["indices"])).astype(int).reshape(-1,3)
        used_=np.unique(T); new_ix=np.full(len(P),-1); new_ix[used_]=np.arange(len(used_)); P,No,U,ji,w,T=P[used_],No[used_],U[used_],ji[used_],w[used_],new_ix[T]  # points without a face stay out
        dense=np.zeros((len(P),len(used))); col=np.array([used.index(home(j)) for j in J])
        for k in range(ji.shape[1]): np.add.at(dense,(np.arange(len(P)),col[ji[:,k]]),w[:,k])
        fing=np.zeros((len(P),2,4,3)); nj=[short(j) for j in J]  # how much each point belongs to the three links of each finger: a fist closes with them
        for k in range(ji.shape[1]):
            for q_,sd_ in enumerate(("Left","Right")):
                for f_,fn_ in enumerate(("Index","Middle","Ring","Pinky")):
                    for l_ in range(1,5):
                        if sd_+"Hand"+fn_+str(l_) in nj: fing[:,q_,f_,min(l_,3)-1]+=w[:,k]*(ji[:,k]==nj.index(sd_+"Hand"+fn_+str(l_)))
        fingers=globals().get("fingers",[])+[fing]
        first=dense/np.maximum(dense.sum(1,keepdims=True),1e-9)
        # skin that lies beside another limb is sometimes tied to it: a skirt to the hand that hung next to it. An arm keeps only skin near its own bones, and arm and leg share none
        nm=[short(j) for j in used]; tall=float(np.ptp(P[:,1])) or 1.0; at={n_:rest[j][:3,3] for n_,j in zip(nm,used)}; cut_=0
        for sd in ("Left","Right"):
            low=[nm.index(sd+"ForeArm"),nm.index(sd+"Hand")]; e_,h_=at[sd+"ForeArm"],at[sd+"Hand"]; end=h_+(h_-e_)*0.45; ax=end-e_; q=np.clip((P-e_)@ax/(ax@ax),0,1); far=np.linalg.norm(P-e_-q[:,None]*ax,axis=1); own=np.isin(dense.argmax(1),low); near=2.3*float(np.median(far[own])) if own.any() else 0.05*tall
            stray=(dense[:,low].sum(1)>0)&((far>near)|~(own|(dense.argmax(1)==nm.index(sd+"Arm")))); cut_+=int((dense[stray][:,low].sum(1)>0.02).sum()); dense[np.ix_(stray,low)]=0
        legs=[i_ for i_,n_ in enumerate(nm) if n_.endswith(("UpLeg","Leg","Foot","ToeBase"))]; arms=[i_ for i_,n_ in enumerate(nm) if n_.endswith(("ForeArm","Hand"))]; onarm=np.isin(dense.argmax(1),arms)&(dense.sum(1)>0); dense[np.ix_(onarm,legs)]=0
        hipy=max(at["LeftUpLeg"][1],at["RightUpLeg"][1]); dense[:,legs]*=np.clip((hipy+0.10*tall-P[:,1])/(0.05*tall),0,1)[:,None]*np.where(P[:,1]>hipy,1-np.clip(dense[:,[nm.index("LeftArm"),nm.index("RightArm")]].sum(1)/0.15,0,1),1)[:,None]  # a leg does not pull the chest
        # a loose piece on the back, such as a quiver, hangs on the chest and not on the arm beside it
        _,wl=np.unique(np.round(P/tall,5),axis=0,return_inverse=True); wl=wl.ravel(); par_=np.arange(wl.max()+1)
        while True:
            t_=par_[wl[T]].min(1); new_=par_.copy(); [np.minimum.at(new_,wl[T[:,i_]],t_) for i_ in range(3)]
            new_=new_[new_]
            if (new_==par_).all(): break
            par_=new_
        g_=grp_=par_[wl]; back_=min(at["LeftArm"][2],at["RightArm"][2])-0.05*tall
        pack=np.zeros(len(P),bool)
        for r_ in np.unique(g_):
            q_=g_==r_
            if q_.sum()<0.15*len(P) and P[q_,2].mean()<back_ and P[q_,1].mean()>at["Spine01" if "Spine01" in at else "Spine1"][1]-0.05*tall: pack|=q_
        if pack.any():  # all of it as one piece, which moves as the back under it does
            from scipy.spatial import cKDTree
            rest_=np.where(~pack)[0]; d_,k_=cKDTree(P[rest_]).query(P[pack],k=4); under=np.unique(rest_[k_[d_<0.05*tall]]); mean=(first[under] if len(under) else first[rest_[k_[:,0]]]).mean(0)
            for sd in ("Left","Right"): mean[nm.index(sd+"Shoulder")]+=0.5*mean[[nm.index(sd+x) for x in ("Arm","ForeArm","Hand")]].sum(); mean[[nm.index(sd+x) for x in ("Arm","ForeArm","Hand")]]=0
            mean[[i_ for i_,n_ in enumerate(nm) if n_.endswith(("Leg","Foot","ToeBase","Head"))]]=0; mean[np.argsort(-mean)[4:]]=0; mean/=mean.sum(); first[pack]=mean; dense[pack]=mean; pack_told={"weights":{n_:float(v_) for n_,v_ in zip(nm,mean) if v_>0},"side":"Right" if mean[nm.index("RightShoulder")]>=mean[nm.index("LeftShoulder")] else "Left"}; loose_=globals().get("loose_",0)+int(pack.sum())
        lost=dense.sum(1)<0.05
        if lost.any():
            from scipy.spatial import cKDTree
            good=np.where(~lost&~np.isin(dense.argmax(1),arms))[0]; dense[lost]=dense[good[cKDTree(P[good]).query(P[lost])[1]]]
        dense/=dense.sum(1,keepdims=True)
        # around every point that was cut the ties run over into each other, else the skin tears at the edge of the cut
        _,weld=np.unique(np.round(P/tall,5),axis=0,return_inverse=True); weld=weld.ravel(); nw=weld.max()+1; e=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); e=np.unique(np.sort(weld[e],1),axis=0); e=e[e[:,0]!=e[:,1]]; cnt=np.bincount(weld,minlength=nw).astype(float); Wt=np.zeros((nw,dense.shape[1])); np.add.at(Wt,weld,dense); Wt/=cnt[:,None]
        soft=np.zeros(nw,bool); soft[weld[np.abs(dense-first).sum(1)>0.04]]=True
        for _ in range(2): g_=soft.copy(); g_[e[soft[e[:,0]],1]]=True; g_[e[soft[e[:,1]],0]]=True; soft=g_
        deg=np.bincount(e.ravel(),minlength=nw).astype(float)
        for _ in range(6): S_=np.zeros_like(Wt); np.add.at(S_,e[:,0],Wt[e[:,1]]); np.add.at(S_,e[:,1],Wt[e[:,0]]); q=soft&(deg>0); Wt[q]=0.5*Wt[q]+0.5*S_[q]/deg[q][:,None]
        # a coat's skirt that is a piece of its own ends in an open rim under the belt: at that rim it moves as the belt over it does, and less and less so further down. Else a gap opens at his back when he bends
        from scipy.spatial import cKDTree
        place_=np.zeros((nw,3)); place_[weld]=P; piece=np.zeros(nw,int); piece[weld]=grp_; busy=np.zeros(nw,bool); busy[weld[pack]]=True; e3=np.sort(np.vstack([weld[T[:,[0,1]]],weld[T[:,[1,2]]],weld[T[:,[2,0]]]]),1); u3,c3=np.unique(e3,axis=0,return_counts=True); rim=np.zeros(nw,bool); rim[u3[c3==1].ravel()]=True
        for r_ in np.unique(piece):
            own_=piece==r_
            if own_.sum()<60 or busy[own_].any(): continue
            high=place_[own_,1].max(); edge_=np.where(own_&rim&(place_[:,1]>high-0.03*tall))[0]; over=np.where(~own_&~busy)[0]
            if len(edge_)<8 or not hipy-0.05*tall<high<hipy+0.20*tall: continue
            d_,k_=cKDTree(place_[over]).query(place_[edge_]); ok_=d_<0.05*tall
            if ok_.sum()<8: continue
            edge_,lead_=edge_[ok_],over[k_[ok_]]; mine=np.where(own_)[0]; dd,kk=cKDTree(place_[edge_]).query(place_[mine],k=min(4,len(edge_))); f_=1/np.maximum(dd,1e-4); f_/=f_.sum(1,keepdims=True); told_=(Wt[lead_][kk]*f_[:,:,None]).sum(1); down=np.clip((high-place_[mine,1])/(0.16*tall),0,1); n_=1-down*down*(3-2*down); Wt[mine]=(1-n_)[:,None]*Wt[mine]+n_[:,None]*told_; soft[mine[n_>0]]=True; seam_n=globals().get("seam_n",0)+len(edge_)
        if pack.any(): soft[weld[pack]]=False
        dense=np.where(soft[weld][:,None],Wt[weld],dense); dense/=dense.sum(1,keepdims=True); strays=globals().get("strays",0)+cut_
        parts.append((P,No,U,T,dense))
P=np.vstack([p[0] for p in parts]); H=float(np.ptp(P[:,1])); s=a.height/H; hips=rest[next(j for j in used if short(j)=="Hips")][:3,3]
A=np.diag([s,s,-s,1.0]); mid=(P.min(0)+P.max(0))/2; A[:3,3]=-A[:3,:3]@np.array([mid[0],P[:,1].min(),mid[2]]); Ai=np.linalg.inv(A); F=np.diag([1.0,1,-1])
order=[]
for k in KEEP:
    for j in used:
        if short(j)==k: order.append(j)
node=lambda name,depth,props=None:B.PdxNode(name,depth,dict(props or {}),[])
root=node("File",0); obj=node("object",1); shape=node(a.stem+"Shape",2); fl=lambda x:[float(v) for v in np.asarray(x).ravel()]; tri=0; most=0
for q,(P_,No,U,T,dense) in enumerate(parts):
    X=P_@A[:3,:3].T+A[:3,3]; Nn=No@F; T=T[:,[0,2,1]]  # the game's space is mirrored, so the winding turns
    order_ix=np.array([order.index(j) for j in used]); d=np.zeros_like(dense); d[:,order_ix]=dense; top=np.argsort(-d,1)[:,:4]; w=np.take_along_axis(d,top,1); w=np.maximum(w-0.98*np.sort(d,1)[:,-5][:,None],0); w/=w.sum(1,keepdims=True); most=max(most,int((d>1e-4).sum(1).max()))
    e1,e2=X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]; u1,u2=U[T[:,1]]-U[T[:,0]],U[T[:,2]]-U[T[:,0]]; det=u1[:,0]*u2[:,1]-u2[:,0]*u1[:,1]; ok=np.abs(det)>1e-14; det=np.where(ok,det,1); tn=(e1*u2[:,1:]-e2*u1[:,1:])/det[:,None]*ok[:,None]; bn=(e2*u1[:,:1]-e1*u2[:,:1])/det[:,None]*ok[:,None]; t=np.zeros_like(X); b=np.zeros_like(X)
    for c in range(3): np.add.at(t,T[:,c],tn); np.add.at(b,T[:,c],bn)
    t-=(t*Nn).sum(1,keepdims=True)*Nn; l=np.linalg.norm(t,axis=1,keepdims=True); alt=np.cross(Nn,[0,1.0,0.01]); t=np.where(l>1e-12,t/np.maximum(l,1e-12),alt/np.maximum(np.linalg.norm(alt,axis=1,keepdims=True),1e-12)); hand=np.sign((np.cross(Nn,t)*b).sum(1)); hand[hand==0]=1
    m=node("mesh",3,{"p":fl(X),"n":fl(Nn),"ta":fl(np.c_[t,hand]),"u0":fl(U),"tri":[int(v) for v in T.ravel()]}); c=(X.min(0)+X.max(0))/2; m.properties["boundingsphere"]=fl(c)+[float(np.linalg.norm(X-c,axis=1).max())]
    m.children=[node("aabb",4,{"min":fl(X.min(0)),"max":fl(X.max(0))}),node("material",4,{"shader":["PdxMeshAdvanced"],"diff":[""],"n":[""],"spec":[""]}),node("skin",4,{"bones":[4],"ix":[int(v) if x>0 else -1 for v,x in zip(top.ravel(),w.ravel())],"w":fl(np.where(w>0,w,0))})]; shape.children.append(m); tri+=len(T)
skel=node("skeleton",3); G=np.diag([1.0,1,-1,1])
for i,j in enumerate(order):
    k=up.get(j)
    while k is not None and k not in order: k=up.get(k)
    M=rest[j].copy(); M[:3,:3]/=np.cbrt(np.linalg.det(M[:3,:3])); bind=np.eye(4); bind[:3,:3]=F@M[:3,:3]@F; bind[:3,3]=A[:3,:3]@M[:3,3]+A[:3,3]; inv=np.linalg.inv(bind); pr={"ix":[i]}
    if k is not None: pr["pa"]=[order.index(k)]
    pr["tx"]=fl(inv[:3,:4].T); skel.children.append(node(OUT.get(short(j),short(j)),4,pr))
shape.children.append(skel); obj.children=[shape]; root.children=[obj,node("locator",1)]; W.write(a.out/f"{a.stem}.mesh",root)
import re; fj={short(j):(A[:3,:3]@rest[j][:3,3]+A[:3,3]).tolist() for j in J}; (a.out/"hands.json").write_text(json.dumps({sd:{m_.group(1):v for k,v in fj.items() if (m_:=re.fullmatch(sd+"Hand([A-Z][a-z]+[1-4])",k))} for sd in ("Left","Right")}),encoding="utf-8")  # where the finger joints lie: they say how a fist holds
np.save(a.out/"fingers.npy",np.vstack(fingers).astype(np.float32))
if "pack_told" in globals(): import json; (a.out/"pack.json").write_text(json.dumps(pack_told),encoding="utf-8")
mat=doc["materials"][0]; pbr=mat["pbrMetallicRoughness"]
def image(ref):
    if ref is None: return None
    t=doc["textures"][ref["index"]]; i=doc["images"][t.get("source",t.get("extensions",{}).get("EXT_texture_webp",{}).get("source"))]; v=doc["bufferViews"][i["bufferView"]]; o=v.get("byteOffset",0); im=Image.open(io.BytesIO(bytes(blob[o:o+v["byteLength"]]))).convert("RGB"); return im.resize((a.texture,a.texture),Image.LANCZOS)
col,nor,rm=image(pbr.get("baseColorTexture")),image(mat.get("normalTexture")),image(pbr.get("metallicRoughnessTexture"))
if col is None or nor is None: raise SystemExit("the export has no colour map or no normal map: press PBR in Tripo and export again")
gloss=[round(x) for x in np.interp(np.linspace(0,255,256),[0,255],[0,255])]; z=Image.new("L",col.size,0); r,g_,_=nor.split(); Image.merge("RGBA",(z,r,z,g_)).save(a.out/f"{a.stem}_normal.dds",pixel_format="DXT5"); col.convert("RGBA").save(a.out/f"{a.stem}_diffuse.dds",pixel_format="DXT5")
if rm is not None: q=np.asarray(rm).astype(float); gl=np.clip((255-q[:,:,1])*1.0,0,None); p95=np.percentile(gl,95); gl=gl*min(1,110/max(p95,1)) if p95>0 else gl; mt=q[:,:,2]*0.3; al=Image.fromarray(np.uint8(np.clip(gl,0,255))); me=Image.fromarray(np.uint8(np.clip(mt,0,255)))
else: al,me=Image.new("L",col.size,80),z
Image.merge("RGBA",(z,Image.new("L",col.size,56),me,al)).save(a.out/f"{a.stem}_specular.dds",pixel_format="DXT5")
m=D.load_mesh(a.out/f"{a.stem}.mesh"); print(f"{a.stem}: {len(m.triangles)} triangles, {len(m.positions)} points, {len(m.bones)} bones, height {m.height:.2f}, joints on one point {most} (four are kept), points untied from a limb they only lay beside {strays}, tied to the back {globals().get("loose_",0)}, joined at the waist {globals().get("seam_n",0)}, points without a face {len(m.positions)-len(np.unique(m.triangles))}")
