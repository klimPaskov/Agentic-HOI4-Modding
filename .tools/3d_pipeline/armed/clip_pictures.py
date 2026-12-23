"""clip_pictures.py <unit folder> <out.png> <roles> <size> <n> [bone=prop.mesh[=texture.dds] ...]: textured strips of game files, numpy, no Blender.
Each prop file is hung on its bone as the game's `attach` does."""
import sys; sys.dont_write_bytecode=True
from pathlib import Path; import numpy as np
sys.path[:0]=[str(Path(__file__).resolve().parents[1])]; from lib import pdx_deform as D, pdx_binary as B_; import raster as RA; from PIL import Image,ImageDraw
F=Path(sys.argv[1]); props=[a.split("=") for a in sys.argv[6:]]; names={Path(p[1]).name for p in props}
mp=min((f for f in F.glob("*.mesh") if f.name not in names),key=lambda f:len(f.name)); m=D.load_mesh(mp); roles=sys.argv[3].split(","); size,n=int(sys.argv[4]),int(sys.argv[5])
def colours(path,mesh,dds):
    uv,ok=[],[]
    for s in B_.read(path).child("object").children:
        for x in s.children:
            if x.name=="mesh": k=len(x.properties["p"])//3; u=x.properties.get("u0"); uv.append(np.array(u).reshape(-1,2) if u else np.zeros((k,2))); ok.append(np.full(k,bool(u)))
    uv,ok=np.vstack(uv),np.concatenate(ok); T=mesh.triangles; T=T[ok[T].all(1)]; V=mesh.positions*[1,1,-1]; return T,uv,RA.shrink(Image.open(dds)),RA.winding(V-V.mean(0),T)
dds=min(F.glob("*diffuse.dds"),key=lambda f:len(f.name)); body=colours(mp,m,dds); hung=[]
for p in props: q=D.load_mesh(Path(p[1])); hung.append((m.bones.index(p[0]),q.positions,colours(Path(p[1]),q,Path(p[2]) if len(p)>2 else dds)))
bind=np.linalg.inv(m.inverse_bind); H=6*1.0*m.height/6
IM=Image.new("RGB",(size*n,(size+14)*sum(3 if r in("attack","death","defend") and size>120 else 2 for r in roles))); dr=ImageDraw.Draw(IM); y=0
for r in roles:
    a=D.load_anim(next(F.glob(f"*_{r}.anim"))); M=D.skinning_matrices(m,a); fr=np.linspace(0,a.frames-1,n).round().astype(int); P=[]
    for f in fr:
        parts=[(D.skin(m,M[f])*[1,1,-1],*body)]
        for i,q,t in hung: b=M[f][i]@bind[i]; parts.append(((q@b[:3,:3].T+b[:3,3])*[1,1,-1],*t))
        P.append(parts)
    lo=P[0][0][0][:,1].min()
    views=[("front 3/4",-.6,None),("side",-1.57,None)]+([("from above, he faces down",0.0,1)] if r in("attack","death","defend") and size>120 else [])
    for nm,yw,top in views:
        dr.text((4,y+1),f"{r} | {nm} | {a.frames} frames",fill=(255,255,120))
        for i,p in enumerate(P): IM.paste(RA.raster([(((q[0]-[0,lo,0]) if top is None else np.stack([q[0][:,0],0.75*H-q[0][:,2]-0.05*H,q[0][:,1]-lo],1)),*q[1:]) for q in p],yw,size,H,1.75),(i*size,y+14)); dr.text((i*size+3,y+16),str(fr[i]),fill=(255,255,255))
        y+=size+14
IM.save(sys.argv[2]); print(sys.argv[2],IM.size)
