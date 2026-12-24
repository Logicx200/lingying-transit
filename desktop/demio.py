"""On-demand, read-only DEM access. Never stage a native selection or decode a full large raster."""
from pathlib import Path
import contextlib, json, math, os, sys, uuid, tempfile, threading, subprocess, functools, re, gzip, shutil, struct
import numpy as np
from flask import Request,request
from orbits import ROOT,CACHE
if sys.platform=='win32' and sys.version_info[:2]==(3,11) and struct.calcsize('P')==8:
    sys.path.insert(0,str(ROOT/'vendor'))
try:
    import rasterio
    from rasterio.windows import Window
    from rasterio.warp import transform,transform_bounds
    from rasterio.errors import RasterioError
    HAS_GDAL=True
except (ImportError,OSError) as err:
    HAS_GDAL=False
    print('GeoTIFF reader:',err)

SUFFIX=('.tif','.tiff','.hgt','.hgt.gz','.dem','.img','.dt0','.dt1','.dt2')
MAXFILES=256
BLOCK=512
# The OS chooser runs separately: no Tk state in the threaded local web service.
PICKER=r'''import tkinter as tk, json,sys
from tkinter import filedialog
w=tk.Tk();w.withdraw();w.attributes('-topmost', True);w.update()
try:
 if sys.argv[-1]=='folder':
  d=filedialog.askdirectory(parent=w,title='选择含 DEM 文件的文件夹（只读取本层）',mustexist=True);a=[d] if d else []
 else:
  a=filedialog.askopenfilenames(parent=w,title='选择本地高程数据（支持多选）',filetypes=[('数字高程','*.tif *.tiff *.hgt *.hgt.gz *.dem *.img *.dt0 *.dt1 *.dt2'),('所有文件','*.*')])
 print(json.dumps(list(a),ensure_ascii=True))
finally:w.destroy()
'''
PICK_LOCK=threading.Lock()
def choose(mode):
    if not PICK_LOCK.acquire(False):raise ValueError('已有一个选取窗口，请先完成或取消它。')
    try:
        p=subprocess.run([sys.executable,'-X','utf8','-c',PICKER,mode],capture_output=True,timeout=900,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode:raise ValueError('系统选取窗口不可用，请改用下方的浏览器导入。')
        paths=[Path(i) for i in json.loads(p.stdout)]
        if mode=='folder' and paths:
            paths=sorted(f for f in paths[0].iterdir() if f.is_file() and f.name.lower().endswith(SUFFIX))
            if not paths:raise ValueError('此文件夹内没有支持的高程文件。只检查当前目录，不含子目录。')
        return paths
    except subprocess.TimeoutExpired:raise ValueError('文件选择超时，原 DEM 保持不变。')
    finally:PICK_LOCK.release()

class DiskRequest(Request):
    """Browser fallback writes directly into managed temporary files, with no second copy."""
    def _get_file_stream(self,total_content_length,content_type,filename=None,content_length=None):
        if self.path!='/api/terrain':return super()._get_file_stream(total_content_length,content_type,filename,content_length)
        suffix=next((s for s in SUFFIX if (filename or '').lower().endswith(s)),None)
        if not suffix:raise ValueError('不支持此文件类型，请选择 DEM，而不是压缩包或图片。')
        if not hasattr(self,'dem_staging'):self.dem_staging=tempfile.TemporaryDirectory(dir=CACHE,prefix='import-')
        return open(Path(self.dem_staging.name)/(uuid.uuid4().hex+suffix),'w+b')
    def close(self):
        super().close()
        if getattr(self,'dem_staging',None):self.dem_staging.cleanup()

class Raster:
    def __init__(self,path,name=None,staging=None):
        self.path=Path(path).resolve();self.name=name or self.path.name;self.staging=staging;self.lock=threading.RLock();self.ds=None;self.mm=None;self.id=uuid.uuid4().hex[:16]
        self.size_bytes=self.path.stat().st_size;self.hgt=self.name.lower().endswith(('.hgt','.hgt.gz'));self.scale=1.;self.offset=0.;self.trans=None;self.epsg=4326;self.desc='WGS84';self.nodata=-32768
        if not self.name.lower().endswith(SUFFIX) or not self.path.is_file():raise ValueError('文件类型不支持。')
        if self.hgt:
            m=re.search(r'([NS])(\d\d)([EW])(\d\d\d)',self.name.upper())
            if not m:raise ValueError('HGT 文件名需要包含区块坐标，如 N39E116.hgt。')
            self.s=int(m[2])*(1 if m[1]=='N' else -1);self.w=int(m[4])*(1 if m[3]=='E' else -1);self.e=self.w+1;self.n=self.s+1
            if self.name.lower().endswith('.gz'):
                with gzip.open(self.path,'rb') as f:
                    raw=f.read(3601**2*2+1)
                sz=len(raw);self.mm=np.frombuffer(raw,'>i2') if sz%2==0 else None
            else:sz=self.size_bytes
            self.h=self.wid=math.isqrt(sz//2)
            if self.h not in (1201,3601) or self.h**2*2!=sz:raise ValueError('HGT 应为 1201 或 3601 边长，压缩文件需为 .hgt.gz。')
            if self.mm is None:self.mm=np.memmap(self.path,dtype='>i2',mode='r')
            self.mm=self.mm.reshape(self.h,self.wid);self.size=111195/(self.h-1);self.desc='HGT · WGS84'
        else:
            if not HAS_GDAL:raise ValueError('缺少 Rasterio 读取组件，请使用配套启动脚本和完整程序目录。')
            # Explicit raster formats only; never accept VRT, archives, URLs or remote links.
            with rasterio.Env(GDAL_CACHEMAX=48*1024**2,GDAL_PAM_ENABLED='NO'):
                driver={'.dem':'USGSDEM','.img':'HFA','.dt0':'DTED','.dt1':'DTED','.dt2':'DTED'}.get(self.path.suffix.lower(),'GTiff')
                self.ds=ds=rasterio.open(str(self.path),mode='r',driver=driver,sharing=False)
                if not ds.crs:raise ValueError('缺少地理坐标系，需带坐标参考的 DEM。')
                if ds.count!=1 or np.dtype(ds.dtypes[0]).kind not in 'iuf':raise ValueError('需要单波段数值高程，不能使用彩色影像。')
                if ds.width<2 or ds.height<2:raise ValueError('栅格过小。')
                self.h,self.wid=ds.height,ds.width;self.trans=~ds.transform;self.crs=ds.crs;self.epsg=ds.crs.to_epsg();self.desc=ds.driver+' · '+(f'EPSG:{self.epsg}' if self.epsg else '自定义坐标系')
                self.w,self.s,self.e,self.n=transform_bounds(ds.crs,'EPSG:4326',*ds.bounds,densify_pts=32)
                if not all(math.isfinite(f) for f in (self.w,self.s,self.e,self.n)):raise ValueError('栅格的地理范围无效。')
                self.scale=float(ds.scales[0]);self.offset=float(ds.offsets[0]);self.nodata=ds.nodata
                if (ds.units[0] or '').lower() in ('ft','foot','feet','us_survey_foot','us survey foot'):self.scale*=.3048;self.offset*=.3048
                if ds.crs.is_projected:
                    try:factor=ds.crs.linear_units_factor[1]
                    except Exception:factor=1
                    self.size=math.sqrt(abs(ds.transform.determinant))*factor
                else:self.size=math.sqrt(abs(ds.transform.determinant))*111195
                # Exercise the decoder on one small window; a bad file must not displace a valid one.
                ds.read(1,window=Window(0,0,1,1))
        if not math.isfinite(self.size) or self.size<=0:raise ValueError('像元尺寸为零或无效。')
    def __del__(self):
        if getattr(self,'ds',None) is not None:
            with contextlib.suppress(Exception):self.ds.close()
        self.mm=None
    def info(self):
        return dict(id=self.id,name=self.name,m=round(self.size,2),bounds=[self.s,self.w,self.n,self.e],shape=[self.wid,self.h],bytes=self.size_bytes,format=self.desc,temporary=self.staging is not None,inside=self.w<143 and self.e>68 and self.n>0 and self.s<57)
    def read(self,row,col):
        y,x=row*BLOCK,col*BLOCK;w=min(BLOCK+1,self.wid-x);h=min(BLOCK+1,self.h-y)
        if self.mm is not None:
            v=self.mm[y:y+h,x:x+w].astype('float32');v[v==self.nodata]=np.nan
        else:
            try:
                with self.lock:
                    vals=self.ds.read(1,window=Window(x,y,w,h),masked=True,out_dtype='float32')
                    v=vals.filled(np.nan)
            except Exception as err:raise ValueError(f'无法读取 {self.name} 的高程窗口，请检查文件完整性或磁盘连接：{str(err)[:120]}') from err
        if self.scale!=1. or self.offset!=0.:v=v*self.scale+self.offset
        v[~np.isfinite(v)|(v< -500)|(v>9500)]=np.nan
        return v
    def apply(self,y,x,h,quality,kind):
        ids=np.flatnonzero((x>=self.w)&(x<=self.e)&(y>=self.s)&(y<=self.n))
        if not len(ids):return
        lon=x.ravel()[ids];lat=y.ravel()[ids]
        if self.hgt:
            col=(lon-self.w)*(self.wid-1);row=(self.n-lat)*(self.h-1)
        else:
            if self.epsg not in (4326,4490):
                lon,lat=transform('EPSG:4326',self.crs,lon,lat);lon=np.asarray(lon);lat=np.asarray(lat)
            t=self.trans;col=t.a*lon+t.b*lat+t.c-.5;row=t.d*lon+t.e*lat+t.f-.5
        ok=(col>=-.5)&(row>=-.5)&(col<=self.wid-.5)&(row<=self.h-.5)
        if not ok.any():return
        ids=ids[ok];col=np.clip(col[ok],0,self.wid-1);row=np.clip(row[ok],0,self.h-1)
        xx=np.minimum(np.floor(col).astype('int64'),self.wid-2);yy=np.minimum(np.floor(row).astype('int64'),self.h-2)
        stride=math.ceil(self.wid/BLOCK);groups=(yy//BLOCK)*stride+xx//BLOCK;order=np.argsort(groups,kind='stable');bins=groups[order];chunks=np.split(order,1+np.flatnonzero(bins[1:]!=bins[:-1]));out=h.ravel();q=quality.ravel()
        for ix in chunks:
            by,bx=divmod(int(groups[ix[0]]),stride);tile=cached(self,by,bx);i=yy[ix]-by*BLOCK;j=xx[ix]-bx*BLOCK
            ax=col[ix]-xx[ix];ay=row[ix]-yy[ix];vals=np.stack((tile[i,j],tile[i,j+1],tile[i+1,j],tile[i+1,j+1]));weights=np.stack(((1-ax)*(1-ay),ax*(1-ay),(1-ax)*ay,ax*ay));valid=np.isfinite(vals)
            # Do not bridge an explicitly void cell with neighbouring samples.
            good=valid[np.argmax(weights,axis=0),np.arange(len(ix))];weights*=valid
            v=np.nansum(vals*weights,axis=0)/np.maximum(1e-12,weights.sum(axis=0));loc=ids[ix[good]];out[loc]=v[good];q[loc]=kind

# Global, not per-file: 64 x 513 x 513 float32 ~= 64.3 MiB; eviction never affects correctness.
@functools.lru_cache(maxsize=64)
def cached(grid,row,col):return grid.read(row,col)

def install_dem(app,terrain,guard,status):
    app.request_class=DiskRequest
    @app.post('/api/terrain')
    def set_dem():
        mode=request.args.get('mode','upload');append=request.args.get('append')=='1';original=terrain.version
        if mode=='remove' or mode=='reset':
            with guard:
                old=terrain.local;id=request.args.get('id','');new=[] if mode=='reset' else [g for g in old if g.id!=id]
                if mode=='remove' and len(old)==len(new):raise ValueError('列表已变化，请刷新。')
                terrain.set(new);cached.cache_clear();return status()
        if mode in ('native','folder'):
            paths=choose(mode)
            if not paths:return dict(cancelled=True)
            sources=[(path,path.name,None) for path in paths]
        elif mode=='upload':
            files=request.files.getlist('file')
            if not files:raise ValueError('请选择至少一个高程文件。')
            stage=request.dem_staging;request.dem_staging=None;sources=[]
            for f in files:
                f.stream.flush();path=Path(f.stream.name);f.close();sources.append((path,Path(f.filename).name,stage))
        else:raise ValueError('无法识别 DEM 选择方式。')
        if len(sources)>MAXFILES:raise ValueError(f'请每次选择不超过 {MAXFILES} 个文件。')
        grids=[]
        for path,name,hold in sources:
            try:grids.append(Raster(path,name,hold))
            except Exception as e:raise ValueError(f'{name}：{str(e)[:230]}') from e
        with guard:
            if terrain.version!=original:raise ValueError('其他页面更新了高程数据，请刷新后重选。')
            unique={os.path.normcase(str(g.path)):g for g in ([*terrain.local,*grids] if append else grids)}
            if len(unique)>MAXFILES:raise ValueError(f'同时打开的文件不能超过 {MAXFILES} 个。')
            terrain.set(list(unique.values()));cached.cache_clear();return status()
    @app.post('/api/terrain/inspect')
    def inspect():
        p=request.get_json();lat=float(p['lat']);lon=float(p['lon'])
        if not 0<=lat<=57 or not 68<=lon<=143:raise ValueError('请选择高程数据覆盖范围内的点。')
        with guard:
            value,src=terrain.probe(lat,lon,[])
            return dict(lat=lat,lon=lon,height=round(value,2),source=src,version=terrain.version)
