"""Offline terrain, local grids and optional AWS Skadi tiles. Horizontal coordinates WGS 84, heights in m."""
from orbits import D,CACHE,threading,requests,np,io,re
import json,math,concurrent.futures as cf,gzip,functools
from scipy.ndimage import map_coordinates
from PIL import Image
import shapely,shapely.geometry as geom

class China:
    def __init__(self):
        features=json.loads((D/'cn.json').read_text(encoding='utf8'))['features'];self.parts=[]
        for f in features:
            name=f['properties']['name']
            if not name:continue
            p=geom.shape(f['geometry']);p=p if p.is_valid else p.buffer(0);p=p.simplify(.005);shapely.prepare(p)
            self.parts.append((p,name,p.bounds))
    def match(self,path,ok):
        names=np.full(len(path),'',dtype=object);y,x=path[:,:2].T
        for shape,name,(w,s,e,n) in self.parts:
            ids=np.flatnonzero(ok&(x>w-.7)&(x<e+.7)&(y>s-.7)&(y<n+.7))
            if not len(ids):continue
            for j in (0,3,5):
                q=ids[shapely.contains_xy(shape,path[ids,j+1],path[ids,j])];names[q[names[q]=='']]=name
        return names!='',names

def sample(a,y,x):
    y,x=np.broadcast_arrays(y,x);return map_coordinates(a,[y.ravel(),x.ravel()],order=1,mode='nearest',output='float64').reshape(y.shape)

def tile_name(y,x):return f"{'N' if y>=0 else 'S'}{abs(y):02}{'E' if x>=0 else 'W'}{abs(x):03}"

pool=cf.ThreadPoolExecutor(max_workers=7)

def tilexy(lat,lon,z):
    return (lon+180)*(2**z)/360,(1-np.arcsinh(np.tan(np.radians(lat)))/np.pi)*(2**z)/2
class Fine:
    def __init__(self,z,x,y,b):
        self.xyz=(z,x,y);im=Image.open(io.BytesIO(b))
        if im.size!=(256,256):raise ValueError('地形切片尺寸不符。')
        a=np.asarray(im.convert('RGB'),dtype='float32');self.h=np.maximum(0,a[:,:,0]*256+a[:,:,1]+a[:,:,2]/256-32768)
        self.l=x*360/2**z-180;self.r=(x+1)*360/2**z-180
        self.n,self.s=np.degrees(np.arctan(np.sinh(np.pi*(1-2*np.array([y,y+1])/2**z))))
    def apply(self,y,x,h,quality,kind):
        ids=np.flatnonzero((x>=self.l)&(x<self.r)&(y>self.s)&(y<=self.n))
        if not len(ids):return
        z,i,j=self.xyz;u,v=tilexy(y.ravel()[ids],x.ravel()[ids],z)
        h.ravel()[ids]=sample(self.h,(v-j)*256-.5,(u-i)*256-.5);quality.ravel()[ids]=kind
