"""Point-in-time orbital differences plus independent TLE shadow geometry.
Satellite.js in the browser and python-sgp4 here use WGS72; ground geometry is WGS84.
"""
import time
import numpy as np
import erfa
from astropy.time import Time
from astropy import units as u
from flask import request
from sgp4.api import Satrec, SGP4_ERRORS
import elements
from sky import D, CACHE, EOP, core, detail, region_sky, norm, unit, dot, rotate

def teme_gcrs(t):
    # Consistent with the Vallado GMST82 convention used by Astropy TEME -> ITRS.
    ut=t.ut1;tt=t.tt;xp,yp=EOP.pm_xy(t);x=xp.to_value(u.rad);y=yp.to_value(u.rad)
    fixed=erfa.c2t06a(tt.jd1,tt.jd2,ut.jd1,ut.jd2,x,y)
    teme=erfa.c2tcio(np.broadcast_to(np.eye(3),t.shape+(3,3)),erfa.gmst82(ut.jd1,ut.jd2),erfa.pom00(x,y,np.zeros(t.shape)))
    return fixed.swapaxes(-1,-2)@teme

class Propagator:
    estimate=()
    def __init__(self,key,v):
        self.key=key;self.v=v;self.sat=Satrec.twoline2rv(v['line1'],v['line2']);self.epoch=v['epoch'];self.start=self.epoch-elements.MAX_SPAN;self.end=self.epoch+elements.MAX_SPAN
    def valid(self,t):return (t>=self.start)&(t<=self.end)
    def eval(self,t,burn=None):
        if burn:raise ValueError('TLE 不能叠加假设调相。')
        a=np.asarray(t,dtype=float);day=np.floor(a.ravel()/86400.);fraction=(a.ravel()-day*86400.)/86400.
        err,pos,_=self.sat.sgp4_array(day+2440587.5,fraction)
        if err.any():raise ValueError('SGP4: '+SGP4_ERRORS.get(int(err.max()),'计算异常'))
        # Small windows: a sparse cubic frame grid is both quick and sub-mm at LEO.
        axis=day[0]*86400.;j=(a.ravel()-axis)/3600.;base=np.floor(j).astype(int);f=j-base
        lo=int(base.min())-1;hi=int(base.max())+2;cachekey=(axis,lo,hi)
        if getattr(self,'_key',None)!=cachekey:
            self._grid=teme_gcrs(Time(axis+3600*np.arange(lo,hi+1),format='unix',scale='utc'));self._key=cachekey
        basis=[-f*(f-1)*(f-2)/6,(f+1)*(f-1)*(f-2)/2,-(f+1)*f*(f-2)/2,(f+1)*f*(f-1)/6]
        m=sum(w[:,None,None]*self._grid[base-lo+i-1] for i,w in enumerate(basis))
        return rotate(m,pos).reshape(a.shape+(3,))

def get_track(o,sg,ep,k,times,land):
    t=np.asarray(times,dtype='float64');pad=60
    extra=np.arange(1,pad+1)*.75;axis=np.concatenate((t[0]-extra[::-1],t,t[-1]+extra))
    y,x,good,*_=core(sg,ep,k,axis,None,land.ellipsoid)
    good&=np.isfinite(y)&np.isfinite(x)&sg.valid(axis)
    points=[([round(float(y[i]),8),round(float(x[i]),8),round(float(axis[i]),6)] if hit else None) for i,hit in enumerate(good)]
    base=o.eval(t);sat=sg.eval(t);vel=o.eval(t+.05)-o.eval(t-.05);R=unit(base);N=unit(np.cross(base,vel));T=np.cross(N,R);diff=sat-base
    orbit=np.stack([norm(diff),dot(diff,R),dot(diff,T),dot(diff,N)],axis=-1)
    return {'points':points,'pad':pad,'orbit':orbit.round(6).tolist()}

def site_diff(sg,ep,k,start,end,site):
    if len(site)!=3:raise ValueError('机位参数无效。')
    y,x,h=map(float,site)
    if not (0<=y<=57 and 68<=x<=143 and -1000<h<12000):raise ValueError('机位参数异常。')
    a=detail(sg,ep,k,start,end,y,x,h)
    if min(a['time']-start+75,end+75-a['time'])<.1:return None
    return {key:a[key] for key in ['time','enter','exit','duration','offset','alt','light','track','mid','contacts']}

def install_comparison(app,land,store,guard,safe_end):
    seed=D/'tle.json';cache=CACHE/'tle.json';state=elements.newest(seed,cache);local={}
    def summary():
        return {**state,'items':{**state['items'],**local},'manual':list(local),'source':'CelesTrak','url':elements.SOURCE}
    @app.post('/api/tle')
    def endpoint():
        nonlocal state
        d=request.get_json();cmd=d.get('action','status');k=d.get('station')
        if cmd in ('import','restore') and k not in elements.IDS:raise ValueError('无效空间站。')
        with elements.lock:
            if cmd=='refresh':
                if time.time()-state.get('checked',0)<elements.CHECK_GAP:return {**summary(),'cooldown':True}
                new=elements.refresh(state,manual=True);elements.save(cache,new);state=new
            elif cmd=='import':
                raw=str(d['raw']);
                if len(raw)>131072:raise ValueError('TLE 文本过大。')
                v=elements.parse(raw).get(k)
                if not v:raise ValueError('没有匹配目标的 TLE。')
                if v['epoch']>time.time()+21600:raise ValueError('TLE 历元异常，超过当前时间 6 小时。')
                sg=Propagator(k,v);sg.eval(v['epoch']);local[k]=v
            elif cmd=='restore':local.pop(k,None)
            return summary()
    @app.post('/api/compare')
    def compare():
        d=request.get_json();key=d['station'];k=d['body'];o=store.entries[key];v=summary()['items'].get(key)
        if not v or v['id']!=d['tle']:raise ValueError('TLE 版本变化，请重新读取对照数据。')
        if k not in ('sun','moon') or d.get('version')!=o.id or d.get('demVersion')!=land.version:raise ValueError('轨道或地形有变化，请重搜。')
        if d.get('sim'):raise ValueError('模拟带不与 TLE 混合对照。')
        a=float(d['start']);b=float(d['end']);sg=Propagator(key,v)
        if not o.start<=a<b<=min(safe_end(o)+.00001,a+3600):raise ValueError('带段不在 OEM 有效窗口。')
        if a<sg.start+75 or b>sg.end-75:raise ValueError('与 TLE 历元相距超过约 7 天，已停止外推。请选择更近时段或导入临近历元的 TLE。')
        ep=region_sky(a-80,b+80)
        if d.get('site') is not None:return {'site':site_diff(sg,ep,k,a,b,d['site'])}
        t=np.asarray(d['times'],dtype='float64')
        if t.ndim!=1 or not 2<=len(t)<=5000 or not np.isfinite(t).all() or abs(t[0]-a)>.001 or abs(t[-1]-b)>.001 or not (np.diff(t)>0).all() or not np.all(o.valid(t)):raise ValueError('带段采样错误。')
        with guard:return get_track(o,sg,ep,k,t,land)
