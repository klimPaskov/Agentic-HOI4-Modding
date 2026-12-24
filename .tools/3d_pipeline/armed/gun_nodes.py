"""gun_nodes.py <gun.glb> <out.glb>: the same gun with the three points the rifle class needs: grip, fore (or grip_2) and butt. The butt's
middle is measured when the file does not name it."""
import json,struct,sys; from pathlib import Path; import numpy as np
sys.path[:0]=[str(Path(__file__).resolve().parents[1])]; from lib.tripo_arm_seat import get
r=Path(sys.argv[1]).read_bytes(); n=struct.unpack("<I",r[12:16])[0]; d=json.loads(r[20:20+n]); rest=r[20+n:]; N={x.get("name"):x for x in d["nodes"]}; add=[]
if "fore" not in N: add.append({"name":"fore","translation":N["grip_2"]["translation"]})
if "butt" not in N: V=np.asarray(get(d,bytearray(r[28+n:]),d["meshes"][0]["primitives"][0]["attributes"]["POSITION"])).astype(float); q=V[V[:,1]<V[:,1].min()+0.03]; add.append({"name":"butt","translation":[float(v) for v in (q.max(0)+q.min(0))/2]})
for x in add: d["scenes"][d.get("scene",0)]["nodes"].append(len(d["nodes"])); d["nodes"].append(x)
if "grip" in N and "translation" not in N["grip"]: N["grip"]["translation"]=[0.0,0.0,0.0]
j=json.dumps(d).encode(); j+=b" "*(-len(j)%4); Path(sys.argv[2]).write_bytes(struct.pack("<III",0x46546C67,2,20+len(j)+len(rest))+struct.pack("<II",len(j),0x4E4F534A)+j+rest); print("gun points:",{x["name"]:[round(float(v),3) for v in x.get("translation",[0,0,0])] for x in d["nodes"] if x.get("name") in ("grip","fore","butt","muzzle")})
