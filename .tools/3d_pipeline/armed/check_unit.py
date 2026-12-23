"""check_unit.py <armed folder of a unit> [more]: the measured check over every frame of the six clips. No picture, no model, a few seconds a unit.

Prints one line for each fault and PASS or FAIL. A unit goes to a reviewer only after PASS. Lengths are in percent of the body's height."""
import json,sys; sys.dont_write_bytecode=True; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K),str(K/"tripo")]
from lib import pdx_deform as D; import clip_check as cc
from scipy.spatial import cKDTree as cKD
FPS=30.0
LIMIT=dict(ground=1.0,         # body over or under the ground, in clips where he stands
           dead_part=4.0,dead_arm=5.0,      # lowest point of any limb, trunk or head of a dead man over the ground
           thing_lies=1.5,     # a fallen thing over or under the ground
           fall=0.60,          # seconds from the hand to the ground
           fist=0.8,           # middle of a fist to the middle of what it holds
           closed=8,           # of 12 sides of the shaft that have hand near them
           in_arm=1.0,in_legs=2.0,in_head=2.0,in_trunk=6.0,  # share of the held thing inside each, percent of its points. A cheek rests on a gun's stock
           string=0.6,         # string to wrist, arm or head
           shield_arm=2.0,     # plate or strap to the skin of the forearm
           butt=2.5,          # butt of a gun to the shoulder when he aims
           in_horse=2.0,seat=16.0,  # rider: arms, head and held things in the horse, and the part of his trunk and skirt that the saddle takes
           torn=8,joint=48.0,wrist=75.0,edge=110.0)
PARTS={"legs":("UpLeg","Leg"),"feet":("Foot","ToeBase"),"arms":("Arm","ForeArm"),"hands":("Hand",),"trunk":("Hips","Spine","Spine01","Spine02","Shoulder"),"head":("neck","Neck","Head")}
def unit(v): return v/max(float(np.linalg.norm(v)),1e-12)
class Mount:
    """The horse under a rider, in the rider's own size: its skin in a frame, and where the saddle takes him."""
    def __init__(s,F,r):
        s.F=F; s.h=D.load_mesh(min(F.glob("*.mesh"),key=lambda f:len(f.name))); s.k=0.834*s.h.height/r.height; i=[b.split(":")[-1] for b in s.h.bones].index("Saddle_Node"); s.i,s.b,s.c=i,np.linalg.inv(s.h.inverse_bind)[i],{}
    def clip(s,role):
        role={"attack":"retreat","defend":"idle"}.get(role,role)
        if role not in s.c: s.c[role]=D.skinning_matrices(s.h,D.load_anim(next(s.F.glob(f"*_{role}.anim"))))
        return s.c[role]
    def frame(s,role,f): n=len(s.clip(role)); return f if f<n else n-1 if role=="death" else f%(n-1)
    def carry(s,role,M):
        out=[]
        for f,x in enumerate(M): B=s.clip(role)[s.frame(role,f)][s.i]@s.b; T=np.eye(4); T[:3,:3]=B[:3,:3]/np.cbrt(np.linalg.det(B[:3,:3])); T[:3,3]=B[:3,3]/s.k; out.append(np.einsum("ij,bjk->bik",T,x if x.shape[-2]==4 else np.concatenate([x,np.tile([[[0,0,0,1.0]]],(len(x),1,1))],1)))
        return np.array(out)
    def skin(s,role,f): return D.skin(s.h,s.clip(role)[s.frame(role,f)])/s.k
