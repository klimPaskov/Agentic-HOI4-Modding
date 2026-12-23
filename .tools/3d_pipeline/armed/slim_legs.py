"""slim_legs.py <mesh> [share 0.74]: a thigh that lies under a coat gets slimmer there, so it never comes through the cloth when he crouches.
Only skin that has cloth outside it is moved, towards the bone, and it fades out before the hem, so nothing changes where the leg is seen."""
import sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
f=Path(sys.argv[1]); keep=float(sys.argv[2]) if len(sys.argv)>2 else 0.72; m=D.load_mesh(f); P=m.positions.copy(); T=m.triangles; H=m.height; bn=[b.split(":")[-1] for b in m.bones]; bi=np.linalg.inv(m.inverse_bind); lead=m.joints[np.arange(len(P)),m.weights.argmax(1)]; at=lambda n:bi[bn.index(n)][:3,3]
_,g=np.unique(np.round(P/H,5),axis=0,return_inverse=True); g=g.ravel(); pa=np.arange(g.max()+1)
while True:  # the pieces of the model
    lo=pa[g[T]].min(1); nx=pa.copy(); [np.minimum.at(nx,g[T[:,i]],lo) for i in range(3)]; nx=nx[nx]
    if (nx==pa).all(): break
    pa=nx
moved=0; out=P.copy()
for s in ("Left","Right"):
    a,b=at(s+"UpLeg"),at(s+"Leg"); L=np.linalg.norm(b-a); u=(b-a)/L; t=(P-a)@u; r=P-a-t[:,None]*u; R=np.linalg.norm(r,axis=1); v=np.where((t>0.04*L)&(t<1.25*L)&(R<0.085*H)&(np.abs(P[:,1])<a[1]+0.02*H))[0]
    if not len(v): continue
    Q=P[T]; near=(Q[:,:,1].min(1)<a[1]+0.03*H)&(Q[:,:,1].max(1)>b[1]-0.35*L); Q=Q[near]; e1,e2=Q[:,1]-Q[:,0],Q[:,2]-Q[:,0]; cover=np.zeros(len(v),bool)
    for n,k in enumerate(v):
        d=r[k]/max(R[k],1e-9); o=P[k]+d*0.002*H; h=np.cross(d,e2); de=(e1*h).sum(1); ok=np.abs(de)>1e-12; w=1/np.where(ok,de,1); q=o-Q[:,0]; x=(q*h).sum(1)*w; c=np.cross(q,e1); y=(c@d)*w; z=(e2*c).sum(1)*w; cover[n]=(ok&(x>=0)&(y>=0)&(x+y<=1)&(z>0)&(z<0.09*H)).any()
    if cover.mean()<0.12: continue  # no coat
    c=v[cover]; hem=float(np.percentile(t[c],97)); k_=np.clip((hem+0.18*L-t)/(0.26*L),0,1); k_=k_*k_*(3-2*k_); top=np.clip((t-0.04*L)/(0.15*L),0,1); lo_=np.zeros(g.max()+1); lo_[g[c]]=1; on=(lo_[g]>0)|((t>hem-0.25*L)&(t<hem+0.18*L)&(R<0.085*H))
    # the cloth's own lining is no leg: a piece is a leg when it goes on well below the hem
    below=np.zeros(pa.max()+1,bool); below[np.unique(pa[g[(t>hem+0.10*L)&(R<0.085*H)]])]=True; on&=below[pa[g]]; w_=(1-keep)*k_*top; out[on]=P[on]-r[on]*w_[on][:,None]; moved+=int(on.sum())
root=B.read(f); o=0
for x in [x for ob in root.child("object").children for x in ob.children if x.name=="mesh"]: n=len(x.properties["p"])//3; x.properties["p"]=[float(v) for v in out[o:o+n].ravel()]; o+=n
W.write(f,root); print("thighs under a coat made slimmer,",moved,"points")
