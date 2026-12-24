"""CCSDS OEM (KVN) ingestion and short-arc state interpolation. All epochs UTC Unix seconds."""
from pathlib import Path
import io,zipfile,requests,re,threading,time,datetime as dt,urllib.parse,hashlib,os
import numpy as np
from scipy.ndimage import median_filter
ROOT=Path(__file__).resolve().parent; D=ROOT/'data'; CACHE=ROOT/'cache';CACHE.mkdir(exist_ok=True)
URL={'CSS':'https://www.cmse.gov.cn/gfgg/zgkjzgdcs/', 'ISS':'https://nasa-public-data.s3.amazonaws.com/iss-coords/current/ISS_OEM/ISS.OEM_J2K_EPH.txt'}
LOCK=threading.RLock();MU=398600.4418

def norm(v):return np.linalg.norm(v,axis=-1)
def unit(v):return v/np.maximum(norm(v)[...,None],1e-28)
def dot(a,b):return np.sum(a*b,axis=-1)
def utc(s):
    s=s.strip().replace('Z','+00:00')
    if re.match(r'^\d{4}-\d{3}T',s):s=dt.datetime.strptime(s[:8],'%Y-%j').date().isoformat()+s[8:]
    d=dt.datetime.fromisoformat(s);return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).timestamp()

def unpack(raw):
    if raw[:2]!=b'PK':return raw
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        items=[i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(('.oem','.txt','.dat','.kvn')) and i.file_size<16_000_000]
        if not items:raise ValueError('压缩包内没有可读的 OEM 文本。')
        return z.read(max(items,key=lambda i:i.file_size))

def fetch(name):
    url=URL[name];r=requests.get(url,timeout=18);r.raise_for_status()
    if name=='CSS':
        links=re.findall(r'''(?:href|src)\s*=\s*["']([^"']+?\.zip(?:\?[^"']*)?)["']''',r.content.decode('utf-8','ignore'),re.I)
        if not links:raise ValueError('官网未找到 OEM ZIP，请手动导入。')
        for link in dict.fromkeys(links[:12]):
            address=urllib.parse.urljoin(url,link);u=urllib.parse.urlparse(address)
            if u.hostname not in ('www.cmse.gov.cn','cmse.gov.cn') or u.scheme!='https':continue
            try:
                r=requests.get(address, timeout=18);r.raise_for_status()
                if r.content[:2]==b'PK':return unpack(r.content)
            except requests.RequestException:continue
        raise ValueError('未能下载天宫 OEM 压缩包。')
    return r.content