def check(F):
    mp=min(F.glob("*.mesh"),key=lambda q:len(q.name)); m=D.load_mesh(mp); P0=m.positions; H=float(m.height); T=m.triangles; B=[b.split(":")[-1] for b in m.bones]; bind=np.linalg.inv(m.inverse_bind); lead=m.joints[np.arange(len(P0)),m.weights.argmax(1)]; name=np.array(B)[lead]
    has=lambda b:b in B and (lead==B.index(b)).any(); grips=json.loads((F/"grips.json").read_text(encoding="utf-8")); told=json.loads((F/"class_clips.json").read_text(encoding="utf-8")); kind=told["class"]; roles=told["roles"]; bow=has("String") or "bow" in kind; two=kind in("two_hand","rifle"); aim=kind=="rifle"
    strings=[b for b in ("String","StringTop","StringEnd") if has(b)]; props=[b for b in ("Weapon","Shield") if has(b)]; loose=np.isin(name,["Weapon","Shield","Arrow",*strings]); body=~loose; bt=T[body[T].all(1)]
    base=lambda n:n.replace("Left","").replace("Right",""); of={k:np.array([base(n) in v for n in name])&body for k,v in PARTS.items()}; faults=[]; seen={}
    def bad(role,what,v,k): seen.setdefault((role,what),[]).append((float(v),int(k)))
    note={}; mount=Mount(Path((F/"mount.txt").read_text(encoding="utf-8").strip()),m) if (F/"mount.txt").is_file() else None
    def pose(role,an): M=D.skinning_matrices(m,an); return mount.carry(role,M) if mount else M
    def brief(role,k):
        """True when the held thing is inside the body for less than three frames in a row around k."""
        M=pose(role,D.load_anim(next(F.glob(f"*_{role}.anim")))); b="Shield" if bow else "Weapon"; on=name==b; tw=T[on[T].all(1)]; run=best=0
        for q in range(max(0,k-3),min(len(M),k+4)):
            X=D.skin(m,M[q]); W=np.vstack([X[on],X[tw].mean(1)]); mids=[(M[q][B.index(s+"Hand")]@np.append(grips[s]["middle"],1))[:3] for s in grips if holds.get(s)]; W=W[np.all([np.linalg.norm(W-c,axis=1)>0.055*H for c in mids],0)][::4]; run=run+1 if cc.points_inside_mesh(W,X[bt]).mean()>0.01 else 0; best=max(best,run)
        return best<3
    def keep(what,v,big=True): note[what]=max(note.get(what,-1e9),float(v)) if big else min(note.get(what,1e9),float(v))
    edge=None
    if (F/"weapon.json").is_file(): edge=np.array(json.loads((F/"weapon.json").read_text(encoding="utf-8")).get("edge",[0,0,0]))
    # the closed shape of each fist, once: it does not change in the clips
    holds={"Right":"Weapon" if has("Weapon") and not bow else None,"Left":"Weapon" if two else "Shield" if bow and has("Shield") else None}
    for s,g in grips.items():
        if holds.get(s) is None: continue
        own=(lead==B.index(s+"Hand"))&(np.linalg.norm(P0-np.array(g["middle"]),axis=1)<0.11*H); t=T[own[T].all(1)]; l=unit(np.array(g["line"])); u=unit(np.cross(l,[0.3,1,0.2])); w=np.cross(l,u); uv=np.array([(i,j,6-i-j) for i in range(7) for j in range(7-i)],float)/6; q=np.einsum("ui,tij->utj",uv,P0[t]).reshape(-1,3)-np.array(g["middle"]); a=np.arctan2(q@w,q@u); r=np.linalg.norm(q-(q@l)[:,None]*l,axis=1); near=(np.abs(q@l)<0.030*H)&(r<(g["radius"]+0.011)*H); n=np.unique(np.floor((a[near]+np.pi)/(np.pi/6))).size; keep(f"{s.lower()} fist closed on 12 sides",n)
        if n<LIMIT["closed"]: faults.append(f"{s.lower()} fist is open: hand on {n} of 12 sides of what it holds")
    for role in ("idle","move","attack","defend","retreat","death"):
        an=D.load_anim(next(F.glob(f"*_{role}.anim"))); M=pose(role,an); n=len(M); go=roles[role].get("let_go_frame") if role=="death" else None; go=n if go is None else go; Q=[D.skin(m,x) for x in M]; J=lambda k,b:(M[k][B.index(b)]@bind[B.index(b)])[:3,3]
        low=np.array([q[body,1].min() for q in Q])/H*100
        for k in range(n):
            if low[k]<-LIMIT["ground"]: bad(role,"body under the ground",-low[k],k)
            if not mount and role in("idle","attack","defend","death") and low[k]>LIMIT["ground"]: bad(role,"body over the ground",low[k],k)
        if role=="defend" and not mount:  # both soles bear him, unless he kneels
            for s in ("Left","Right"):
                on=np.isin(name,[s+"Foot",s+"ToeBase"]); v=max(q[on,1].min() for q in Q[::5])/H*100
                if v>2*LIMIT["ground"]: bad(role,s.lower()+" foot in the air",v,0)
        if mount:
            ht=mount.h.triangles; sat=range(0,go if role=="death" else n,4)
            for k in [*sat,*([n-1] if role=="death" else [])]:
                X=mount.skin(role,k); Y=X[ht]
                for b in props:
                    on=name==b; tw=T[on[T].all(1)]; v=float(cc.points_inside_mesh(np.vstack([Q[k][on],Q[k][tw].mean(1)])[::3],Y).mean()*100); keep(f"{b} in horse %",v)
                    if v>LIMIT["in_horse"]: bad(role,f"{b} runs into the horse, percent of it",v,k)
                for k_ in ("arms","hands","trunk","head","legs"):
                    v=float(cc.points_inside_mesh(Q[k][of[k_]][::3],Y).mean()*100); keep(k_+" in horse %",v)
                    if k_!="legs" and v>(LIMIT["seat"] if k_=="trunk" else LIMIT["in_horse"]): bad(role,f"his {k_} in the horse, percent",v,k)
                if k in sat: seat=J(k,"Hips"); near=cKD(np.vstack([X,Y.mean(1)])).query(Q[k][of["trunk"]|of["legs"]])[0].min()/H*100; keep("rider off the horse",near); (bad(role,"he floats over the saddle",near,k) if near>1.5 else None)
        if role=="death":
            end=Q[-1]
            for k_,on in of.items():
                for s in (("Left","Right") if k_ in("legs","feet","arms","hands") else ("",)):
                    o=on&np.array([x.startswith(s) for x in name]) if s else on
                    if not o.any(): continue
                    v=float(end[o,1].min()/H*100); keep("dead "+k_+" over ground",v)
                    if v>LIMIT["dead_arm" if k_ in("arms","legs") else "dead_part"]: bad(role,f"dead man's {s.lower()} {k_} over the ground".replace("  "," "),v,n-1)
            for b in props:
                on=name==b; y=np.array([q[on,1].min() for q in Q])/H*100; cen=np.array([q[on].mean(0) for q in Q]); still=next((k for k in range(go,n) if np.linalg.norm(cen[k:]-cen[-1],axis=1).max()<0.006*H),n-1); sec=(still-go+1)/FPS; keep(f"{b} falls s",sec); keep(f"{b} lies at",y[-1])
                if sec>LIMIT["fall"]: bad(role,f"{b} falls too slowly, seconds",sec,still)
                if y[-1]>LIMIT["thing_lies"]: bad(role,f"{b} hangs over the ground",y[-1],n-1)
                top=float(np.median(Q[-1][on,1])/H*100)
                if top>7: bad(role,f"{b} does not lie flat, middle over ground",top,n-1)
        hold=[k for k in range(n) if k<go]
        for s,b in holds.items():
            if b is None or s not in grips or (kind=="two_hand" and s=="Left" and role in("idle","death")): continue  # with a pole at his side one hand is free
            g=grips[s]; on=name==b; ih=B.index(s+"Hand"); W=P0[on]; l0=unit(np.array(g["line"])); 
            for k in hold:
                mid=(M[k][ih]@np.append(g["middle"],1))[:3]; ln=unit(M[k][ih][:3,:3]@l0); q=Q[k][on]-mid; al=q@ln
                # the held thing where it passes this fist: middle of its outline, sampled along its own length
                tw=T[on[T].all(1)]; 
                if k%3==0:
                    x=Q[k][tw]-mid; sg=x@ln; hit=(sg.min(1)<0)&(sg.max(1)>0)&(np.linalg.norm(x.mean(1),axis=1)<0.12*H)
                    if not hit.any(): bad(role,f"{s.lower()} fist holds nothing",99,k); continue
                    pts=[]
                    for tr,z in zip(x[hit],sg[hit]):
                        for i,j in ((0,1),(1,2),(2,0)):
                            if z[i]*z[j]<0: w=z[i]/(z[i]-z[j]); pts.append(tr[i]*(1-w)+tr[j]*w)
                    pts=np.array(pts); pts=pts-(pts@ln)[:,None]*ln; near=pts[np.linalg.norm(pts,axis=1)<0.045*H]
                    if not len(near): bad(role,f"{s.lower()} fist beside what it holds",9,k); continue
                    u=unit(np.cross(ln,[0.3,1,0.2])); w_=np.cross(ln,u); c=np.array([(near@u).max()+(near@u).min(),(near@w_).max()+(near@w_).min()])/2; off=float(np.linalg.norm(c)/H*100); iw=B.index(b); spin=max([float(np.degrees(np.arccos(np.clip((np.trace(M[x][iw][:3,:3].T@M[x+1][iw][:3,:3])-1)/2,-1,1)))) for x in (k-1,k) if 0<=x<n-1] or [0]); lim=max(LIMIT["fist"]*(2.0 if aim else 1.0),2.2 if spin>12 else 0); keep(f"{s.lower()} fist off",off)  # a gun is not round: sights and bolt lie on one side. In the few frames of a fast swing nobody sees two percent
                    if off>lim: bad(role,f"{s.lower()} fist off the middle of what it holds",off,k)
        for k in hold:
            for s in ("Right","Left"):
                e,h,f_=J(k,s+"ForeArm"),J(k,s+"Hand"),B.index(s+"Hand"); R=M[k][f_][:3,:3]; ax=unit(R@unit(bind[f_][:3,3]-bind[B.index(s+"ForeArm")][:3,3])); a=float(np.degrees(np.arccos(np.clip(ax@unit(h-e),-1,1)))); keep(f"{s.lower()} wrist deg",a)
                if a>LIMIT["wrist"]: bad(role,f"{s.lower()} wrist bent, degrees",a,k)
        for k in hold[::4]:
            X=Q[k]; mids=[(M[k][B.index(s+"Hand")]@np.append(grips[s]["middle"],1))[:3] for s in grips if holds.get(s)]
            for b in props:
                if b=="Shield" and not bow: continue
                on=name==b; W=X[on]; tw=T[on[T].all(1)]; W=np.vstack([W,X[tw].mean(1)]); far=np.all([np.linalg.norm(W-c,axis=1)>0.055*H for c in mids],0) if mids else np.ones(len(W),bool); W=W[far]; W=W[::max(1,len(W)//500)]
                if not len(W): continue
                inn=cc.points_inside_mesh(W,X[bt])
                if inn.any():
                    from scipy.spatial import cKDTree
                    near=np.where(body)[0]; who=name[near[cKDTree(X[near]).query(W[inn])[1]]]; total=len(W)
                    for k_,lim in (("arms",LIMIT["in_arm"]),("hands",3*LIMIT["in_arm"]),("legs",LIMIT["in_legs"]),("feet",LIMIT["in_arm"]),("head",LIMIT["in_head"]*(2 if aim else 1)),("trunk",LIMIT["in_trunk"])):
                        v=100*np.mean(np.isin([base(x) in PARTS[k_] for x in who],[True]))*len(who)/total; keep(f"{b} in {k_} %",v)
                        if v>lim: bad(role,f"{b} runs through his {k_}, percent of it",v,k)
            if aim and role in("attack","defend"):  # the butt rests at the shoulder
                c=np.append(np.array(json.loads((F/"weapon.json").read_text(encoding="utf-8"))["butt"]),1); c=(M[k][B.index("Weapon")]@c)[:3]; d=float(cKD(X[of["trunk"]|of["arms"]]).query(c)[0]/H*100); keep("butt to shoulder",d)
                if d>LIMIT["butt"]: bad(role,"butt away from the shoulder",d,k)
            for b in strings:
                st=X[name=="String"]; ends=[X[name==e] for e in strings if e!="String"]
                for e in ends:
                    if not len(e) or not len(st): continue
                    a_,b_=st.mean(0),e.mean(0); line=a_+(b_-a_)*np.linspace(0,1,30)[:,None]
                    for k_ in ("Left","Right"):
                        h,el=J(k,k_+"Hand"),J(k,k_+"ForeArm"); own=np.isin(name,[k_+"ForeArm"]); v=bool(cc.points_inside_mesh(line,X[bt[np.isin(name[bt],[k_+"ForeArm",k_+"Hand"]).all(1)]]).sum()>(3 if k_=="Right" else 0)) if own.any() else False
                        if v: bad(role,f"string through the {k_.lower()} arm",1,k)
                    hd=of["head"]; 
                    if hd.any() and cc.points_inside_mesh(line,X[bt[hd[bt].all(1)]]).any(): bad(role,"string through the head",1,k)
                break
            if has("Shield") and not bow:
                on=name=="Shield"; S=X[on]; h,e=J(k,"LeftHand"),J(k,"LeftForeArm"); fa_=X[name=='LeftForeArm']; tree=cKD(S); d=float(np.percentile(tree.query(fa_)[0],3)/H*100); d2=float(np.min(np.linalg.norm(S-(M[k][B.index("LeftHand")]@np.append(grips["Left"]["middle"],1))[:3],axis=1))/H*100); keep("shield to forearm",d); keep("shield's bar to left fist",d2)
                if d>LIMIT["shield_arm"]: bad(role,"shield away from the forearm",d,k)
                if d2>2.2: bad(role,"left fist holds no bar",d2,k)
        if role=="attack" and edge is not None and kind in("one_hand","two_hand") and np.linalg.norm(edge)>0:  # in the fast part of the blow the edge goes ahead
            on=np.where(name=="Weapon")[0]; g=np.array(grips["Right"]["middle"]); tip=on[np.linalg.norm(P0[on]-g,axis=1).argmax()]; tr=np.array([q[tip] for q in Q]); v=np.linalg.norm(np.diff(tr,axis=0),axis=1); k=int((-np.diff(tr[:,1])).argmax()); iw=B.index("Weapon"); ed=unit(M[k][iw][:3,:3]@edge); ln=unit(tr[k]-(M[k][iw]@np.append(g,1))[:3]); mv=tr[k+1]-tr[k]; mv=unit(mv-(mv@ln)*ln); a=float(np.degrees(np.arccos(np.clip(ed@mv,-1,1)))); keep("edge to the blow deg",a)
            if min(a,a)>LIMIT["edge"]: bad(role,"edge turned away from the blow, degrees",a,k)
        E=np.unique(np.sort(np.vstack([bt[:,[0,1]],bt[:,[1,2]],bt[:,[2,0]]]),1),axis=0); r0=np.linalg.norm(P0[E[:,0]]-P0[E[:,1]],axis=1)
        for k in range(0,n,2):
            l=np.linalg.norm(Q[k][E[:,0]]-Q[k][E[:,1]],axis=1); t=int(((l>3*r0)&(l>0.05*H)).sum()); keep("torn edges",t)
            if t>LIMIT["torn"]: bad(role,"torn skin, edges",t,k)
        for j,b in enumerate(B):
            if b in("Weapon","Shield","Arrow",*strings,"Hips"): continue
            p=m.parents[j]; R=np.array([M[k][p][:3,:3].T@M[k][j][:3,:3] for k in range(n)]); tr=np.einsum("kji,kji->k",R[:-1],R[1:]); a=np.degrees(np.arccos(np.clip((tr/np.maximum(np.cbrt(np.linalg.det(R[:-1])*np.linalg.det(R[1:])),1e-9)-1)/2,-1,1))); keep("fastest joint deg/frame",a.max())
            if a.max()>LIMIT["joint"]: bad(role,f"{b} jumps, degrees in one frame",a.max(),a.argmax())
    for (role,what),v in seen.items():
        if len(v)==1 and "runs through" in what and brief(role,v[0][1]): note["brief touches"]=note.get("brief touches",0)+1; continue  # one sampled frame: does it last a tenth of a second?
        w=max(v); faults.append(f"{role}: {what} {w[0]:.1f}, worst frame {w[1]}, {len(v)} frames")
    return kind,faults,note
if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).parent)); from loose import loose
    failed=0
    for f in sys.argv[1:]:
        f=Path(f); f=f/"armed" if (f/"armed").is_dir() else f; kind,faults,note=check(f); away=loose(f.parent/'sep' if (f.parent/'sep').is_dir() else f); faults+=[away] if away else []; failed+=bool(faults); print(f"{'FAIL' if faults else 'PASS'} {f.parent.name if f.name=='armed' else f.name} ({kind})"); [print("   -",x) for x in faults]; print("   measured:",", ".join(f"{k} {v:.1f}" for k,v in note.items()))
    sys.exit(1 if failed else 0)
