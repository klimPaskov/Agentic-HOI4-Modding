"""fit_fist.py <folder with .mesh and hands.json> [--right r] [--left r] [--mirror Right|Left]: a fist that really holds.

r is the radius of what the fist holds, in heights of the body. The finger joints say how the fist lies: the line of the knuckles is the line of
the shaft. Around it the tunnel is measured, then the hand's surface moves in or out, along lines from the shaft's middle, until fingers and palm
lie on the shaft. --mirror takes the named hand away and puts the other hand's mirror image there: same skin, no foreign fist.
Writes grips.json: middle, line and radius of both hands in the model's space."""
import json,sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
F=Path(sys.argv[1]); opt=lambda k:sys.argv[sys.argv.index(k)+1] if k in sys.argv else None
mp=next(F.glob("*.mesh")); told=json.loads((F/"hands.json").read_text(encoding="utf-8")); m=D.load_mesh(mp); P=m.positions.copy(); T=m.triangles; H=m.height; bn=[b.split(":")[-1] for b in m.bones]; at=lambda n:np.linalg.inv(m.inverse_bind)[bn.index(n)][:3,3]; lead=m.joints[np.arange(len(P)),m.weights.argmax(1)]; unit=lambda v:v/np.linalg.norm(v)
def frame(side,mid,line):
    """The hand's own axes: along the forearm, along the shaft, out of the back of the hand."""
    f=unit(at(side+"Hand")-at(side+"ForeArm")); a=unit(line-(line@f)*f); return np.stack([f,a,np.cross(f,a)],1)
def samples(Q,tri,step):
    q=Q[tri]; n=np.clip(np.ceil(np.linalg.norm(q-q[:,[1,2,0]],axis=2).max(1)/step),1,8).astype(int); out=[Q[np.unique(tri)]]
    for k in np.unique(n):
        u=np.array([(i,j,k-i-j) for i in range(k+1) for j in range(k+1-i)],float)/k; out.append(np.einsum("si,tij->tsj",u,q[n==k]).reshape(-1,3))
    return np.vstack(out)
def hand_points(side,mid,wide=0.075): return (np.isin(lead,[bn.index(side+"Hand")]))&(np.linalg.norm(P-mid,axis=1)<wide*H)
solid=set()
def start(side):
    j=told[side]; K_={k:np.array(v) for k,v in j.items()}; line=unit(K_["Index1"]-K_["Pinky1"]); line=line if line[2]<0 else -line; mid=np.mean([K_[f+str(i)] for f in ("Index","Middle","Ring","Pinky") for i in (1,2,3)],0)
    h_=at(side+"Hand"); f_=unit(h_-at(side+"ForeArm"))
    if (mid-h_)@f_<0.004*H:  # the rig put the fingers behind the wrist: a solid fist without fingers. Its shape says where it is, at the end of the arm
        q_=P[(lead==bn.index(side+"Hand"))&(np.linalg.norm(P-h_,axis=1)<0.11*H)]; l_=(q_-h_)@f_; end_=np.percentile(l_,99); q_=q_[l_>end_-0.045*H]; line=unit(line-(line@f_)*f_); lo_,hi_=np.percentile(q_,3,axis=0),np.percentile(q_,97,axis=0); c_=(lo_+hi_)/2; mid=c_+f_*((h_-c_)@f_+end_-0.024*H); solid.add(side); print(side.lower(),"fingers lie behind the wrist: the fist is found by its shape")
    return mid,line
def around(S,mid,line):
    q=S-mid; s=q@line; r=q-s[:,None]*line; return s,np.linalg.norm(r,axis=1),r
def tunnel(side,mid,line):
    """The line near the knuckles' line round which the fist leaves most room, still closed round it."""
    on=hand_points(side,mid); tri=T[on[T].all(1)]; S=samples(P,tri,0.004*H); X=frame(side,mid,line); best=None; rng=np.random.default_rng(7)
    def score(p):
        l=unit(line+X[:,0]*p[0]+X[:,2]*p[1]); c=mid+H*(X[:,0]*p[2]+X[:,2]*p[3]); s,r,v=around(S,c,l); near=(np.abs(s)<0.030*H); u=unit(np.cross(l,X[:,2])); w=np.cross(l,u); a=np.arctan2(v@w,v@u); room=np.percentile(r[near],2)/H if near.any() else 0; shut=np.unique(np.floor((a[near&(r<0.024*H)]+np.pi)/(np.pi/6))).size; return min(room,0.013)-0.0020*max(0,11-shut)-0.012*np.hypot(p[0],p[1])-0.6*max(0,np.hypot(p[2],p[3])-0.007),l,c,room,shut
    p=np.zeros(4); best=score(p); size=np.array([0.25,0.25,0.010,0.010])
    for k in range(700):
        q=p+rng.normal(size=4)*size*(1-k/800); t=score(q)
        if t[0]>best[0]: best,p=t,q
    return best[2],best[1],best[3],best[4],np.degrees(np.arctan(np.hypot(p[0],p[1])))
