"""give_weapon.py <body folder> <weapon .glb> <out folder> [--metres-per-man 1.8] [--man 7.35]: put a weapon file into a body's closed fist.

The old weapon leaves the model. What its cut took along of the hand goes back to the hand's own bone. The new weapon is its own stream on bone
`Weapon`, its haft where the old one was, held near its butt (or at its `grip` point when the file has one)."""
import copy,shutil,sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K),str(K/"tripo")]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W, clip_transfer as CT; from lib.tripo_arm_seat import get
import io; from PIL import Image
shield="--shield" in sys.argv; src,wf,out=Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]); out.mkdir(parents=True,exist_ok=True); mp=next(src.glob("*.mesh")); m=D.load_mesh(mp); H=m.height; bn=[b.split(":")[-1] for b in m.bones]; bi=np.linalg.inv(m.inverse_bind)
FIST=0.040; wi=bn.index("Weapon"); hi=m.parents[wi]; side=bn[hi]; hand=bi[hi][:3,3]; lead=m.joints[np.arange(len(m.positions)),m.weights.argmax(1)]; w=m.positions[lead==wi]
empty=len(w)<20  # a body modelled with an empty closed fist
fa=hand-bi[bn.index(side.replace("Hand","ForeArm"))][:3,3]; fa/=np.linalg.norm(fa)
if empty:  # the fist is closed round a shaft that runs forward, square to the forearm
    ax=np.array([0,0,-1.0]); ax-=(ax@fa)*fa; ax/=np.linalg.norm(ax); q_=m.positions[lead==hi]; fist=np.median(q_,0); haft=0.0; c=fist; r=lambda P:np.linalg.norm((P-c)-((P-c)@ax)[:,None]*ax,axis=1)
if not empty: far=w[np.linalg.norm(w-hand,axis=1)>0.09*H]; c=far.mean(0); ax=np.linalg.svd(far-c,full_matrices=False)[2][0]; ax=ax if ax[1]>0 else -ax; s=(far-c)@ax; low=far[s<np.median(s)]; c=low.mean(0); r=lambda P:np.linalg.norm((P-c)-((P-c)@ax)[:,None]*ax,axis=1); haft=float(np.median(r(low)))*1.05; fist=c+((hand-c)@ax)*ax
root=B.read(mp); sh=root.child("object").children[0]; sk={j.name:int(j.properties["ix"][0]) for j in sh.child("skeleton").children}; wn,hn=m.bones[wi],m.bones[hi]; back=0; kept=[]
for x in [q for q in sh.children if q.name=="mesh"] if not (empty or shield) else []:
    pr=x.properties; n=len(pr["p"])//3; P=np.array(pr["p"]).reshape(-1,3); sp=x.child("skin").properties; ix=np.array(sp["ix"]).reshape(n,4); ww=np.array(sp["w"]).reshape(n,4); ld=ix[np.arange(n),np.where(ix>=0,ww,-1).argmax(1)]; on=ld==sk[wn]
    flesh=on&(np.linalg.norm(P-hand,axis=1)<0.11*H)&(r(P)>1.12*haft)&(np.abs((P-hand)@ax)<0.055*H); T=np.array(pr["tri"]).reshape(-1,3); tw=on[T].all(1); hold=tw&(flesh[T].sum(1)>=2)&(np.linalg.norm(P[T]-P[T[:,[1,2,0]]],axis=2).max(1)<0.030*H)  # skin only: a long face is a splinter of the old haft
    if hold.any():
        core=np.median(P[np.unique(T[hold])],0); hold&=(np.abs((P[T]-core)@ax).max(1)<FIST*H)  # and no further along the haft than a fist is wide
        key=D.weld(P,1e-5*H); par=list(range(int(key.max())+1))
        def top(q,par=par):
            while par[q]!=q: par[q]=par[par[q]]; q=par[q]
            return q
        for t in key[T[hold]]: par[top(t[1])]=top(t[0]); par[top(t[2])]=top(t[0])
        g_=np.array([top(int(q)) for q in key[T[:,0]]]); size={r_:int((g_[hold]==r_).sum()) for r_ in np.unique(g_[hold])}; most=max(size.values()); hold&=np.array([size.get(int(q),0)>=0.15*most for q in g_])  # loose crumbs go
        if hold.sum()<40: hold[:]=False  # the hand kept its own fist: these few are splinters
    ix[on]=[sk[hn],-1,-1,-1]; ww[on]=[1,0,0,0]; T=T[~tw|hold]; back+=int(hold.sum()); used=np.unique(T); re_=np.full(n,-1); re_[used]=np.arange(len(used))  # the old weapon's points go too, else the ground rule counts them as his body
    for k_,v_ in list(pr.items()):
        if k_=="tri": pr[k_]=[int(v) for v in re_[T].ravel()]
        elif k_!="boundingsphere": pr[k_]=[float(v) for v in np.array(v_).reshape(n,-1)[used].ravel()]
    sp["ix"]=[int(v) for v in ix[used].ravel()]; sp["w"]=[float(v) for v in ww[used].ravel()]
