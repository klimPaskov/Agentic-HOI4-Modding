"""hand_pictures.py <separated unit folder> <out.png> <clip:frame,clip:frame,..> [size 420] [--bare]: both hands large, from the back of the hand and from the palm side.

Every picture shows one hand of the game files with what is hung on it. Columns: right hand from outside and from the palm side, left hand the same."""
import sys; sys.dont_write_bytecode=True; from pathlib import Path; import numpy as np
sys.path[:0]=[str(Path(__file__).resolve().parents[1])]; from lib import pdx_deform as D, pdx_binary as B_; import raster as RA; from PIL import Image,ImageDraw
A=Path(sys.argv[1]); want=[w.split(":") for w in sys.argv[3].split(",")]; size=int(sys.argv[4]) if len(sys.argv)>4 and sys.argv[4].isdigit() else 420; bare="--bare" in sys.argv
def load(mp,pic):
    m=D.load_mesh(mp); uv=np.vstack([np.array(x.properties["u0"]).reshape(-1,2) for s in B_.read(mp).child("object").children for x in s.children if x.name=="mesh"]); V=m.positions*[1,1,-1]; return m,(m.triangles,uv,RA.shrink(Image.open(pic),2048),RA.winding(V-V.mean(0),m.triangles))
mp=min(A.glob("*.mesh"),key=lambda f:len(f.name)); dds=min(A.glob("*diffuse.dds"),key=lambda f:len(f.name)); m,skin=load(mp,dds); B=[b.split(":")[-1] for b in m.bones]; bind=np.linalg.inv(m.inverse_bind); H=m.height; lead=m.joints[np.arange(len(m.positions)),m.weights.argmax(1)]; held=[]
for b in ("Weapon","Shield"):
    f=A/f"{mp.stem}_{b.lower()}.mesh"
    if f.is_file() and not bare: held.append((m.bones.index(b),*load(f,A/f"{b.lower()}.png" if (A/f"{b.lower()}.png").is_file() else dds)))
def view(V,c,look,up,parts):
    z=look/np.linalg.norm(look); y=up-(up@z)*z; y/=np.linalg.norm(y); R=np.stack([np.cross(y,z),y,z]); s=0.17*H
    return RA.raster([((p[0]-c)@R.T+[0,s*0.5,0],*p[1:]) for p in parts],0.0,size,s,1.0)
plated=any(m.bones[j].split(":")[-1]=="Shield" for j,*_ in held) and not (A/"for_bow").is_file() and "String" not in B; cols=6 if plated else 4; IM=Image.new("RGB",(size*cols,(size+16)*len(want))); d=ImageDraw.Draw(IM)
for r,(role,fr) in enumerate(want):
    an=D.load_anim(next(A.glob(f"*_{role}.anim"))); M=D.skinning_matrices(m,an); k={"first":0,"middle":an.frames//2,"last":an.frames-1}.get(fr); k=int(fr) if k is None else k; F=np.array([1,1,-1]); X=D.skin(m,M[k])*F; parts=[(X,*skin)]
    for j,q,c in held: b=M[k][j]@bind[j]; parts.append(((q.positions@b[:3,:3].T+b[:3,3])*F,*c))
    for h,s in enumerate(("Right","Left")):
        i=B.index(s+"Hand"); hand=(M[k][i]@bind[i])[:3,3]*F; e=B.index(s+"ForeArm"); el=(M[k][e]@bind[e])[:3,3]*F; own=X[lead==i]; c=np.median(own,0); fore=(hand-el)/np.linalg.norm(hand-el)
        rot=(M[k][i][:3,:3]@np.array([0,0,-1.0]))*F; bar=rot-(rot@fore)*fore; bar/=np.linalg.norm(bar); out=np.cross(bar,fore)*(1 if s=="Right" else -1)
        for v,sg in enumerate((1,-1)): im=view(X,c,sg*out,bar if abs(bar[1])>0.35 else np.array([0,1.0,0]),parts); IM.paste(im,((h*2+v)*size,r*(size+16)+16)); d.text(((h*2+v)*size+4,r*(size+16)+2),f"{role} {k} | {s.lower()} hand, side {'A' if v==0 else 'B'}",fill=(255,255,120))
    if plated:
        i,e=B.index("LeftHand"),B.index("LeftForeArm"); own=np.isin(lead,[i,e]); T=skin[0][own[skin[0]].all(1)]; sh_=next(p for p,(j,*_) in zip(parts[1:],held) if m.bones[j].split(":")[-1]=="Shield"); hand,el=[(M[k][q]@bind[q])[:3,3]*F for q in (i,e)]; c=(hand+el)/2*0.7+hand*0.3; mid=sh_[0].mean(0); V_=sh_[0]-mid; n=np.linalg.svd(V_[::3],full_matrices=False)[2][2]; n=n*np.sign((mid-hand)@n or 1); fore=(hand-el)/np.linalg.norm(hand-el); up=np.cross(n,fore)
        two=[(X,T,*skin[1:]),sh_]
        for v,(look,u,t) in enumerate(((-n,up if up[1]>0 else -up,"arm behind the shield"),(up if up[1]>0 else -up,n,"the same from above"))): im=view(X,c-look*0,look,u,two); IM.paste(im,((4+v)*size,r*(size+16)+16)); d.text(((4+v)*size+4,r*(size+16)+2),f"{role} {k} | {t}",fill=(255,255,120))
IM.save(sys.argv[2]); print(sys.argv[2],IM.size)