def fit(side,mid,line,r):
    """What would lie inside the shaft goes out to its surface, straight away from its middle, and the skin around follows softly: no spike, no
    tear. One pass, call it a few times."""
    on=hand_points(side,mid,0.11); tri=T[on[T].all(1)]; _,weld=np.unique(np.round(P/H,5),axis=0,return_inverse=True); weld=weld.ravel(); nw=weld.max()+1; e=np.vstack([tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]]); e=np.unique(np.sort(weld[e],1),axis=0); e=e[e[:,0]!=e[:,1]]; deg=np.maximum(np.bincount(e.ravel(),minlength=nw),1).astype(float)
    n=np.cross(P[tri[:,1]]-P[tri[:,0]],P[tri[:,2]]-P[tri[:,0]]); n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-12); lid=np.abs(n@line)>0.62; along=tri[~lid]  # a face that closes the end of the fist is a lid: the shaft goes through it, as it leaves a real fist
    need=np.zeros(nw); s,rho,v=around(P,mid,line); part=np.zeros(len(P),bool); part[along]=True; inside=on&part&(rho<r*H)&(np.abs(s)<0.07*H); np.maximum.at(need,weld[inside],r*H-rho[inside])
    for u in np.array([(i,j,6-i-j) for i in range(7) for j in range(7-i)],float)/6:  # also where a face cuts through the shaft between its corners
        q=np.einsum("i,tij->tj",u,P[along]); s,rho,_=around(q,mid,line); d=np.where(np.abs(s)<0.07*H,np.maximum(r*H-rho,0),0)
        for k in range(3): np.maximum.at(need,weld[along[:,k]],d*np.clip(1.6*u[k],0,1))
    need=np.minimum(need,0.004*H); go=need.copy()
    for _ in range(14): a=np.zeros(nw); np.add.at(a,e[:,0],go[e[:,1]]); np.add.at(a,e[:,1],go[e[:,0]]); go=np.maximum(need,0.90*a/deg)
    g=go[weld]*on; s,rho,v=around(P,mid,line); away=v/np.maximum(rho,1e-9)[:,None]; P[on]+=away[on]*(0.7*g[on])[:,None]; return float(g.max()/H)