gf=src/"grips.json"; held=json.loads(gf.read_text(encoding="utf-8"))[side.replace("Hand","")] if (json:=__import__("json")) and gf.is_file() and not shield else None
if held: fist=c=np.array(held["middle"]); ax=np.array(held["line"])  # the tunnel of this very hand, measured
# the weapon file, read as one mesh in its own space
g=CT.Rig(wf) if False else None; import json,struct; raw=wf.read_bytes(); jl=struct.unpack("<I",raw[12:16])[0]; doc=json.loads(raw[20:20+jl]); blob=bytearray(raw[28+jl:]); prim=doc["meshes"][0]["primitives"][0]; at=prim["attributes"]
V=np.asarray(get(doc,blob,at["POSITION"])).astype(float); T=np.asarray(get(doc,blob,prim["indices"])).astype(int).reshape(-1,3); uv=np.asarray(get(doc,blob,at["TEXCOORD_0"])).astype(float); grip=next((np.array(x.get("translation",[0,0,0]),float) for x in doc["nodes"] if x.get("name")=="grip"),None)
u_=np.unique(T); r_=np.full(len(V),-1); r_[u_]=np.arange(len(u_)); V,uv,T=V[u_],uv[u_],r_[T]  # points of the weapon file that no face uses
if "--thick" in sys.argv:  # a weapon seen from a rider's distance: thicker across, as long as before
    low_=V[V[:,1]<V[:,1].min()+0.45*np.ptp(V[:,1])]; mid_=np.array([np.median(low_[:,0]),0,np.median(low_[:,2])]); V=(V-mid_)*[float(sys.argv[sys.argv.index("--thick")+1]),1,float(sys.argv[sys.argv.index("--thick")+1])]+mid_
N=np.zeros_like(V); f=np.cross(V[T[:,1]]-V[T[:,0]],V[T[:,2]]-V[T[:,0]]); [np.add.at(N,T[:,i],f) for i in range(3)]; N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12)
L=float(np.ptp(V[:,1])); unit_m=H/float(sys.argv[sys.argv.index("--body-metres")+1]) if "--body-metres" in sys.argv else 7.35/1.8; y0=V[:,1].min(); q=V[V[:,1]<y0+0.45*L]; hx,hz=np.median(q[:,0]),np.median(q[:,2])
if grip is None: grip=np.array([hx,y0+(0.10 if L<1.1 else 0.10*L),hz])
if held and not any(x.get("name")=="fore" for x in doc["nodes"]):  # the haft is as thick as this hand can close round, wherever it may be held: the head keeps its size
    r_=held["radius"]*H/unit_m; top_=y0+(0.62*L if L>1.1 else min(0.62*L,(grip[1]-y0)+0.085)); edges_=np.arange(y0,top_+0.03,0.03); fac=[]
    cx_=np.array([[np.median(z_[:,0]),np.median(z_[:,2])] if len(z_:=V[(V[:,1]>=a_-0.03)&(V[:,1]<a_+0.06)])>4 else [hx,hz] for a_ in edges_]); bend_=np.clip((top_-V[:,1])/0.10,0,1)[:,None]; V[:,[0,2]]-=np.c_[np.interp(V[:,1],edges_+0.015,cx_[:,0])-hx,np.interp(V[:,1],edges_+0.015,cx_[:,1])-hz]*bend_  # a crooked haft runs straight where a hand may hold it
    for a_ in edges_: z_=V[(V[:,1]>=a_-0.02)&(V[:,1]<a_+0.05)]; fac.append(min(1.5,r_/max(float(np.percentile(np.linalg.norm(z_[:,[0,2]]-[hx,hz],axis=1),90)),1e-6)) if len(z_)>4 else np.nan)
    fac=np.array(fac); good_=np.isfinite(fac); fac=np.interp(np.arange(len(fac)),np.where(good_)[0],fac[good_]) if good_.any() else np.ones(len(fac)); k_=np.interp(V[:,1],edges_+0.015,fac)*np.clip((top_-V[:,1])/0.06,0,1)+1.0*(1-np.clip((top_-V[:,1])/0.06,0,1)); V[:,0]=hx+(V[:,0]-hx)*k_; V[:,2]=hz+(V[:,2]-hz)*k_
