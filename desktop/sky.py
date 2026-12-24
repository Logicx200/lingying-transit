"""Apparent geocentric ephemerides, terrestrial transformations and transit geometry.
Internal units: km, radian, UTC Unix second; longitude east; azimuth clockwise from north.
"""
from orbits import *
from scipy.interpolate import CubicSpline
from scipy.optimize import minimize_scalar,brentq
from astropy.utils import iers
from astropy.time import Time
from astropy.coordinates import get_body
from astropy import units as u
import erfa, functools
C=299792.458; A=6378.137; B=6356.752314245; RAD={'sun':695700.,'moon':1737.4}; DEG=np.pi/180
E2=1-(B/A)**2
KERNEL=str(D/'de421.bsp') if (D/'de421.bsp').exists() else 'builtin'
iers.conf.auto_download=False; iers.conf.auto_max_age=None
EOP=iers.IERS_A.open(str(D/'finals2000A.all'));iers.earth_orientation_table.set(EOP)
EOP_END=float((EOP['MJD'][-1].value-40587)*86400)

def rotate(rot,v):return (rot@v[...,None])[...,0]
class Sky:
    def __init__(self,a,b):
        dates=np.arange(a-360,b+541,180.);t=Time(dates,format='unix',scale='utc');tt=t.tt;ut=t.ut1;xp,yp=EOP.pm_xy(t)
        rot=erfa.c2t06a(tt.jd1,tt.jd2,ut.jd1,ut.jd2,xp.to_value(u.rad),yp.to_value(u.rad))
        self.rotation=CubicSpline(dates,rot)
        self.eph={k:CubicSpline(dates,rotate(rot,get_body(k,t,ephemeris=KERNEL).cartesian.xyz.to_value(u.km).T)) for k in RAD}
    def itrs(self,t):return self.rotation(t)
    def body(self,k,t):return self.eph[k](t)