root=B.read(mp); meshes=[x for sh in root.child("object").children for x in sh.children if x.name=="mesh"]; grips={}
if opt("--mirror"):
    bad=opt("--mirror"); good="Left" if bad=="Right" else "Right"; mg,lg=start(good); X=frame(good,mg,lg)
    try: mb,lb=start(bad)
    except KeyError: mb,lb=mg*[-1,1,1],lg*[-1,1,1]
    Y=frame(bad,mb,lb); flip=np.diag([1.0,1,-1]); R=Y@flip@X.T; hg,hb=at(good+"Hand"),at(bad+"Hand"); part=float(opt("--from") or 0); arm=np.linalg.norm(at(good+"Hand")-at(good+"ForeArm")); cut=-0.004*H-part*arm; fore=lambda side,Q:(Q-at(side+"Hand"))@unit(at(side+"Hand")-at(side+"ForeArm")); ofs=0
    for x in meshes:
        pr=x.properties; n=len(pr["p"])//3; p=np.array(pr["p"]).reshape(-1,3); t=np.array(pr["tri"]).reshape(-1,3); ld=lead[ofs:ofs+n]; ofs+=n; sk=x.child("skin").properties; ix=np.array(sk["ix"]).reshape(n,4); w=np.array(sk["w"]).reshape(n,4)
        def span(side,back,p=p,ld=ld):  # the points of a hand, and of its forearm as far as `back`
            h_=at(side+"Hand"); ax_=unit(h_-at(side+"ForeArm")); q_=p-h_; l_=q_@ax_; thin=np.linalg.norm(q_-l_[:,None]*ax_,axis=1); return (np.isin(ld,[bn.index(side+"Hand")])&(np.linalg.norm(q_,axis=1)<0.11*H)&(l_>back))|(np.isin(ld,[bn.index(side+"Hand"),bn.index(side+"ForeArm")])&(thin<(0.030 if not part else 0.12)*H)&(l_>back)&(np.linalg.norm(q_,axis=1)<0.13*H+part*arm))
        away=span(bad,cut)
        if part: h_=at(bad+"Hand"); ax_=unit(h_-at(bad+"ForeArm")); q_=p-h_; l_=q_@ax_; away|=(l_>cut)&(l_<0.13*H)&(np.linalg.norm(q_-l_[:,None]*ax_,axis=1)<0.050*H)  # and whatever else the old cut left there, on any bone
        take=span(good,cut-(0.018 if not part else 0.032)*H)
        t_keep=t[~away[t].any(1)]; t_new=t[take[t].all(1)]; used=np.unique(t_new)
        if not len(used): continue
        re=np.full(n,-1); re[used]=np.arange(len(used))+n; conv=lambda v:v@R.T; ids={int(j.properties["ix"][0]):j.name.split(":")[-1] for sh in root.child("object").children for j in (sh.child("skeleton").children if sh.child("skeleton") else [])}; bone=next(k for k,v in ids.items() if v==bad+"Hand")
        pr["p"]=[float(v) for v in np.vstack([p,conv(p[used]-hg)+hb]).ravel()]; pr["n"]=[float(v) for v in np.vstack([np.array(pr["n"]).reshape(-1,3),conv(np.array(pr["n"]).reshape(-1,3)[used])]).ravel()]; ta=np.array(pr["ta"]).reshape(-1,4); tb=ta[used].copy(); tb[:,:3]=conv(tb[:,:3]); tb[:,3]*=-1; pr["ta"]=[float(v) for v in np.vstack([ta,tb]).ravel()]; u0=np.array(pr["u0"]).reshape(-1,2); pr["u0"]=[float(v) for v in np.vstack([u0,u0[used]]).ravel()]; pr["tri"]=[int(v) for v in np.vstack([t_keep,re[t_new][:,[0,2,1]]]).ravel()]
        name={v:k for k,v in ids.items()}; swap={k:name.get(v.replace(good,bad),k) for k,v in ids.items()}; ix2=np.vectorize(lambda v,swap=swap:swap.get(int(v),int(v)))(ix[used]); w2=w[used].copy()
        if not part: ix2=np.tile([bone,-1,-1,-1],(len(used),1)); w2=np.tile([1.0,0,0,0],(len(used),1))
        ix=np.vstack([ix,ix2]); w=np.vstack([w,w2])
        if part:  # what the old cut left hanging round this arm
            q3=np.array(pr["p"]).reshape(-1,3); t3=np.array(pr["tri"]).reshape(-1,3); _,wd=np.unique(np.round(q3/H,5),axis=0,return_inverse=True); wd=wd.ravel(); pa=np.arange(wd.max()+1)
            while True:
                lo=pa[wd[t3]].min(1); nx=pa.copy(); [np.minimum.at(nx,wd[t3[:,i_]],lo) for i_ in range(3)]; nx=nx[nx]
                if (nx==pa).all(): break
                pa=nx
            g3=pa[wd[t3[:,0]]]; fresh=np.zeros(len(t3),bool); fresh[len(t_keep):]=True; num=dict(zip(*np.unique(g3,return_counts=True))); mine_=set(g3[fresh]); cen=q3[t3].mean(1); a0,a1=at(bad+"ForeArm"),at(bad+"Hand"); ax_=unit(a1-a0); l3=(cen-a0)@ax_; d3=np.linalg.norm(cen-a0-l3[:,None]*ax_,axis=1); led3=np.append(ld,np.full(len(q3)-n,-1))[t3[:,0]]
            scrap=~fresh&(l3>0.3*arm)&(l3<arm+0.13*H)&(d3<0.13*H)&np.array([num[g]<140 and g not in mine_ for g in g3])&np.isin(led3,[bn.index(bad+"Hand"),bn.index(bad+"ForeArm")]); pr["tri"]=[int(v) for v in t3[~scrap].ravel()]; print("scraps of the old cut taken away:",int(scrap.sum()),"faces")
        live=np.unique(np.array(pr["tri"])); m2=len(pr["p"])//3; rr=np.full(m2,-1); rr[live]=np.arange(len(live)); pr["tri"]=[int(v) for v in rr[np.array(pr["tri"])]]
        for key,width in (("p",3),("n",3),("ta",4),("u0",2)): pr[key]=[float(v) for v in np.array(pr[key]).reshape(-1,width)[live].ravel()]
        sk["ix"]=[int(v) for v in ix[live].ravel()]; sk["w"]=[float(v) for v in w[live].ravel()]
    told[bad]={k:(R@(np.array(v)-hg)+hb).tolist() for k,v in told[good].items()}; W.write(mp,root); m=D.load_mesh(mp); P=m.positions.copy(); T=m.triangles; lead=m.joints[np.arange(len(P)),m.weights.argmax(1)]; print(bad.lower(),"hand is now the mirror image of the",good.lower(),"hand"); (F/"hands.json").write_text(json.dumps(told),encoding="utf-8"); root=B.read(mp); meshes=[x for sh in root.child("object").children for x in sh.children if x.name=="mesh"]