e=V[V[:,1]>y0+0.65*L].mean(0)-[hx,0,hz]; edge=np.array([np.sign(e[0]) or 1,0,0]) if abs(e[0])>0.01*L else np.array([1.0,0,0]); front=fa.copy() if empty or held else np.array([0,0,-1.0]); front=front-(front@ax)*ax; front/=np.linalg.norm(front)
S=np.stack([edge,[0,1,0],np.cross(edge,[0,1,0])],1); E=np.stack([front,ax,np.cross(front,ax)],1); mirror=-1  # the game's space is mirrored against the file's
gun={x.get("name"):np.array(x.get("translation",[0,0,0]),float) for x in doc["nodes"] if x.get("name") in ("grip","fore","butt")} if any(x.get("name")=="fore" for x in doc["nodes"]) else None
if gun: S=np.eye(3)[:,[2,1,0]]; S[:,2]=np.cross(S[:,0],S[:,1])  # sights +Z, muzzle +Y
if gun and held:  # a gun is slimmer where a hand closes on it: the neck of the stock, and the wood under the barrel
    both_=json.loads(gf.read_text(encoding="utf-8")); grip_=gun["grip"]; fore_=gun["fore"]
    for s_,a_,b_ in ((side,grip_[1]-0.045,grip_[1]+0.035),(side.replace("Right","#").replace("Left","Right").replace("#","Left"),grip_[1]+0.52*(fore_[1]-grip_[1]),fore_[1]+0.05)):
        rr_=both_[s_.replace("Hand","")]["radius"]*H/unit_m; ys_=np.linspace(a_,b_,7); fc_=[]
        mid_=grip_ if s_==side else fore_; line_=lambda y_,s_=s_:grip_+(fore_-grip_)*((y_-grip_[1])/(fore_[1]-grip_[1]))[:,None] if s_!=side else np.tile(grip_,(len(y_),1))*[1,0,1]
        z_=V[(V[:,1]>a_-0.03)&(V[:,1]<b_+0.03)]; q_=z_-line_(z_[:,1]); k0_=max(0.76,rr_/max(float(np.percentile(np.linalg.norm(q_[:,[0,2]],axis=1),85)),1e-6)); k0_=min(1.0,k0_); w_=np.clip(np.minimum(V[:,1]-a_+0.05,b_+0.05-V[:,1])/0.05,0,1); w_=w_*w_*(3-2*w_); c_=line_(V[:,1]); V[:,[0,2]]=c_[:,[0,2]]+(V[:,[0,2]]-c_[:,[0,2]])*(1-w_*(1-k0_))[:,None]; print("gun at the",s_,"%.0f %% of its thickness"%(100*k0_))