@functools.lru_cache(maxsize=120)
def fine(z,x,y):
    f=CACHE/f'ter-{z}-{x}-{y}.png'
    if f.exists():return Fine(z,x,y,f.read_bytes())
    r=requests.get(f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png',timeout=(4,8));r.raise_for_status();g=Fine(z,x,y,r.content);f.write_bytes(r.content);return g

class Terrain:
    def __init__(self):
        with np.load(D/'dem.npz') as data:
            self.arr=data['h'];self.x=int(data['x']);self.y=int(data['y']);self.n=2**int(data['z'])
        self.egm=np.asarray(Image.open(D/'egm96.tif'));self.local=();self.version=0
        self.bounds=[[float(np.rad2deg(np.arctan(np.sinh(np.pi*(1-2*y/self.n))))),x/self.n*360-180] for x,y in [(self.x,self.y+self.arr.shape[0]/256),(self.x+self.arr.shape[1]/256,self.y)]]
    def undulation(self,y,x):return sample(self.egm,(90-np.asarray(y))*4,(np.asarray(x)+180)*4)
    def broad(self,y,x):
        u=((x+180)*self.n/360-self.x)*256-.5;v=((1-np.arcsinh(np.tan(np.deg2rad(np.clip(y,-84,84))))/np.pi)*self.n/2-self.y)*256-.5
        v0=sample(self.arr,v,u);return np.where((v>=0)&(u>=0)&(u<self.arr.shape[1])&(v<self.arr.shape[0]),np.maximum(0,v0),0)
    def sample(self,y,x,extra=()):
        y,x=np.broadcast_arrays(np.asarray(y,float),np.asarray(x,float));h=np.array(self.broad(y,x),order='C');quality=np.zeros(h.shape,dtype='uint8')
        for grid in extra:grid.apply(y,x,h,quality,1)
        for grid in self.local:grid.apply(y,x,h,quality,2)
        return h,quality
    def ellipsoid(self,y,x):return self.sample(y,x)[0]+self.undulation(y,x)
    def probe(self,lat,lon,extra=()):
        y,x=np.asarray(lat,float),np.asarray(lon,float);h=np.array(self.broad(y,x),order='C');q=np.zeros(h.shape,dtype='uint8');src='全国概览 DEM'
        for tile in extra:tile.apply(y,x,h,q,1)
        if int(q)==1:src='AWS 地形切片'
        for grid in self.local:
            if not grid.s<=lat<=grid.n or not grid.w<=lon<=grid.e:continue
            q[...] = 0;grid.apply(y,x,h,q,2)
            if int(q)==2:src='本地 DEM · '+grid.name
        return float(h),src
    def info(self):return [g.info() for g in self.local]
    def set(self,grids):self.local=tuple(sorted(grids,key=lambda x:-x.size));self.version+=1
    def nearby(self,y,x,distance=0,auto=False,az=None):
        warn=[];out=[];jobs=[]
        a=np.radians(np.linspace(0,360,150) if az is None else np.linspace(az-12,az+12,40))
        # Zoom 12 close to site, 11 farther away, 10 for full panorama. Only request the viewed sector.
        for z,limit in [(10 if az is None else 11,distance),(12,min(distance,12))]:
            r=np.linspace(0,limit,int(limit*2)+1)[:,None]/111.2
            u,v=tilexy(y+r*np.cos(a),x+r*np.sin(a)/np.cos(np.radians(y)),z)
            todo=list(dict.fromkeys(zip(np.floor(u).astype(int).ravel(),np.floor(v).astype(int).ravel())))
            for i,j in todo[:(16 if z==12 else 42)]:
                if not auto and not (CACHE/f'ter-{z}-{i}-{j}.png').exists():continue
                jobs.append((f'{z}/{i}/{j}',pool.submit(fine,z,i,j)))
        if jobs:cf.wait([j[1] for j in jobs],timeout=24)
        for name,future in jobs:
            try:out.append(future.result(timeout=0))
            except Exception:warn.append(name);future.cancel()
        return out,warn
    def horizon(self,lat,lon,alt_m,az,angle,diameter,extra,radius=45,wide=False):
        # Geometric line-of-sight, spherical forward geodesic, earth curvature. No k-factor refraction.
        span=180 if wide else 12;step=.25 if wide else .05
        angles=np.linspace(az-span,az+span,1+round(2*span/step));R=6371008.8
        r=np.arange(20,radius*1000+1,35)[None,:]/R;a=np.deg2rad(lat);b=np.deg2rad(lon);peak=[];dist=[];counts=np.zeros(3);target=[]
        for chunk in np.array_split(angles,1+len(angles)//100):
            z=np.deg2rad(chunk)[:,None];y=np.arcsin(np.sin(a)*np.cos(r)+np.cos(a)*np.sin(r)*np.cos(z));x=b+np.arctan2(np.sin(z)*np.sin(r)*np.cos(a),np.cos(r)-np.sin(a)*np.sin(y))
            h,quality=self.sample(np.rad2deg(y),np.rad2deg(x),extra);counts+=np.bincount(quality.ravel(),minlength=3)
            el=np.rad2deg(np.arctan2((R+h)*np.cos(r)-(R+alt_m),(R+h)*np.sin(r)))
            # Coarse DEM cannot resolve nearby ridges; avoid artificial cliffs at resolution seams.
            el[(quality==0)&(r*R<800)]=-90;idx=np.argmax(el,axis=1);peak.extend(el[np.arange(len(idx)),idx]);dist.extend(r[0,idx]*R*.001);target.extend(np.mean(quality>0,axis=1))
        mid=len(peak)//2;values=np.array(peak);gap=angle-values[mid];rad=diameter/120
        edge=(angles-az)*max(.001,np.cos(np.radians(angle)));ix=abs(edge)<=rad
        chord=np.sqrt(np.maximum(0,rad**2-edge[ix]**2));lowest=float(np.min(angle-chord-values[ix]));highest=float(np.max(angle+chord-values[ix]))
        return {'angles':angles.round(3).tolist(),'ridge':values.round(4).tolist(),'km':np.round(dist,2).tolist(),'height':round(float(peak[mid]),3),'distance':round(float(dist[mid]),2),'clearance':round(float(gap),3),'edge':round(lowest,3),'visibility':'全盘高于山脊' if lowest>0 else ('全盘被遮' if highest<=0 else '盘面部分被遮'),'coverage':round(100*(counts[1]+counts[2])/counts.sum(),1),'local':round(100*counts[2]/counts.sum(),1),'sightCoverage':round(100*target[mid],1)}