def haft(f,metres,thick=1.0,left=False):
    """How thick a weapon file is where a hand holds it, in heights of the body."""
    import struct; from lib.tripo_arm_seat import get
    raw=Path(f).read_bytes(); jl=struct.unpack("<I",raw[12:16])[0]; doc=json.loads(raw[20:20+jl]); blob=bytearray(raw[28+jl:]); names={n.get("name"):n for n in doc["nodes"]}; me=names["bow"]["mesh"] if "bow" in names else 0; V=np.asarray(get(doc,blob,doc["meshes"][me]["primitives"][0]["attributes"]["POSITION"])).astype(float); L=np.ptp(V[:,1]); y0=V[:,1].min(); g=next((n.get("translation",[0,0,0])[1] for n in doc["nodes"] if n.get("name")=="grip"),y0+(0.10 if L<1.1 else 0.10*L)); g=names["fore"]["translation"][1]*0.85 if left and "fore" in names else g; z=V[np.abs(V[:,1]-g)<0.05] if (np.abs(V[:,1]-g)<0.05).sum()>8 else V[np.argsort(np.abs(V[:,1]-g))[:12]]; c=(z[:,[0,2]].max(0)+z[:,[0,2]].min(0))/2; return float(np.percentile(np.linalg.norm(z[:,[0,2]]-c,axis=1),70))*thick/metres
fingers=np.load(F/"fingers.npy") if (F/"fingers.npy").is_file() else None
if fingers is not None and len(fingers)!=len(P): fingers=None  # a mirrored hand has other points
def close(side,mid,line,r):
    """The end of a finger that runs straight past the shaft is wound round it: what lies beyond the point where the finger touches goes on along
    the circle, as far as it can before it meets palm or thumb. A finger that is modelled closed ends there already and hardly moves."""
    told_=[]; q=("Left","Right").index(side); on=lead==bn.index(side+"Hand"); W_=fingers[:,q]*on[:,None,None]; every=W_.sum(2); frame(side,mid,line); new=P.copy(); rest_=P[on&(every.sum(1)<0.4)]
    ends=[]; 
    for f,name in enumerate(("Index","Middle","Ring","Pinky")):
        j=[np.array(told[side][name+str(i)]) for i in (1,2,3,4)]; w=np.clip(every[:,f]/np.maximum(every.sum(1),1e-9),0,1)*(every[:,f]>0.35); mine=w>0
        d=j[3]-j[1]; d=unit(d-(d@line)*line); n=j[2]-mid; n-=(n@line)*line; n=unit(n-(n@d)*d); v=P-mid; t,h,l=v@d,v@n,v@line; go=mine&(t>0)&(h>0)
        if not go.any(): told_.append(0); continue
        gap_=lambda Q_:np.linalg.norm(Q_[:,None]-rest_[None],axis=2).min()/H if len(rest_) and len(Q_) else 1.0; far_=t>0.6*float(np.percentile(t[go],97)); free=min(0.0025,0.8*gap_(P[go&far_])); best=0
        for deg_ in range(0,131,5):
            top=float(np.percentile(t[go],97)); inner=float(np.percentile(h[go],8)); R_=h+(r*H-inner)*np.clip(t/(0.4*top),0,1); a_=np.where(go,t/top*np.radians(deg_),0); Q=mid+(l[:,None]*line)+(np.cos(a_)*R_)[:,None]*n+(np.sin(a_)*R_)[:,None]*d if deg_ else P; Q=np.where(go[:,None],Q,P)
            if deg_*np.pi/180*(r*H+0.006*H)>top*1.02: break  # a finger does not grow
            tip=Q[go&(t>0.6*top)]
            if deg_ and gap_(tip)<free: break
            best=deg_; keep=Q
        top_=float(np.percentile(t[go],97)); end_=mine&(h>-3*r*H)&(t>0.6*top_); ends.append(float(np.percentile(h[end_],10))/(r*H))  # where the finger ends: under 0 it has turned round the shaft already
        if best: new[go]=keep[go]*w[go][:,None]+P[go]*(1-w[go])[:,None]
        told_.append(best)
    if len(ends)<4 or min(ends)<=-0.05 or max(ends)-min(ends)>0.5: return "closed already, left as they are"
    P[:]=new; return told_
