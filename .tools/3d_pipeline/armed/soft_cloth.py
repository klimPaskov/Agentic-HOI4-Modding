"""soft_cloth.py <folder with .mesh and .anim>: skin and cloth that a clip pulls apart share the pull with what lies around them.

A skirt over a raised thigh, or a sleeve that rests on the belt, is tied to two bones with a hard step between them. The step becomes a long smear.
Where an edge grows to three times its length in any clip, the ties of the skin around it are evened out, a little further each round, until the
stretch is spread. Hands, weapon and shield stay as they are. In place."""
import sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
F=Path(sys.argv[1]); f=next(F.glob("*.mesh")); m=D.load_mesh(f); bn=[b.split(":")[-1] for b in m.bones]; H=m.height; P=m.positions; T=m.triangles; n=len(P); nb=len(bn)
w=np.zeros((n,nb)); np.add.at(w,(np.repeat(np.arange(n),m.joints.shape[1]),m.joints.ravel()),m.weights.ravel()); w/=np.maximum(w.sum(1,keepdims=True),1e-9)
fixed=w[:,[i for i,b in enumerate(bn) if b in("Weapon","Shield","Arrow","RightHand","LeftHand") or b.startswith("String")]].sum(1)>0.15
E=np.unique(np.sort(np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]),1),axis=0); E=E[~fixed[E].any(1)]; r0=np.linalg.norm(P[E[:,0]]-P[E[:,1]],axis=1)
_,weld=np.unique(np.round(P/H,5),axis=0,return_inverse=True); weld=weld.ravel(); nw=weld.max()+1; e=np.unique(np.sort(weld[E],1),axis=0); e=e[e[:,0]!=e[:,1]]; deg=np.maximum(np.bincount(e.ravel(),minlength=nw),1.0)
poses=np.concatenate([D.skinning_matrices(m,D.load_anim(a))[::4] for a in sorted(F.glob("*.anim"))]); V=np.c_[P,np.ones(n)]
def spread(X): a=np.zeros_like(X); np.add.at(a,e[:,0],X[e[:,1]]); np.add.at(a,e[:,1],X[e[:,0]]); return a/deg.reshape(-1,*[1]*(X.ndim-1))
def torn(w):
    bad=np.zeros(len(E),bool); most=0
    for M in poses:
        q=np.einsum("vb,bij,vj->vi",w,M[:,:3,:],V,optimize=True); l=np.linalg.norm(q[E[:,0]]-q[E[:,1]],axis=1); t=(l>3*r0)&(l>0.05*H); bad|=t; most=max(most,int(t.sum()))
    return bad,most
cnt=np.bincount(weld).astype(float); wg=np.stack([np.bincount(weld,w[:,j])/cnt for j in range(nb)],1); hold=np.bincount(weld,fixed.astype(float))>0; first=None; every=np.zeros(nw,bool)
def four(g):
    v=g[weld].copy(); k=np.argsort(-v,1)[:,4:]; np.put_along_axis(v,k,0,1); return v/v.sum(1,keepdims=True)
new=w; best=(np.inf,w,0)
for turn in range(9):
    bad,most=torn(new); first=most if first is None else first
    if most<best[0]: best=(most,new,turn)  # only a round that helps counts
    if most<=3 or turn==8: break
    seed=np.zeros(nw); seed[weld[E[bad]].ravel()]=1; every|=seed>0; reach=every.astype(float)
    for _ in range(6+turn): reach=np.maximum(reach,0.88*np.where(np.maximum.reduceat(np.r_[reach[e[:,1]],reach[e[:,0]]][o_:=np.argsort(np.r_[e[:,0],e[:,1]],kind="stable")],np.r_[0,np.cumsum(np.bincount(np.r_[e[:,0],e[:,1]],minlength=nw))[:-1]].clip(max=2*len(e)-1))>0,np.maximum.reduceat(np.r_[reach[e[:,1]],reach[e[:,0]]][o_],np.r_[0,np.cumsum(np.bincount(np.r_[e[:,0],e[:,1]],minlength=nw))[:-1]].clip(max=2*len(e)-1)),0))
    reach[hold]=0
    for _ in range(8): wg+=(spread(wg)-wg)*(0.7*reach)[:,None]
    changed=(reach>0)[weld]; new=np.where(changed[:,None],four(wg),w)
most,new,turn=best
if most<first:
    root=B.read(f); o=0
    for sh in root.child("object").children:
        sk={j.name.split(":")[-1]:int(j.properties["ix"][0]) for j in sh.child("skeleton").children}
        for x in [q for q in sh.children if q.name=="mesh"]:
            k=len(x.properties["p"])//3; mine=np.arange(o,o+k); o+=k; sp=x.child("skin").properties; ix=np.array(sp["ix"]).reshape(k,4); ww=np.array(sp["w"]).reshape(k,4); ch=np.abs(new[mine]-w[mine]).max(1)>1e-6
            top=np.argsort(-new[mine],1)[:,:4]; val=np.take_along_axis(new[mine],top,1); ids=np.array([sk.get(b,-1) for b in bn])[top]; ids=np.where(val>1e-6,ids,-1); val=np.where(ids>=0,val,0); val/=np.maximum(val.sum(1,keepdims=True),1e-9); ix[ch]=ids[ch]; ww[ch]=val[ch]
            sp["ix"]=[int(v) for v in ix.ravel()]; sp["w"]=[float(v) for v in ww.ravel()]
    W.write(f,root)
print("cloth: edges pulled apart in the worst frame",first,"then",most,"after",turn,"rounds")