E[:,2]*=mirror; R=E@S.T; P=(V-grip)@R.T*unit_m+fist; Nn=N@R.T; Tn=T[:,[0,2,1]] if np.linalg.det(R)<0 else T
gj_=json.loads(gf.read_text(encoding="utf-8")) if shield and gf.is_file() else None
if gj_:  # strapped: the back lies against forearm and fist, the fist holds a bar, a strap goes over the forearm
    o=side.replace("Right","#").replace("Left","Right").replace("#","Left"); g_=gj_[o.replace("Hand","")]; mid_=np.array(g_["middle"]); e_,w_=bi[bn.index(o.replace("Hand","ForeArm"))][:3,3],bi[bn.index(o)][:3,3]; long_=float(np.linalg.norm(w_-e_)); u=(w_-e_)/long_; l_=np.array(g_["line"]); l_=l_-(l_@u)*u; l_/=np.linalg.norm(l_); n_=np.cross(l_,u); n_*=np.sign(n_@(w_-bi[bn.index("Hips")][:3,3])) or 1.0
    A_=m.positions[np.isin(lead,[bn.index(o),bn.index(o.replace("Hand","ForeArm"))])]-mid_; Q=np.c_[A_@u,A_@l_,A_@n_]; Q=Q[Q[:,0]>-0.80*long_]; hand_=Q[Q[:,0]>-0.02*H]; slope=0.0
    best_=(np.inf,0.0)
    for a_ in np.linspace(-12,12,97):  # the plate leans until it touches the back of the hand and the sleeve together
        t_=np.tan(np.radians(a_)); d_=Q[:,2]-t_*Q[:,0]; gap_=d_.max()-(hand_[:,2]-t_*hand_[:,0]).max(); fore_=Q[Q[:,0]<-0.35*long_]; gap2_=d_.max()-(fore_[:,2]-t_*fore_[:,0]).max(); c_=max(gap_,gap2_)+1e-4*H*abs(a_)
        if c_<best_[0]: best_=(c_,a_)
    a_=np.radians(best_[1]); u2=u*np.cos(a_)+n_*np.sin(a_); n2=n_*np.cos(a_)-u*np.sin(a_); off_=float((A_[A_@u>-0.80*long_]@n2).max())+0.0015*H; centre=mid_-u2*0.42*long_; centre=centre+n2*(off_-(centre-mid_)@n2)
    E=np.stack([np.cross(l_,n2)*mirror,l_,n2],1); R=E; P=V@R.T*unit_m+centre; Nn=N@R.T; Tn=T[:,[0,2,1]] if np.linalg.det(R)<0 else T; wn=next(b for b in m.bones if b.split(":")[-1]=="Shield")
    pic=np.asarray(Image.open(io.BytesIO(bytes(blob[(o_:=doc["bufferViews"][doc["images"][0]["bufferView"]]).get("byteOffset",0):o_.get("byteOffset",0)+o_["byteLength"]]))).convert("RGB").resize((256,256),Image.BOX)).astype(float); from scipy.ndimage import uniform_filter as uf
    m1=np.stack([uf(pic[:,:,k],9) for k in range(3)],2); v1=sum(uf(pic[:,:,k]**2,9)-m1[:,:,k]**2 for k in range(3)); y1,x1=np.unravel_index((np.linalg.norm(m1-[84,56,38],axis=2)+0.05*np.sqrt(np.maximum(v1,0))).argmin(),v1.shape); leather=np.array([(x1+0.5)/256,(y1+0.5)/256])
    def tube(way,ra,rb,flat):  # a closed bent rod or band: `ra` across along `flat`, `rb` the other way
        k_=8; vs,ns,ts=[],[],[]
        for i,p in enumerate(way):
            t=way[min(i+1,len(way)-1)]-way[max(i-1,0)]; t/=np.linalg.norm(t); a=flat-(flat@t)*t; a/=np.linalg.norm(a); b_=np.cross(t,a)
            for j in range(k_): w_a=2*np.pi*(j+0.5)/k_; q_=a*np.cos(w_a)*ra+b_*np.sin(w_a)*rb; vs.append(p+q_); z_=a*np.cos(w_a)/ra+b_*np.sin(w_a)/rb; ns.append(z_/np.linalg.norm(z_))
        for i in range(len(way)-1):
            for j in range(k_): a,b_,c,d=i*k_+j,i*k_+(j+1)%k_,(i+1)*k_+j,(i+1)*k_+(j+1)%k_; ts+=[[a,b_,c],[b_,d,c]]
        vs,ns,ts=np.array(vs),np.array(ns),np.array(ts); f_=np.cross(vs[ts[:,1]]-vs[ts[:,0]],vs[ts[:,2]]-vs[ts[:,0]]); return vs,ns,(ts if (f_*ns[ts[:,0]]).sum()>0 else ts[:,[0,2,1]])
    plate=lambda q:q+n2*(off_-(q-mid_)@n2+0.002*H); rb_=max(0.0042*H,min(g_["radius"]*H,0.0105*H)); hw=float(np.percentile(np.abs(hand_[:,1]),97))+rb_*1.2; bar=[mid_+l_*s_ for s_ in np.linspace(-hw,hw,7)]; rod=[plate(bar[0]),bar[0]+n2*rb_*1.5,*bar,bar[-1]+n2*rb_*1.5,plate(bar[-1])]
    at_=-0.62*long_; T_=m.triangles; A0=np.full((len(m.positions),3),np.nan); on_=np.isin(lead,[bn.index(o),bn.index(o.replace('Hand','ForeArm')),bn.index(o.replace('Hand','Arm'))]); A0[on_]=np.c_[(m.positions[on_]-mid_)@u,(m.positions[on_]-mid_)@l_,(m.positions[on_]-mid_)@n_]; E_=np.vstack([T_[:,[0,1]],T_[:,[1,2]],T_[:,[2,0]]]); a0,a1=A0[E_[:,0]],A0[E_[:,1]]; k_=(a0[:,0]<at_)&(a1[:,0]>=at_); w_c=((at_-a0[k_,0])/(a1[k_,0]-a0[k_,0]))[:,None]; ring=a0[k_]+(a1[k_]-a0[k_])*w_c  # the sleeve cut where the strap goes
    wl=float(np.abs(ring[:,1]-np.median(ring[:,1])).max())+0.004*H; cl=float(np.median(ring[:,1])); deep=float(ring[:,2].min())-0.004*H; topn=off_; base_=mid_+u*at_+l_*cl; bow=[base_+l_*wl*np.sign(np.cos(x_))*abs(np.cos(x_))**0.7+n_*(0.35*(topn+deep)+(deep-0.35*(topn+deep))*np.sin(x_)**0.7) for x_ in np.linspace(0,np.pi,13)]; band=[plate(bow[0]),*bow,plate(bow[-1])]
    flip=np.linalg.det(np.stack([P[Tn[0,1]]-P[Tn[0,0]],P[Tn[0,2]]-P[Tn[0,0]],Nn[Tn[0]].sum(0)]))<0
    for vs,ns,ts in (tube(rod,rb_,rb_,u),tube(band,0.013*H,0.0022*H,u)): Tn=np.vstack([Tn,(ts[:,[0,2,1]] if flip else ts)+len(P)]); P=np.vstack([P,vs]); Nn=np.vstack([Nn,ns]); uv=np.vstack([uv,np.tile(leather,(len(vs),1))])
    print("strapped: leans %.1f deg, plate to hand %.2f %%, to sleeve %.2f %% of the height, bar radius %.2f %%"%(best_[1],100*(off_-(A_[A_@u>-0.02*H]@n2).max())/H,100*(off_-(A_[(A_@u<-0.35*long_)&(A_@u>-0.8*long_)]@n2).max())/H,100*rb_/H))