from scipy.spatial.transform import Rotation as Ro_; rot_=lambda v:Ro_.from_rotvec(v).as_matrix()
for side in ("Right","Left"):
    mid,line=start(side); knuckle=line; mid,line,room,shut,tilt=(mid,line,0.012,12,0.0) if side in solid else tunnel(side,mid,line); r=opt("--"+side.lower()); moved=0.0; on=hand_points(side,mid); s_,rho_,_=around(samples(P,T[on[T].all(1)],0.003*H),mid,line); broad=float(np.percentile(rho_[np.abs(s_)<0.025*H],14))/H  # so thick that most of the fist touches, and little has to give way
    if opt("--"+side.lower()+"-holds"): r=min(1.5*haft(opt("--"+side.lower()+"-holds"),float(opt("--body-metres") or 1.8),float(opt("--thick") or 1),side=="Left"),float(np.clip(1.10*broad,0.0118,0.0200) if "bow" not in Path(opt("--"+side.lower()+"-holds")).stem else np.clip(broad,0.0095,0.0200)))
    if r:
        if fingers is not None: print(side.lower(),"fingers wound round the shaft by degrees, index to little:",close(side,mid,line,float(r)))
        P_0=P.copy()
        for _ in range(6):
            fit(side,mid,line,float(r)); far=np.linalg.norm(P-P_0,axis=1); P[:]=P_0+(P-P_0)*np.minimum(1,0.011*H/np.maximum(far,1e-9))[:,None]  # never further than a finger is thick
        moved=float(np.linalg.norm(P-P_0,axis=1).max()/H)
    on=hand_points(side,mid); S=samples(P,T[on[T].all(1)],0.003*H); s,rho,v=around(S,mid,line); X=frame(side,mid,line); u=unit(np.cross(line,X[:,2])); w=np.cross(line,u); a=np.arctan2(v@w,v@u); near=np.abs(s)<0.028*H; touch=np.unique(np.floor((a[near&(rho<((float(r) if r else room)+0.004)*H)]+np.pi)/(np.pi/18))).size/36
    grips[side]={"middle":mid.tolist(),"line":line.tolist(),"radius":float(r) if r else float(room)}; print(f"{side.lower()} fist: room {100*room:.2f} % of the height, {shut} of 12 sides closed, line {tilt:.0f} degrees off the knuckles"+(f" | fitted to {100*float(r):.2f} %, surface moved at most {100*moved:.2f} %, touches the shaft on {100*touch:.0f} % of its round" if r else ""))
o=0
for x in meshes:
    n=len(x.properties["p"])//3; p=P[o:o+n]; o+=n; x.properties["p"]=[float(v) for v in p.ravel()]; t=np.array(x.properties["tri"]).reshape(-1,3); old=np.array(x.properties["n"]).reshape(-1,3); hand=np.isin(lead[o-n:o],[bn.index("RightHand"),bn.index("LeftHand")]); f=np.cross(p[t[:,1]]-p[t[:,0]],p[t[:,2]]-p[t[:,0]]); N=np.zeros_like(p); [np.add.at(N,t[:,i],f) for i in range(3)]; N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12); N*=np.where((N*old).sum(1,keepdims=True)<0,-1,1); old[hand]=N[hand]; x.properties["n"]=[float(v) for v in old.ravel()]
W.write(mp,root); (F/"grips.json").write_text(json.dumps(grips),encoding="utf-8")
