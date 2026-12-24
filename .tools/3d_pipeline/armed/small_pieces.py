"""small_pieces.py <mesh>: rivets, discs, buckles and other small separate pieces move as the surface they sit on. In place.

Only a piece that leaves the body in a clip is changed, and only to the ties that hold it best there.
Such a piece has no skin that joins it to the body, only its own ties. After the ties of the body were cut, softened or spread, it kept the old ones
and left the body in the first big movement. Here every small piece takes the ties of the nearest place on a larger piece: one tie for the whole
piece when it is a rivet or a disc, point for point when it is longer, such as a buckled strap. Runs last, when no other step changes ties any more."""
import sys; from pathlib import Path; import numpy as np; from scipy.spatial import cKDTree; from scipy.sparse import coo_matrix; from scipy.sparse.csgraph import connected_components
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
RIGID,LARGEST,POUCH=0.05,0.07,0.13  # of the body's height: up to here one tie, up to here a small piece at all. A patch of a sleeve is larger and has ties of its own.
# A pouch or a holster may be larger: it is a closed body, or nearly so, while a patch of cloth has a long open rim
f=Path(sys.argv[1]); m=D.load_mesh(f); bn=[b.split(":")[-1] for b in m.bones]; P=m.positions; T=m.triangles; H=m.height; n=len(P)
w=np.zeros((n,len(bn))); np.add.at(w,(np.repeat(np.arange(n),m.joints.shape[1]),m.joints.ravel()),m.weights.ravel()); w/=np.maximum(w.sum(1,keepdims=True),1e-9)
held=w[:,[i for i,b in enumerate(bn) if b in("Weapon","Shield","Arrow") or b.startswith("String")]].sum(1)>0.5; hand=w[:,[bn.index("RightHand"),bn.index("LeftHand")]].sum(1)>0.5
_,g=np.unique(np.round(P/H*2e4),axis=0,return_inverse=True); g=g.ravel(); e=g[np.vstack([T[:,:2],T[:,1:]])]; piece=connected_components(coo_matrix((np.ones(len(e)),e.T),shape=(g.max()+1,)*2),directed=False)[1][g]
ids=[i for i in np.unique(piece) if not held[piece==i].any()]; size={i:float(np.ptp(P[piece==i],axis=0).max())/H for i in ids}; order=sorted(ids,key=lambda i:-size[i]); new=w.copy(); done=0
poses=np.concatenate([D.skinning_matrices(m,D.load_anim(a))[::6] for a in sorted(f.parent.glob("*.anim"))]); V=np.c_[P,np.ones(n)]
def leaves(points,ties,ground,under):
    """How far a piece rises off the surface below it, at worst in any clip, more than it does at rest, in heights of the body. Sliding along is no fault."""
    a=np.einsum("pb,fbij,pj->fpi",ties,poses[:,:,:3,:],np.c_[points,np.ones(len(points))],optimize=True); b=np.einsum("pb,fbij,pj->fpi",under,poses[:,:,:3,:],np.c_[ground,np.ones(len(ground))],optimize=True)
    return float(max(np.median(cKDTree(y).query(x)[0]) for x,y in zip(a,b))-np.median(cKDTree(ground).query(points)[0]))/H
def pulls(points,ties,edges):
    """The greatest length an edge of the piece itself reaches, against its length at rest, tiny edges left out."""
    a=np.einsum("pb,fbij,pj->fpi",ties,poses[:,:,:3,:],np.c_[points,np.ones(len(points))],optimize=True); l=np.linalg.norm(a[:,edges[:,0]]-a[:,edges[:,1]],axis=2).max(0); r=np.linalg.norm(points[edges[:,0]]-points[edges[:,1]],axis=1); return float((l/np.maximum(r,0.01*H)).max())
corner=np.array([(i,j,4-i-j) for i in range(5) for j in range(5-i)],float)/4
def closed(i):
    t=g[T[piece[T[:,0]]==i]]; q=np.sort(np.vstack([t[:,:2],t[:,1:],t[:,::2]]),1); c=np.unique(q[q[:,0]!=q[:,1]],axis=0,return_counts=True)[1]; return (c==1).mean()<0.08
