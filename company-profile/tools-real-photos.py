import sys,os,numpy as np,cv2
def lowfreq(rng,h,w,scale,oct=4):
    acc=np.zeros((h,w),np.float32);amp=1;tot=0
    for o in range(oct):
        s=max(2,int(scale*(2**o)))
        n=rng.normal(0,1,(s,int(s*w/h)+1)).astype(np.float32)
        acc+=amp*cv2.resize(n,(w,h),interpolation=cv2.INTER_CUBIC);tot+=amp;amp*=0.5
    acc/=tot;return acc/ (acc.std()+1e-6)
def lum(a): return a[...,0]*0.114+a[...,1]*0.587+a[...,2]*0.299  # BGR
def vests(a,rng):
    hsv=cv2.cvtColor((a*255).astype(np.uint8),cv2.COLOR_BGR2HSV).astype(np.float32)
    H,Sx,V=hsv[...,0],hsv[...,1],hsv[...,2]
    m=((H>22)&(H<48)&(Sx>90)&(V>90)).astype(np.float32)
    m=cv2.GaussianBlur(m,(0,0),2.5)
    h,w=m.shape
    d=lowfreq(rng,h,w,6,5); g=rng.normal(0,1,(h,w)).astype(np.float32); g=cv2.GaussianBlur(g,(0,0),1.2)
    nh=H.copy(); nh=H*0.3+24*0.7                 # pull to a dusty olive-khaki
    ns=Sx*0.55*(1+0.12*d)                        # much less saturated
    nv=V*(0.68+0.06*d+0.04*g)                    # darker, mottled
    nv-= 18*np.clip(d-0.6,0,None)                # dirt patches
    out=np.stack([nh,np.clip(ns,0,255),np.clip(nv,0,255)],-1)
    o=cv2.cvtColor(out.astype(np.uint8),cv2.COLOR_HSV2BGR).astype(np.float32)/255
    a=a*(1-m[...,None])+o*m[...,None]
    # reflective tape and white helmets: scuffed, off-white
    l=lum(a); s=hsv[...,1]
    wm=((l>0.72)&(s<45)).astype(np.float32); wm=cv2.GaussianBlur(wm,(0,0),2)
    off=a*np.array([0.86,0.92,0.95])*(0.97+0.03*d[...,None])
    a=a*(1-wm[...,None])+off*wm[...,None]
    return a
