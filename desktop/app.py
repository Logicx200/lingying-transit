"""凌影 | local-only web application. Start with python app.py."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
from sky import *
from land import Terrain,China
from demio import install_dem,HAS_GDAL
import math,json,sys,webbrowser,gzip,concurrent.futures as cf
from flask import Flask,request,jsonify,send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server
app=Flask(__name__,static_folder=str(ROOT/'static'),static_url_path='/static');app.config['MAX_CONTENT_LENGTH']=None;app.json.ensure_ascii=False
store=Store();land=Terrain();border=China();guard=threading.RLock();history=CACHE/'bulletins.json';signals=CACHE/'signals.json'

def load(path):
    if path.is_file():return json.loads(path.read_text(encoding='utf8'))
    return {k:[] for k in URL}

def persist(path,obj):
    tmp=path.with_suffix('.new');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8');os.replace(tmp,path)
notes=load(history);record=load(signals)

def number(x,a,b):
    try:n=float(x)
    except (TypeError,ValueError):raise ValueError('请填写有效数字。')
    if not a<=n<=b or not math.isfinite(n):raise ValueError(f'数值应在 {a} 到 {b} 之间。')
    return n

def station(s):
    if s not in URL:raise ValueError('请选择 CSS 或 ISS。')
    return s

def merge(o):
    with guard:
        items=record[o.key];now=time.time()
        # Keep past candidates across updates, remove replaced future forecasts.
        items=[i for i in items if i['t']<min(now,o.start)]
        for v in o.estimate:
            if not any(abs(i['t']-v['t'])<1800 for i in items):items.append(v)
        record[o.key]=sorted(items,key=lambda i:i['t'])[-120:]
        if items:persist(signals,record)
for orb in store.entries.values():merge(orb)

def projection(k):
    series=[i for i in record[k] if i['end']<time.time() and i['dv']>.3]
    if len(series)<3:return None
    a=series[-7:];periods=np.diff([i['t'] for i in a]);d=float(np.median(periods));when=a[-1]['t']+d
    if d<3600 or when<time.time():return None
    return dict(time=when,dv=round(float(np.median([i['dv'] for i in a])),3),count=len(a),scatter=round(float(np.std(periods)/86400),1))

def status():
    return dict(checks=store.checks,orbits={k:o.info() for k,o in store.entries.items()},dem=land.info(),gdal=HAS_GDAL,demVersion=land.version,bounds=land.bounds,notes=notes,forecast={k:projection(k) for k in URL},kernel='JPL DE421' if KERNEL!='builtin' else 'ERFA 内置近似',eop=EOP_END,now=time.time())

@app.before_request
def check_host():
    if request.path!='/api/terrain' and (request.content_length or 0)>64*1024**2:return jsonify(error='请求太大，请减少导出的带段。'),413
    if request.host.split(':')[0] not in ['127.0.0.1','localhost']:return 'Local only',403
    if request.method=='POST' and ((request.headers.get('Origin') and request.headers.get('Origin')!='http://'+request.host) or request.headers.get('X-Lingying')!='1'):return 'Local app requests only',403
@app.after_request
def modify(res):
    res.headers['X-Content-Type-Options']='nosniff';res.headers['X-Frame-Options']='DENY';res.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    if request.path.startswith('/api/'):
        res.headers['Cache-Control']='no-store'
        if res.mimetype=='application/json' and 'gzip' in request.headers.get('Accept-Encoding','') and res.content_length and res.content_length>8000:
            res.set_data(gzip.compress(res.get_data(),compresslevel=3));res.headers['Content-Encoding']='gzip'
    return res
@app.errorhandler(Exception)
def fail(err):
    if isinstance(err,HTTPException):return jsonify(error=('本次请求超出限制。若导入高程，建议直接选本机文件而非浏览器导入。' if err.code==413 else err.description)),err.code
    if isinstance(err,requests.RequestException):return jsonify(error='网络数据未能取得，请稍后重试或使用本地数据。'+str(err)[:120]),502
    if isinstance(err,(ValueError,KeyError,TypeError,zipfile.BadZipFile,OSError)):return jsonify(error=str(err)[:240]),400
    import traceback;traceback.print_exc();return jsonify(error='计算失败，请检查命令行的错误信息。'),500
@app.get('/')
def index():return send_from_directory(ROOT/'static','index.html')
@app.get('/regions')
def regions():return send_from_directory(D,'cn.json')
@app.get('/api/status')
def get_status():return status()
@app.post('/api/orbit/<k>')
def update(k):
    station(k);file=request.files.get('file');raw=file.read(16_000_001) if file else None
    if raw and len(raw)>16_000_000:raise ValueError('OEM 文件过大。')
    with guard:
        try:store.put(k,raw)
        except Exception as exc:
            if raw is not None:raise
            store.checks[k]={'checked':int(time.time()),'result':'failed'};return status()
        if k in store.entries:merge(store.entries[k])
        return status()
@app.post('/api/notice/<k>')
def notice(k):
    station(k);data=request.get_json()
    with guard:
        if 'remove' in data:
            idx=int(number(data['remove'],0,len(notes[k])-1));notes[k].pop(idx)
        else:
            src=str(data.get('memo','')).strip()[:360]
            if not src:raise ValueError('请写明公告来源、事件和可用的调相参数。')
            state=data.get('state');event=number(data['time'],946684800,4102444800)
            if state not in ['included','uncertain','executed']:raise ValueError('公告状态不正确。')
            o=store.entries[k]
            if state=='executed' and event>time.time():raise ValueError('未来的机动不能标记为已执行。')
            notes[k].append(dict(time=event,memo=src,state=state,version=o.id));notes[k].sort(key=lambda x:x['time'])
        persist(history,notes);return status()
install_dem(app,land,guard,status)

def parse_burn(data,k,o):
    config=data.get('burn')
    if not config or config.get('station')!=k:return None
    t=number(config['time'],o.start,o.end);dv=number(config['dv'],-10,10)
    if dv==0:raise ValueError('请提供非零的顺轨速度增量。')
    if any(v['t']-600<=t<=v['end']+600 for v in o.estimate) or any(abs(t-v['time'])<600 for v in notes[k] if v['state']!='uncertain'):raise ValueError('假设机动与已有事件重合，已阻止重复加算。')
    return (t,dv)

def safe_end(o):
    return min([o.end,EOP_END]+[i['time'] for i in notes[o.key] if (i['state']=='uncertain' or i['version']!=o.id) and i['time']>=o.start])

@app.post('/api/search')
def run_search():
    data=request.get_json();a=number(data['from'],946684800,4102444800);b=number(data['to'],a+30,a+16*86400);height=number(data.get('minAlt',0),0,89)
    stations=list(dict.fromkeys(station(k) for k in data.get('stations',['CSS','ISS'])));targets=[k for k in RAD if k in data.get('targets',['sun','moon'])]
    if not stations or not targets:raise ValueError('请至少选择一个空间站和一个天体。')
    warnings=[];events=[];coverage=[]
    with guard:
        ep=None
        for k in stations:
            if k not in store.entries:warnings.append(k+' 缺少星历，请同步或导入。');continue
            o=store.entries[k];start=max(o.start,a);end=min(safe_end(o),b)
            if start>=end:warnings.append(k+' 时段没有可用星历，或被待核实调相公告截断。');continue
            if start>a+1 or end<b-1:warnings.append(k+' 已按 OEM、地球定向参数或公告的可用窗口截取，未外推。')
            if o.gaps:warnings.append(k+' OEM 存在时序空洞，断档已剔除。')
            coverage.append(dict(station=k,start=start,end=end,version=o.id));burn=parse_burn(data,k,o)
            if ep is None:ep=region_sky(a,b)
            for target in targets:events.extend(search(o,ep,target,start,end,burn,land,border,height))
        return dict(events=sorted(events,key=lambda e:e['start']),coverage=coverage,warnings=warnings,demVersion=land.version)

@app.post('/api/site')
def site():
    data=request.get_json();k=station(data['station']);body=data['body'];o=store.entries[k]
    if data.get('version')!=o.id or data.get('demVersion')!=land.version:raise ValueError('轨道或高程已更新，请重新搜索。')
    if body not in RAD:raise ValueError('目标不正确。')
    lat=number(data['lat'],0,57);lon=number(data['lon'],68,143);start=number(data['start'],o.start-.001,o.end);end=number(data['end'],start,min(start+3600,o.end+.001));burn=parse_burn(data,k,o)
    if end>safe_end(o):raise ValueError('星历窗口已改变，请重新搜索。')
    radius=int(number(data.get('radius',45),5,90));use=data.get('ridge',False);auto=data.get('auto',False);wide=data.get('wide',False)
    obs=number(data.get('camera',1.6),0,500);manual=data.get('height');ep=region_sky(start-80,end+80)
    def compute(extra):
        raw,quality=land.probe(lat,lon,extra);h=float(raw) if manual is None else number(manual,-500,9100)
        ans=detail(o,ep,body,start,end,lat,lon,h+obs+float(land.undulation(lat,lon)),burn)
        if ans['time']>safe_end(o):raise ValueError('机位时刻超出可用预报窗口。')
        ans.update(elevation=h,camera=obs,quality=('手动海拔' if manual is not None else quality),sim=bool(burn and burn[0]<=ans['time']))
        return ans
    extra,errors=land.nearby(lat,lon);ans=compute(extra)
    if use:
        extra,errors=land.nearby(lat,lon,radius,auto,None if wide else ans['az']);ans=compute(extra)
        ans['horizon']=land.horizon(lat,lon,ans['elevation']+obs,ans['az'],ans['alt'],ans['diameter'],extra,radius,wide);ans['missing']=errors
    if data.get('demVersion')!=land.version:raise ValueError('高程已更改，请重新计算。')
    return ans

FIELDS=['cloud_cover','visibility','relative_humidity_2m','wind_speed_10m','precipitation_probability']
@functools.lru_cache(maxsize=80)
def meteo(coords,epoch,key):
    hour=round(epoch/3600)*3600;day=dt.datetime.fromtimestamp(hour,dt.timezone.utc).date().isoformat()
    params=dict(latitude=','.join(f'{p[0]:.4f}' for p in coords),longitude=','.join(f'{p[1]:.4f}' for p in coords),start_date=day,end_date=day,timezone='GMT',hourly=','.join(FIELDS),timeformat='unixtime',wind_speed_unit='ms')
    r=requests.get('https://api.open-meteo.com/v1/forecast',params=params,timeout=(5,14));r.raise_for_status();raw=r.json();out=[]
    for pt,entry in zip(coords,raw if isinstance(raw,list) else [raw]):
        h=entry['hourly'];i=h['time'].index(hour);v=[h.get(k,[None]*24)[i] for k in FIELDS];cloud,vis,rh,wind,rain=v
        if cloud is None:continue
        parts=[(.50,1-cloud/100)]
        if vis is not None:parts.append((.2,min(vis/30000,1)))
        if rh is not None:parts.append((.10,max(0,min(1,(100-rh)/45))))
        if wind is not None:parts.append((.1,max(0,1-wind/12)))
        if rain is not None:parts.append((.1,1-rain/100))
        score=round(100*sum(w*x for w,x in parts)/sum(w for w,x in parts))
        out.append(dict(lat=pt[0],lon=pt[1],score=score,cloud=cloud,vis=vis,rh=rh,wind=wind,rain=rain))
    if not out:raise ValueError('该时段没有有效的气象格点。')
    return dict(hour=hour,points=out)
@app.post('/api/weather')
def weather():
    d=request.get_json();epoch=number(d['epoch'],time.time()-3600,time.time()+16*86400)
    coords=tuple((number(y,0,57),number(x,68,143)) for y,x in d['points'][:49]);return meteo(coords,round(epoch/3600)*3600,int(time.time()/1800))

from comparison import install_comparison
install_comparison(app,land,store,guard,safe_end)
from roads import install_roads
install_roads(app)
from report import install_reports
# Display backdrop is wider than the elevation grid. It does not change the DEM used for computation.
install_reports(app,[[-31.952162238024968,22.5],[74.01954331150226,180.]])

if __name__=='__main__':
    port=int(os.getenv('LINGYING_PORT','18793'));host='127.0.0.1'
    for p in range(port,port+10):
        try:server=make_server(host,p,app,threaded=True);break
        except (OSError,SystemExit):continue
    else:raise SystemExit('端口被占用，请关闭重复运行的窗口。')
    url=f'http://{host}:{p}/';print('\n凌影 v2.3 · 空间站凌日月工具箱  '+url+'\n请保留此窗口。退出按 Ctrl+C。',flush=True)
    if '--no-browser' not in sys.argv:threading.Timer(.5,lambda:webbrowser.open(url)).start()
    server.serve_forever()