for i in order[1:]:
    own=piece==i
    if size[i]>(POUCH if size[i]<=POUCH and closed(i) else LARGEST) or hand[own].mean()>0.5: continue
    host=T[np.isin(piece[T[:,0]],[k for k in ids if size[k]>size[i]])]; c=P[own].mean(0); host=host[np.linalg.norm(P[host].mean(1)-c,axis=1)<(size[i]+0.10)*H]
    if not len(host): continue
    S=np.einsum("sc,tcd->tsd",corner,P[host]).reshape(-1,3); d,k=cKDTree(S).query(P[own]); t,s=k//len(corner),k%len(corner); tie=np.einsum("pc,pcb->pb",corner[s],new[host[t]])
    near=d<=np.percentile(d,30)+1e-9; pts,under=P[own][near],tie[near]; near_t=T[(~own[T[:,0]])&(~held[T[:,0]])]; near_t=near_t[np.linalg.norm(P[near_t].mean(1)-c,axis=1)<(size[i]+0.06)*H]; ground=np.einsum("sc,tcd->tsd",corner,P[near_t]).reshape(-1,3); gt=np.einsum("sc,tcb->tsb",corner,new[near_t]).reshape(len(ground),-1); num=np.full(n,-1); num[own]=np.arange(own.sum()); tr=num[T[own[T[:,0]]]]; ed=np.unique(np.sort(np.vstack([tr[:,:2],tr[:,1:],tr[:,::2]]),1),axis=0); old=leaves(pts,new[own][near],ground,gt)
    if old<0.0022: continue  # 0.4 cm on a man
    def four(x): x=x.copy(); np.put_along_axis(x,np.argsort(-x,1)[:,4:],0,1); return x/x.sum(1,keepdims=True)
    one=lambda v,own=own:np.repeat(v[None],own.sum(),0); tries=[one(under.mean(0)),one(tie[d.argmin()]),one(tie[np.linalg.norm(P[own]-c,axis=1).argmin()])]+([tie] if size[i]>RIGID else [])
    tries=[four(x) for x in tries]; limit=max(1.6,1.05*pulls(P[own],new[own],ed)); worst=[leaves(pts,x[near],ground,gt) if pulls(P[own],x,ed)<=limit else 9.0 for x in tries]; b=int(np.argmin(worst))
    if worst[b]<0.8*old:
        was=[bn[j] for j in np.argsort(-new[own].mean(0))[:3]]; new[own]=tries[b]; done+=1; print("  piece of",int(own.sum()),"points, size %.3f"%size[i],"at",np.round(c/H,2),"left by %.2f %% now %.2f %%"%(100*old,100*worst[b]),was,"to",[bn[j] for j in np.argsort(-tries[b].mean(0))[:3]],"choice",b)
root=B.read(f); o=0
for sh in root.child("object").children:
    sk={j.name.split(":")[-1]:int(j.properties["ix"][0]) for j in sh.child("skeleton").children}
    for x in [q for q in sh.children if q.name=="mesh"]:
        k=len(x.properties["p"])//3; mine=np.arange(o,o+k); o+=k; sp=x.child("skin").properties; ix=np.array(sp["ix"]).reshape(k,4); ww=np.array(sp["w"]).reshape(k,4); ch=np.abs(new[mine]-w[mine]).max(1)>1e-6
        top=np.argsort(-new[mine],1)[:,:4]; val=np.take_along_axis(new[mine],top,1); num=np.array([sk.get(b,-1) for b in bn])[top]; num=np.where(val>1e-6,num,-1); val=np.where(num>=0,val,0); val/=np.maximum(val.sum(1,keepdims=True),1e-9); ix[ch]=num[ch]; ww[ch]=val[ch]
        sp["ix"]=[int(v) for v in ix.ravel()]; sp["w"]=[float(v) for v in ww.ravel()]
W.write(f,root); print("small pieces tied to the surface under them:",done)
