"""soft_wrist.py <mesh>: the skin over both wrists bends softly. Behind the wrist it goes with the forearm, on the hand with the hand, and over
the short stretch between them it is shared, so a cuff never stands open. In place."""
import sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
f=Path(sys.argv[1]); m=D.load_mesh(f); bn=[b.split(":")[-1] for b in m.bones]; bi=np.linalg.inv(m.inverse_bind); H=m.height; root=B.read(f); n_=0
for ob in root.child("object").children:
    sk={j.name.split(":")[-1]:int(j.properties["ix"][0]) for j in ob.child("skeleton").children}
    for x in [q for q in ob.children if q.name=="mesh"]:
        P=np.array(x.properties["p"]).reshape(-1,3); sp=x.child("skin").properties; n=len(P); ix=np.array(sp["ix"]).reshape(n,4); w=np.array(sp["w"]).reshape(n,4)
        for s in ("Right","Left"):
            h,e=sk[s+"Hand"],sk[s+"ForeArm"]; a,b=bi[bn.index(s+"ForeArm")][:3,3],bi[bn.index(s+"Hand")][:3,3]; u=(b-a)/np.linalg.norm(b-a); t=(P-b)@u/H; r=np.linalg.norm(P-b-((P-b)@u)[:,None]*u,axis=1)/H
            own=(np.where((ix==h)|(ix==e),w,0).sum(1)>0.6)&(t>-0.05)&(t<0.022)&(r<0.07); k=np.clip((t+0.016)/0.034,0,1); k=k*k*(3-2*k)
            ix[own]=np.c_[np.full(own.sum(),h),np.full(own.sum(),e),np.full((own.sum(),2),-1)]; w[own]=np.c_[k[own],1-k[own],np.zeros((own.sum(),2))]; n_+=int(own.sum())
        z=(w[:,0]==0)&(ix[:,0]>=0)&(w[:,1]>0); ix[z,0],w[z,0]=ix[z,1],w[z,1]; ix[z,1],w[z,1]=-1,0; z=(w[:,1]==0); ix[z,1]=np.where(ix[z,1]>=0,-1,ix[z,1])
        sp["ix"]=[int(v) for v in ix.ravel()]; sp["w"]=[float(v) for v in w.ravel()]
W.write(f,root); print("wrists softened,",n_,"points")
