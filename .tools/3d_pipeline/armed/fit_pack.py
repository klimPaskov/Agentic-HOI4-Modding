"""fit_pack.py <folder with .mesh, all clips and pack.json>: what he carries on his back stays on his back.

A quiver is one stiff piece on a back that bends. This looks through all finished clips for the share of chest, spine and shoulder, and the
small shift towards the back, with which it neither stands off nor sinks in, and writes them into the model."""
import itertools,json,sys; from pathlib import Path; import numpy as np; from scipy.spatial import cKDTree
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
F=Path(sys.argv[1])
if not (F/"pack.json").is_file(): print("nothing on his back"); sys.exit()
told=json.loads((F/"pack.json").read_text()); mp=next(F.glob("*.mesh")); m=D.load_mesh(mp); P,H=m.positions,m.height; bn=[b.split(":")[-1] for b in m.bones]; full=np.zeros((len(P),len(bn))); [np.add.at(full,(np.arange(len(P)),np.clip(m.joints[:,k],0,None)),m.weights[:,k]*(m.joints[:,k]>=0)) for k in range(m.joints.shape[1])]
plain=lambda b:b.replace("Spine0","Spine").lower(); have={plain(k):v for k,v in told["weights"].items()}; want=np.array([have.get(plain(b),0.0) for b in bn]); pack=np.abs(full-want).max(1)<2e-3; 
if pack.sum()<=100: print("nothing large enough on his back"); sys.exit()
props=[bn.index(x) for x in ("Weapon","Shield","String","StringTop","StringEnd","Arrow") if x in bn]; body=~pack&~np.isin(full.argmax(1),props+[bn.index(x) for x in ("LeftHand","RightHand","LeftForeArm","RightForeArm")]); o=np.where(body)[0]; T=m.triangles; tb=T[body[T].all(1)]
q=np.where(pack)[0]; q=q[cKDTree(P[o]).query(P[q])[0]<0.035*H]; q=q[::max(1,len(q)//120)]; names=["Spine","Spine01" if "Spine01" in bn else "Spine1","Spine02" if "Spine02" in bn else "Spine2",told["side"]+"Shoulder"]; ix=[bn.index(x) for x in names]; frames=[]
for a in sorted(F.glob("*.anim")):
    M=D.skinning_matrices(m,D.load_anim(a))
    for f in np.unique(np.linspace(0,len(M)-1,9).round().astype(int)):
        X=D.skin(m,M[f]); N=np.zeros_like(X); f_=np.cross(X[tb[:,1]]-X[tb[:,0]],X[tb[:,2]]-X[tb[:,0]]); [np.add.at(N,tb[:,i],f_) for i in range(3)]; N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12); frames.append((M[f],X[o],N[o],cKDTree(X[o])))
c=P[body]-P[body].mean(0); t=P[tb]-P[body].mean(0); way=1 if np.einsum("ij,ij->i",t[:,0],np.cross(t[:,1],t[:,2])).sum()>0 else -1
def cost(w,s):
    R=P[q]+[0,0,-s*H]; hi=[]; lo=[]
    for Mf,X,N,tr in frames:
        A=np.einsum("i,ijk->jk",w,Mf[ix]); Y=R@A[:3,:3].T+A[:3,3]; d,k=tr.query(Y); g=((Y-X[k])*N[k]).sum(1)*way/H; hi.append(np.median(np.where(g>0,d/H,g))); lo.append(np.percentile(g,10))
    hi,lo=np.array(hi),np.array(lo); return float(hi.max()+0.5*hi.mean()+2.0*max(0,-lo.min()-0.02)),float(hi.max()),float(lo.min())
grid=[np.array(x)/4 for x in itertools.product(range(5),repeat=4) if sum(x)==4]; old=want[ix]/max(want[ix].sum(),1e-9); before=cost(old,0.0); best=min(((*cost(w,s),tuple(w),s) for w in grid for s in (0.0,0.012,0.024)),key=lambda r:r[0]); w,s=np.array(best[3]),best[4]
root=B.read(mp); n=0; at=0
for sh in root.child("object").children:
    sk=sh.child("skeleton"); idx={j.name.split(":")[-1]:int(j.properties["ix"][0]) for j in sk.children} if sk else {}
    for x in [y for y in sh.children if y.name=="mesh"]:
        k=len(x.properties["p"])//3; on=np.where(pack[at:at+k])[0]; at+=k
        if not len(on): continue
        p=np.array(x.properties["p"]).reshape(-1,3); p[on,2]-=s*H; x.properties["p"]=[float(v) for v in p.ravel()]; sp=x.child("skin").properties; I=np.array(sp["ix"]).reshape(k,4); V=np.array(sp["w"]).reshape(k,4); use=[(idx[names[i]],w[i]) for i in range(4) if w[i]>0]; use+=[(-1,0.0)]*(4-len(use)); I[on]=[u[0] for u in use]; V[on]=[u[1] for u in use]; sp["ix"]=[int(v) for v in I.ravel()]; sp["w"]=[float(v) for v in V.ravel()]; n+=len(on)
W.write(mp,root); print("the pack on his back, %d points: stands off at most %.1f %% of his height, was %.1f | sinks in %.1f %% | %s, moved in %.1f %%"%(n,100*best[1],100*before[1],-100*best[2],", ".join(f"{a} {b:.2f}" for a,b in zip(names,w) if b),100*s))