@functools.lru_cache(maxsize=8)
def sky(a,b):return Sky(a*86400,b*86400)
def region_sky(a,b):return sky(int(a//86400),int(b//86400)+1)

def ecef(lat,lon,h):
    lat,lon,h=np.broadcast_arrays(np.asarray(lat)*DEG,np.asarray(lon)*DEG,np.asarray(h)*.001)
    n=A/np.sqrt(1-E2*np.sin(lat)**2);s=(n+h)*np.cos(lat)
    return np.stack([s*np.cos(lon),s*np.sin(lon),(n*(1-E2)+h)*np.sin(lat)],axis=-1)
def ll(pos):
    x,y,z=np.moveaxis(pos,-1,0);p=np.hypot(x,y);q=np.arctan2(A*z,B*p)
    return np.arctan2(z+E2*A*A/B*np.sin(q)**3,p-E2*A*np.cos(q)**3)/DEG,np.arctan2(y,x)/DEG

def vertical(lat,lon):
    a=lat*DEG;b=lon*DEG
    return np.stack([np.cos(a)*np.cos(b),np.cos(a)*np.sin(b),np.sin(a)],axis=-1)
def intersect(s,d,h):
    # ray through station, directed away from the source, towards the near ellipsoid
    a=A+h*.001;b=B+h*.001;w=np.stack([1/a,1/a,1/b],axis=-1);st=s*w;v=d*w
    vv=dot(v,v);sv=dot(st,v);disc=sv*sv-vv*(dot(st,st)-1)
    l=(-sv-np.sqrt(np.maximum(0.,disc)))/vv
    return s+l[...,None]*d,(disc>0)&(l>0),l

def shade(s,sun):
    # Angular occultation of the Sun by Earth's limb, oblate radius in the limb direction.
    w=unit(sun-s);e=-unit(s);sep=np.arctan2(norm(np.cross(e,w)),dot(e,w));rs=np.arcsin(RAD['sun']/norm(sun-s))
    b=unit(w-dot(w,e)[...,None]*e);q=np.clip(6371/norm(s),0,1);limb=unit(-q[...,None]*e+np.sqrt(1-q*q)[...,None]*b)
    re=1/np.sqrt((1-limb[...,2]**2)/A**2+limb[...,2]**2/B**2);ra=np.arcsin(re/norm(s))
    return np.where(sep<ra-rs,0,np.where(sep<ra+rs,1,2))

def core(orb,ep,k,t,burn=None,heights=None):
    src=ep.body(k,t);rot=ep.itrs(t);s=rotate(rot,orb.eval(t,burn));h=np.zeros_like(t)
    g,ok,r=intersect(s,unit(s-src),h)
    if heights is not None:
        for _ in range(3):
            la,lo=ll(g);h=heights(la,lo);s=rotate(rot,orb.eval(t-r/C,burn));g,ok,r=intersect(s,unit(s-src),h)
    la,lo=ll(g);return la,lo,ok&orb.valid(t-r/C),s,g,src,h

def outline(orb,ep,k,t,burn,terrain,min_alt):
    la,lo,ok,s,g,src,h=core(orb,ep,k,t,burn,terrain.ellipsoid)
    q=unit(src-g);z=vertical(la,lo);alt=np.arcsin(dot(q,z).clip(-1,1))/DEG
    r=norm(s-g);rad=np.arcsin(RAD[k]/norm(src-g));step=.04
    f=rotate(ep.itrs(t+step),orb.eval(t+step-r/C,burn));dq=(unit(f-g)-unit(ep.body(k,t+step)-g))/step
    side=unit(np.cross(q,dq));w=side*np.sin(rad)[...,None];center=q*np.cos(rad)[...,None];lr=[]
    for direction in (center+w,center-w):
        p,gok,_=intersect(s,-direction,h)
        for _ in range(2):
            y,x=ll(p);p,gok,_=intersect(s,-direction,terrain.ellipsoid(y,x))
        # Near the horizon the outer limb can miss Earth. Keep the centerline and
        # stop the footprint at the last visible ray rather than dropping that pass.
        edge=ok&~gok
        if edge.any():
            d0=q[edge];d1=direction[edge];lo_f=np.zeros(len(d0));hi_f=np.ones(len(d0));st=s[edge];he=h[edge]
            for _ in range(20):
                mid=(lo_f+hi_f)*.5;ray=unit(d0+(d1-d0)*mid[:,None]);_,hits,_=intersect(st,-ray,he)
                lo_f=np.where(hits,mid,lo_f);hi_f=np.where(hits,hi_f,mid)
            p[edge]=intersect(st,-unit(d0+(d1-d0)*lo_f[:,None]),he)[0]
        y,x=ll(p);lr.append((y,x,p))
    light=shade(s,ep.body('sun',t));width=norm(lr[0][2]-lr[1][2]);dur=2*rad/np.maximum(1e-10,norm(dq));ok&=(alt>=min_alt)
    rows=np.column_stack((la,lo,t,lr[0][0],lr[0][1],lr[1][0],lr[1][1],alt,width,dur,light,h-terrain.undulation(la,lo)))
    return rows,ok

def groups(idx,n=1):
    if len(idx):yield from np.split(idx,np.where(np.diff(idx)>n)[0]+1)

def search(orb,ep,k,a,b,burn,terrain,border,min_alt):
    # Rapid survey first, then 0.75 s outlines only for plausible nearby passages.
    found=[];seq=np.arange(a+.02,b-.01,4.);ts=[]
    for t in np.array_split(seq,1+len(seq)//32000):
        if not len(t):continue
        y,x,ok,*_=core(orb,ep,k,t,burn);ts.extend(t[(y>=.1)&(y<58)&(x>=68)&(x<141)&ok])
    ts=np.array(ts)
    for partial in np.split(ts,np.where(np.diff(ts)>25)[0]+1):
        if len(partial)==0:continue
        t=np.arange(max(a+.02,partial[0]-10),min(b,partial[-1]+11),.75)
        rows,ok=outline(orb,ep,k,t,burn,terrain,min_alt)
        inside,regions=border.match(rows,ok)
        # One result per contiguous visible sweep; keep a margin for coastal passes.
        for group in groups(np.flatnonzero(inside),n=4):
            if not len(group):continue
            st=max(0,group[0]-1);en=min(len(rows),group[-1]+2);pick=np.arange(st,en)[ok[st:en]]
            for sub in groups(pick):
                if len(sub)<2:continue
                lines=rows[sub];locs=list(dict.fromkeys(regions[i] for i in sub if regions[i]))
                if not locs:continue
                sample=lines[len(lines)//2];event=dict(station=orb.key,version=orb.id,body=k,regions=locs,start=float(lines[0,2]),end=float(lines[-1,2]),lights=np.unique(lines[:,10].astype(int)).tolist(),maxAlt=round(float(lines[:,7].max()),1),maxDuration=round(float(lines[:,9].max()),2),minWidth=round(float(lines[:,8].min()),2),maxWidth=round(float(lines[:,8].max()),2))
                event['id']=f'{orb.key}-{k}-{int(sample[2])}';event['sim']=bool(burn and burn[0]<event['end']);event['burn']=burn
                if event['sim']:
                    y,x,good,*_=core(orb,ep,k,lines[:,2],None,terrain.ellipsoid)
                    event['baseline']=np.column_stack([y[good],x[good]]).round(6).tolist()
                lines[:,:7]=lines[:,:7].round(7);lines[:,7:10]=lines[:,7:10].round(3);lines[:,11]=lines[:,11].round(1);event['path']=lines.tolist();found.append(event)
    return found

def moon_axes(t):
    # IAU lunar pole and prime meridian; rows are the lunar body axes in ICRS.
    d=(t+69.184)/86400+2440587.5-2451545;T=d/36525
    ang=DEG*(np.array([125.045,250.089,260.008,176.625,357.529,311.589,134.963,276.617,34.226,15.134,119.743,239.961,25.053])+d*np.array([-.0529921,-.1059842,13.0120009,13.3407154,.9856003,26.4057084,13.064993,-.3287146,1.7484877,-.1589763,.0036096,.1643573,12.9590088]))
    ra=DEG*(269.9949+.0031*T+np.sin(ang)@[-3.8787,-.1204,.0700,-.0172,0,.0072,0,0,0,-.0052,0,0,.0043]);dec=DEG*(66.5392+.013*T+np.cos(ang)@[1.5419,.0239,-.0278,.0068,0,-.0029,.0009,0,0,.0008,0,0,-.0009])
    w=DEG*((38.3213+13.17635815*d-1.4e-12*d*d+np.sin(ang)@[3.561,.1208,-.0642,.0158,.0252,-.0066,-.0047,-.0046,.0028,.0052,.004,.0019,-.0044])%360)
    pole=np.array([np.cos(dec)*np.cos(ra),np.cos(dec)*np.sin(ra),np.sin(dec)])
    x=np.array([-np.sin(ra),np.cos(ra),0]);y=np.cross(pole,x)
    return np.stack([x*np.cos(w)+y*np.sin(w),y*np.cos(w)-x*np.sin(w),pole])

def detail(orb,ep,k,start,end,lat,lon,h,burn=None):
    site=ecef(lat,lon,h);up=vertical(lat,lon);east=vertical(0,lon+90);north=np.cross(up,east)
    def vectors(t):
        rot=ep.itrs(t);s=rotate(rot,orb.eval(t,burn));delay=norm(s-site)/C
        s=rotate(rot,orb.eval(t-delay,burn));body=ep.body(k,t)
        return unit(s-site),unit(body-site),np.arcsin(RAD[k]/norm(body-site)),s,body
    def separation(t,contact=False):
        s,q,rad,_,_=vectors(t);dist=np.arctan2(norm(np.cross(q,s)),dot(q,s));return dist-rad if contact else dist/rad
    # Optimize seconds relative to an origin so the optimizer never loses milliseconds on Unix time.
    low=max(orb.start+.012,start-75);high=min(orb.end,end+75)
    if low>=high:raise ValueError('该条带不在当前星历覆盖期内，请重新搜索。')
    trial=np.linspace(low,high,2+int((high-low)/1.5));i=int(np.argmin(separation(trial)));base=trial[i]
    t=base+minimize_scalar(lambda x:separation(base+x),bounds=(max(low-base,-2.5),min(high-base,2.5)),method='bounded',options={'xatol':1e-6}).x
    if not orb.valid(t):raise ValueError('该时刻 OEM 断档，无法细算。')
    s,q,rad,sat,body=vectors(t);distance=norm(sat-site);offset=separation(t);z=dot(up,q);alt=np.arcsin(z.clip(-1,1))/DEG;az=np.arctan2(dot(q,east),dot(q,north))/DEG%360
    right=unit(np.cross(q,up));top=np.cross(right,q);basis=np.stack([right,top,-q],axis=1)
    def xy(t):
        v,w,a,_,_=vectors(t);return (v-w)@basis[:,:2]/np.maximum(1e-12,np.sin(a))[...,None]
    speed=norm(xy(t+.01)-xy(t-.01))/.02;window=min(35,1.55/max(.01,speed));t1=t2=None
    if offset<=1.0 and alt>0:
        def limb(dt):return separation(t+dt,True)
        if limb(max(-window,low-t))>=0 and limb(min(window,high-t))>=0:
            t1=t+brentq(limb,max(-window,low-t),0);t2=t+brentq(limb,0,min(window,high-t))
    samples=np.linspace(max(low,t-window),min(high,t+window),49);sun=ep.body('sun',t);light=int(shade(sat,sun))
    result=dict(time=t,enter=t1,exit=t2,duration=(t2-t1) if t1 is not None else None,offset=offset,alt=alt,az=az,range=distance,light=light,diameter=rad*2/DEG*60,sunAlt=np.arcsin(dot(up,unit(sun-site)))/DEG,site=[lat,lon,h],body=k,station=orb.key,track=xy(samples).tolist(),mid=xy(t).tolist(),contacts=xy(np.array([t1,t2])).tolist() if t1 is not None else [],apparent=(100 if orb.key=='ISS' else 55)*.001/distance/DEG*3600,flag=any(o['t']-1<=t<=o['end']+1 for o in orb.estimate))
    if k=='moon':
        illumination=unit(sun-body)@basis;result.update(illumination=illumination.tolist(),fraction=(1+illumination[2])/2,axes=(moon_axes(t-norm(body-site)/C)@ep.itrs(t).T@basis).tolist())
    return result
