"""add_bones.py <body .mesh> <out .mesh> [right|left]: give an exported body with empty closed hands the bones `Weapon` and `Shield`.

`Weapon` is a child of the weapon hand, `Shield` of the other. Both lie at the middle of the fist and move with it until a clip moves them."""
import copy,sys; from pathlib import Path; import numpy as np
K=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(K)]
from lib import pdx_deform as D, pdx_binary as B, pdx_write as W
src,out=Path(sys.argv[1]),Path(sys.argv[2]); right=(sys.argv[3] if len(sys.argv)>3 else "right")=="right"; m=D.load_mesh(src); names=[b.split(":")[-1] for b in m.bones]; bind=np.linalg.inv(m.inverse_bind); lead=m.joints[np.arange(len(m.positions)),m.weights.argmax(1)]
root=B.read(src); done=[]
for sh in root.child("object").children:
    sk=sh.child("skeleton")
    if sk is None: continue
    have={j.name.split(":")[-1]:j for j in sk.children}
    for name,hand in (("Weapon","RightHand" if right else "LeftHand"),("Shield","LeftHand" if right else "RightHand")):
        if name in have: continue
        h=have[hand]; i=names.index(hand); fist=m.positions[lead==i]; b=bind[i].copy(); b[:3,3]=np.median(fist,0) if len(fist) else b[:3,3]; inv=np.linalg.inv(b)
        j=copy.deepcopy(h); j.name=name; j.children=[]; j.properties["ix"]=[max(int(x.properties["ix"][0]) for x in sk.children)+1]; j.properties["pa"]=[int(h.properties["ix"][0])]; j.properties["tx"]=[float(v) for v in inv[:3,:4].T.ravel()]; sk.children.append(j); done.append(name)
W.write(out,root); q=D.load_mesh(out); n=[b.split(":")[-1] for b in q.bones]; assert np.array_equal(q.positions,m.positions) and np.allclose(q.weights,m.weights)
print("added",done,"| parents",{x:n[q.parents[n.index(x)]] for x in ("Weapon","Shield")},"| body unchanged, bones",len(m.bones),"to",len(q.bones))