def real(src,dst,seed,kind,b=''):
    straight=b=='hospitality-1-coliving-facade'
    soft=kind=='ext'
    lowhi=b=='retail-hartadinata-abadi-boutique'
    rng=np.random.default_rng(seed)
    a=cv2.imread(src).astype(np.float32)/255
    h,w=a.shape[:2]
    if kind=='team': a=vests(a,rng)
    # --- tame AI colour: compress over-saturated colours (yellow pipes, orange, sky)
    hsv=cv2.cvtColor((a*255).astype(np.uint8),cv2.COLOR_BGR2HSV).astype(np.float32)
    s=hsv[...,1]/255; hsv[...,1]=255*np.where(s>0.45,0.45+(s-0.45)*0.45,s)*0.9
    a=cv2.cvtColor(hsv.astype(np.uint8),cv2.COLOR_HSV2BGR).astype(np.float32)/255
    # --- sky: phone sensors blow out a bright sky to pale hazy blue/white
    if kind=='ext':
        hsv=cv2.cvtColor((a*255).astype(np.uint8),cv2.COLOR_BGR2HSV).astype(np.float32)
        sky=((hsv[...,0]>90)&(hsv[...,0]<130)&(hsv[...,2]>120)).astype(np.float32)
        yy=np.linspace(1,0,h)[:,None]; sky*=np.clip(yy*2.5,0,1)
        sky=cv2.GaussianBlur(sky,(0,0),4)[...,None]
        g=lum(a)[...,None]; pale=g*0.55+a*0.45; pale=pale*0.97+0.03
        a=a*(1-sky)+pale*sky
    # --- uneven light: directional falloff + soft blotches (exposure varies across frame)
    ang=rng.uniform(0,2*np.pi); yy,xx=np.mgrid[0:h,0:w].astype(np.float32)
    grad=((xx/w-0.5)*np.cos(ang)+(yy/h-0.5)*np.sin(ang))
    bl=lowfreq(rng,h,w,2.5,3)
    gain=np.exp((0.07 if soft else 0.22)*grad+(0.025 if soft else 0.07)*bl)[...,None]
    a=a*gain
    # mixed white balance: warm pools in one area, cooler elsewhere
    wb=lowfreq(rng,h,w,1.5,2)[...,None]
    a=a*(1+(0.012 if soft else 0.035)*wb*np.array([-1,0,1]))
    # --- grime / wear on light, flat surfaces (walls, facade, floor) – AI surfaces are spotless
    l=lum(a); flat=cv2.GaussianBlur((l>0.45).astype(np.float32),(0,0),3)
    dirt=lowfreq(rng,h,w,9,5); spec=cv2.GaussianBlur(rng.normal(0,1,(h,w)).astype(np.float32),(0,0),0.8)
    lower=np.clip(yy/h*1.3,0.3,1)
    a=a*(1-(0.045*np.clip(dirt,0,None)+0.012*spec)*flat*lower)[...,None]
    # --- lens: slight keystone (phone tilted up), barrel distortion, chromatic aberration
    k=rng.uniform(0.012,0.025)*(1 if kind!='team' else 0.4)*(0 if straight else (0.5 if soft else 1))
    src4=np.float32([[0,0],[w,0],[w,h],[0,h]])
    dst4=np.float32([[w*k,0],[w*(1-k),0],[w,h],[0,h]]) if rng.random()<0.7 else np.float32([[0,0],[w,0],[w*(1-k),h],[w*k,h]])
    rot=cv2.getRotationMatrix2D((w/2,h/2),rng.uniform(-1.2,1.2)*(1 if kind!='team' else 0.3)*(0 if straight else 1),1)
    P=cv2.getPerspectiveTransform(src4,dst4)
    nx=(xx-w/2)/(w/2); ny=(yy-h/2)/(h/2); r2=nx*nx+ny*ny
    def remap(ch,kk):
        f=1+kk*r2; mx=(nx*f)*w/2+w/2; my=(ny*f)*h/2+h/2
        return cv2.remap(ch,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT)
    B,G,R=cv2.split(a)
    base=-0.035 if kind!='team' else -0.01
    if soft: base=-0.012
    if straight: base=0.0
    a=cv2.merge([remap(B,base-0.0025),remap(G,base),remap(R,base+0.0025)])
    a=cv2.warpPerspective(a,P,(w,h),borderMode=cv2.BORDER_REFLECT)
    a=cv2.warpAffine(a,rot,(w,h),borderMode=cv2.BORDER_REFLECT)
    c=0.045 if kind!='team' else 0.012
    if kind=='team': base=-0.012
    a2=None
    c=c; a=cv2.resize(a[int(h*c):int(h*(1-c)),int(w*c):int(w*(1-c))],(w,h),interpolation=cv2.INTER_CUBIC)
    # --- sensor softness: phone noise-reduction smear, then over-sharpen
    sm=cv2.resize(a,(int(w*0.55),int(h*0.55)),interpolation=cv2.INTER_AREA)
    a=cv2.resize(sm,(w,h),interpolation=cv2.INTER_LINEAR)
    # --- phone tone curve: lifted blacks, clipped highlights, slight haze/flare
    a=0.04+a*0.94
    if lowhi: a=np.where(a>0.55,0.55+(a-0.55)*0.5,a); a=a+0.04*(1-a)**2
    elif soft: a=np.where(a>0.85,0.85+(a-0.85)*1.15,a)
    else: a=np.where(a>0.78,0.78+(a-0.78)*1.5,a)
    fl=np.exp(-(((xx/w-rng.uniform(.2,.8))**2+(yy/h-0.1)**2)/0.12))[...,None]
    a=a+(0 if (soft or lowhi) else 0.05)*fl*(1-a)
    a=np.clip(a,0,1)
    r=np.sqrt(nx*nx+ny*ny); a=a*(1-0.22*np.clip(r-0.35,0,1)**1.4)[...,None]
    L=lum(a)[...,None]
    n=rng.normal(0,1,(h,w,1)).astype(np.float32)*(0.016+0.035*(1-L))
    n=cv2.GaussianBlur(n,(0,0),0.6)[...,None] if n.ndim==2 else cv2.GaussianBlur(n[...,0],(0,0),0.6)[...,None]
    cn=cv2.GaussianBlur(rng.normal(0,1,(h,w,3)).astype(np.float32),(0,0),1.5)*0.012
    a=np.clip(a+n+cn,0,1)
    u=(a*255).astype(np.uint8); bl=cv2.GaussianBlur(u,(0,0),2)
    u=cv2.addWeighted(u,1.6,bl,-0.6,0)
    cv2.imwrite(dst,u,[cv2.IMWRITE_JPEG_QUALITY,72])
EXT={'retail-xiaomi-storefront','cover-xiaomi-store','fnb-tomoro-corner-facade','fnb-3-pylon-sign','hospitality-1-coliving-facade','signage-pylon-night','signage-sharp-storefront'}
for i,s in enumerate(sys.argv[1:]):
    b=os.path.splitext(os.path.basename(s))[0]
    kind='team' if b=='team-photo' else ('ext' if b in EXT else 'int')
    real(s,'photos-real/'+os.path.basename(s),i+31,kind,b)