elif shield:  # the plate on the other forearm, its back where the arm's skin ends, its front to the side
    o=side.replace("Right","#").replace("Left","Right").replace("#","Left"); e_,w_=bi[bn.index(o.replace("Hand","ForeArm"))][:3,3],bi[bn.index(o)][:3,3]; u=(w_-e_)/np.linalg.norm(w_-e_); n_=np.array([np.sign(w_[0]-bi[bn.index("Hips")][0,3]) or 1.0,0,0]); n_-=(n_@u)*u; n_/=np.linalg.norm(n_)
    a_=m.positions[np.isin(lead,[bn.index(o),bn.index(o.replace("Hand","ForeArm"))])]; thick=float(np.percentile((a_-e_)@n_,96)); up=-u if u[1]<0 else u; E=np.stack([np.cross(up,n_)*mirror,up,n_],1); R=E; P=(V-grip*0)@R.T*unit_m+e_+0.72*(w_-e_)+n_*thick; Nn=N@R.T; Tn=T[:,[0,2,1]] if np.linalg.det(R)<0 else T; wn=next(b for b in m.bones if b.split(":")[-1]=="Shield")
tpl=[q for q in sh.children if q.name=="mesh"][0]; new=copy.deepcopy(tpl); pr=new.properties; n=len(P); pr["p"]=[float(v) for v in P.ravel()]; pr["n"]=[float(v) for v in Nn.ravel()]; pr["tri"]=[int(v) for v in Tn.ravel()]; pr["u0"]=[float(v) for v in uv.ravel()]
t=np.cross(Nn,ax); t/=np.maximum(np.linalg.norm(t,axis=1,keepdims=True),1e-9); pr["ta"]=[float(v) for v in np.c_[t,np.ones(n)].ravel()]; sp=new.child("skin").properties; sp["ix"]=[v for _ in range(n) for v in (sk[wn],-1,-1,-1)]; sp["w"]=[v for _ in range(n) for v in (1.0,0.0,0.0,0.0)]
mid=(P.min(0)+P.max(0))/2; new.child("aabb").properties.update(min=[float(v) for v in P.min(0)],max=[float(v) for v in P.max(0)]); pr["boundingsphere"]=[float(v) for v in mid]+[float(np.linalg.norm(P-mid,axis=1).max())]; sh.children=[q for q in sh.children if q.name!="mesh" or q is tpl or q.properties["tri"]]; sh.children.insert(sh.children.index(tpl)+1,new); sh.children=[q for q in sh.children if q.name!="mesh" or q.properties["tri"]]  # an old weapon that was a mesh of its own leaves nothing behind
assert any(q.name=="mesh" for q in sh.children); W.write(out/mp.name,root)
for d in [*src.glob("*.dds"),*src.glob("*.png"),*src.glob("grips.json")]:
    if src!=out: shutil.copyfile(d,out/d.name)