class Orbit:
    def __init__(self,key,raw,source):
        self.key=key;self.id=hashlib.sha256(raw).hexdigest()[:12];self.source=source
        meta={};comments=[];epochs=[];sv=[];breaks=[];cov=False;self.url=URL[key]
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:text=raw.decode('gb18030',errors='replace')
        for line in text.splitlines():
            s=line.strip()
            if not s:continue
            if s.startswith('COMMENT'):
                comments.append(s[7:].strip()[:600]);continue
            if s=='COVARIANCE_START':cov=True
            if s=='COVARIANCE_STOP':cov=False
            if cov:continue
            if s=='META_START' and epochs:breaks.append(len(epochs))
            if '=' in s:
                k,v=map(str.strip,s.split('=',1));meta[k]=v
                if k=='TIME_SYSTEM' and v.upper()!='UTC':raise ValueError('只支持 UTC 时间系。')
                if k=='REF_FRAME' and v.upper() not in ['EME2000','J2000','GCRF','ICRF']:raise ValueError('不支持此参考系：'+v)
                if k=='CENTER_NAME' and v.upper()!='EARTH':raise ValueError('需要地心 OEM。')
                if k=='OBJECT_ID' and v.upper() not in ({'CSS','2021-035A','2021-035-A','48274'} if key=='CSS' else {'1998-067-A','1998-067A','ISS','25544'}):raise ValueError('轨道目标 ID 与所选空间站不一致：'+v)
                continue
            if s[0].isdigit():
                parts=s.split()
                if len(parts)<7:raise ValueError('缺失速度分量。')
                epochs.append(utc(parts[0]));sv.append([float(f) for f in parts[1:7]])
        if len(epochs)<4 or len(epochs)>90000 or not {'REF_FRAME','TIME_SYSTEM','OBJECT_ID','CREATION_DATE'}<=meta.keys():raise ValueError('不是支持的 CCSDS OEM 文本，或缺失元数据。')
        t=np.array(epochs);sv=np.array(sv);dtm=np.diff(t)
        if (dtm<0).any() or not np.isfinite(sv).all() or np.any(np.abs(norm(sv[:,:3])-6750)>500) or np.any(np.abs(norm(sv[:,3:])-7.7)>1):raise ValueError('状态向量时序、单位或数值异常。')
        self.t=t;self.state=sv;self.start=float(t[0]);self.end=float(t[-1]);self.m=meta;self.created=utc(meta['CREATION_DATE']);self.comments=comments[:240]
        self.notices=[x for x in comments if re.search('MANEUV|REBOOST|BURN|DELTA.?V|PHASING|BOOST|DEORBIT|THRUST|调相|变轨|机动|点火|轨控',x,re.I)]
        self.estimate=[]
        # Energy including Earth's J2; deviations are flags, not announced maneuvers.
        r=norm(sv[:,:3]);v=norm(sv[:,3:]);e=v*v/2-MU/r*(1-.5*1.08262668e-3*(6378.137/r)**2*(3*(sv[:,2]/r)**2-1))
        dv=np.diff(e)*1000/v[:-1]; resid=dv-median_filter(dv,size=9,mode='nearest')
        flags=(np.abs(resid)>.20)&(dtm<361)
        for i in np.flatnonzero(flags):
            if self.estimate and t[i]-self.estimate[-1]['end']<2:
                self.estimate[-1]['end']=float(t[i+1]);self.estimate[-1]['dv']+=float(resid[i])
            else:self.estimate.append({'t':float(t[i]),'end':float(t[i+1]),'dv':float(resid[i])})
        for o in self.estimate:o['dv']=round(o['dv'],3)
        cuts=(dtm<.1)|(dtm>361)|flags
        for b in breaks:cuts[b-1]=True
        self.gaps=[(float(t[i]),float(t[i+1])) for i in np.where(dtm>361)[0]]
        # Position and velocity constrained polynomial: four nearby states (order 7),
        # do not borrow data across impulses or metadata boundaries. Cubic within a flagged interval.
        m=len(t)-1;co=np.zeros((m,8,3));ii=np.arange(m);h=np.maximum(.001,dtm)[:,None]
        co[:,0]=sv[:-1,:3];co[:,1]=h*sv[:-1,3:];diff=np.diff(sv[:,:3],axis=0)
        co[:,2]=3*diff-2*co[:,1]-h*sv[1:,3:];co[:,3]=-2*diff+co[:,1]+h*sv[1:,3:]
        for idx in np.split(np.arange(len(t)),np.flatnonzero(cuts)+1):
            if len(idx)<4:continue
            ii=idx[:-1];js=np.clip(ii-1,idx[0],idx[-1]-3)[:,None]+np.arange(4)
            x=(t[js]-t[ii,None])/h[ii];powers=np.arange(8);vp=x[...,None]**powers
            vd=powers*x[...,None]**np.maximum(0,powers-1);mat=np.concatenate((vp,vd),axis=1)
            rhs=np.concatenate((sv[js,:3],sv[js,3:]*h[ii,None]),axis=1)
            good=(np.linalg.cond(mat)<1.e11)
            if good.any():co[ii[good]]=np.linalg.solve(mat[good],rhs[good])
        self.co=co;self.inv=1/h[:,0]
    def info(self):
        return dict(station=self.key,id=self.id,source=self.source,url=self.url,start=self.start,end=self.end,created=self.created,frame=self.m['REF_FRAME'],count=len(self.t),notices=self.notices,comments=self.comments,signals=self.estimate[:100],gaps=self.gaps)
    def eval(self,t,burn=None):
        t=np.asarray(t);i=np.clip(self.t.searchsorted(t,side='right')-1,0,len(self.t)-2);x=((t-self.t[i])*self.inv[i])[...,None]
        p=self.co[i,7]
        for j in range(6,-1,-1):p=p*x+self.co[i,j]
        if burn:
            # First-order Hill / Clohessy-Wiltshire displacement after a tangential impulse.
            epoch,dv=burn;r0=self.eval(epoch);n=(MU/norm(r0)**3)**.5
            th=(np.maximum(0.,t-epoch)*n)[...,None];s=dv/(1000*n)
            radial=unit(p);tangent=unit(np.cross(unit(np.cross(p,self.state[i,3:])),radial))
            p=p+s*(2*(1-np.cos(th))*radial+(4*np.sin(th)-3*th)*tangent)
        return p
    def valid(self,t):
        ok=(t>=self.start)&(t<=self.end)
        for a,b in self.gaps:ok&=(t<=a)|(t>=b)
        return ok

class Store:
    def __init__(self):
        self.entries={};self.old={};self.checks={}
        for name in URL:
            for p,s in [(CACHE/(name+'.user'),'本地导入'),(CACHE/(name+'.oem'),'官网同步'),(D/(name+'.oem'),'随包官网快照')]:
                if p.exists() and p.stat().st_size:
                    try:self.entries[name]=Orbit(name,p.read_bytes(),s);break
                    except Exception as ex:print('OEM',p.name,ex)
    def put(self,k,raw=None):
        manual=raw is not None;check={}
        if k=='ISS' and not manual:
            from iss import latest
            raw,check=latest()
        else:raw=unpack(raw) if manual else fetch(k)
        o=Orbit(k,raw,'本地导入' if manual else '官网同步')
        with LOCK:
            old=self.entries.get(k);dest=CACHE/(k+('.user' if manual else '.oem'))
            if not manual:
                result='updated'
                if old and o.created<old.created:result='older'
                elif old and o.id==old.id:result='same'
                elif old and abs(o.created-old.created)<.001 and o.end<=old.end and np.array_equal(o.t,old.t) and np.allclose(o.state,old.state,rtol=0,atol=1.e-9) and o.notices==old.notices:result='same'
                elif o.end<=time.time():result='expired'
                self.checks[k]={**check,'checked':int(time.time()),'result':result,'published':o.created}
                if result!='updated':return old.info() if old else None
            else:self.checks.pop(k,None)
            if old and old.id!=o.id:
                self.old[k]=old
                (CACHE/(k+'.previous')).write_bytes(next(p for p in (CACHE/(k+'.user'),CACHE/(k+'.oem'),D/(k+'.oem')) if p.exists() and p.stat().st_size and hashlib.sha256(p.read_bytes()).hexdigest()[:12]==old.id).read_bytes())
            tmp=dest.with_suffix('.partial');tmp.write_bytes(raw);os.replace(tmp,dest)
            if not manual and (CACHE/(k+'.user')).exists():(CACHE/(k+'.user')).write_bytes(b'')
            self.entries[k]=o
        return o.info()