im=doc["images"][0]; bv=doc["bufferViews"][im["bufferView"]]; o=bv.get("byteOffset",0); Image.open(io.BytesIO(bytes(blob[o:o+bv["byteLength"]]))).convert("RGB").save(out/("shield.png" if shield else "weapon.png"))
if not shield: to=lambda q_:[float(v) for v in (np.asarray(q_)-grip)@R.T*unit_m+fist]; (out/"weapon.json").write_text(json.dumps({"edge":[float(v) for v in E[:,0]],"file":wf.name,**({"line":[float(v) for v in E[:,1]],"top":[float(v) for v in E[:,0]],"grip":to(gun["grip"]),"fore":to(gun["fore"]),"butt":to(gun["butt"])} if gun else {})}),encoding="utf-8")
if shield: (out/"shield.json").write_text(json.dumps({"up":[float(v) for v in E[:,1]],"long":float(np.ptp(V[:,1])/max(np.ptp(V[:,0]),1e-9)),"strapped":bool(gj_)}),encoding="utf-8")
q_=D.load_mesh(out/mp.name); assert len(np.unique(q_.triangles))==len(q_.positions),"points without a face"
print("empty fist" if empty else "old weapon taken out",side,"old haft radius %.4f"%(haft/H),"| triangles given back to the hand",back,"| weapon",n,"vertices, length %.2f of the body"%(L*unit_m/H),"| haft inside the fist %.4f"%(np.median(np.linalg.norm(q[:,[0,2]]-[hx,hz],axis=1))*unit_m/H))
