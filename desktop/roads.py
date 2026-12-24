"""Reference layers: Natural Earth overview and on-demand OpenFreeMap vector tiles.
No network requests during PNG export; only local context and already viewed tiles.
"""
import collections,functools,gzip,io,json,math,os,re,threading,time,uuid
import numpy as np,requests
from pathlib import Path
from flask import request,jsonify
from orbits import D,CACHE
PATH=CACHE/'road-tiles';PATH.mkdir(exist_ok=True)
REMOTE='https://tiles.openfreemap.org/planet/latest/{}/{}/{}.pbf'
LIMIT=threading.BoundedSemaphore(5);LOCKS=[threading.Lock() for i in range(61)]
# Only decode transportation, hydrography, labelled points and selected POIs.
# MVT uses protobuf varints with command-delta geometry. Coordinates are in a 4096 unit tile.
def vint(data,pos):
    v=0
    for n in range(0,70,7):
        b=data[pos];pos+=1;v|=(b&127)<<n
        if b<128:return v,pos
    raise ValueError('损坏的矢量切片。')
def fields(data):
    p=0
    while p<len(data):
        k,p=vint(data,p);wire=k&7;k>>=3
        if wire==0:v,p=vint(data,p)
        elif wire==2:
            ln,p=vint(data,p);v=data[p:p+ln];p+=ln
        elif wire in (1,5):
            ln=8 if wire==1 else 4;v=data[p:p+ln];p+=ln
        else:raise ValueError('不支持的切片编码。')
        if p>len(data):raise ValueError('切片截断。')
        yield k,v

def seq(blob):
    i=0
    while i<len(blob):v,i=vint(blob,i);yield v

def geom(data,scale):
    x=y=p=0;line=[]
    while p<len(data):
        cmd,p=vint(data,p);op=cmd&7;n=cmd>>3
        if op==7:
            if line:line.append(line[0])
            continue
        if op not in (1,2) or n>len(data):raise ValueError('无效矢量。')
        for _ in range(n):
            if op==1 and line:yield line;line=[]
            dx,p=vint(data,p);dy,p=vint(data,p);x+=(dx>>1)^-(dx&1);y+=(dy>>1)^-(dy&1)
            line.append([x,y] if scale==1 else [round(x*scale),round(y*scale)])
    if line:yield line

RANK={'motorway':0,'trunk':1,'primary':2,'secondary':3,'tertiary':4,'minor':5,'residential':5,'unclassified':5,'living_street':5,'service':6,'track':7,'path':7,'pedestrian':7,'cycleway':7,'rail':8,'transit':8,'busway':5,'raceway':7}
# 0..7 road classes, 8 rail, 9 river, 10 road shield/name, 11 settlements, 12 local POIs, 13 water polygon
ACCEPT={'transportation','transportation_name','waterway','place','poi','water'}
POIS={'parking':'停车场','fuel':'加油站','hospital':'医院','bus_station':'客运站','station':'车站','viewpoint':'观景点','toilets':'卫生间','camp_site':'营地','charging_station':'充电站','rest_area':'服务区','motorway_junction':'出入口','alpine_hut':'山屋','hotel':'酒店','school':'学校','shelter':'避雨点'}
def value(raw):
    k,v=next(fields(raw),(0,''));return v.decode('utf8','replace') if k==1 else str(v) if isinstance(v,int) else ''

def unpack(tile,z):
    rows=[];seen=set()
    for fid,layer in fields(tile):
        if fid!=3:continue
        f0=next(fields(layer),(None,None));layer_name=f0[1].decode('ascii','ignore') if f0[0]==1 else next((v.decode('ascii','ignore') for k,v in fields(layer) if k==1),'')
        if layer_name not in ACCEPT:continue
        keys=[];vals=[];features=[];extent=4096
        for k,v in fields(layer):
            if k==2:features.append(v)
            elif k==3:keys.append(v.decode('utf8','replace'))
            elif k==4:vals.append(value(v))
            elif k==5:extent=v
        for raw in features:
            feat=dict(fields(raw));kind=feat.get(3,0);tags=iter(seq(feat.get(2,b'')));a={keys[i]:vals[j] for i,j in zip(tags,tags)}
            cl=a.get('class','');sub=a.get('subclass','');name=a.get('name:zh') or a.get('name:zh-Hans') or a.get('name') or '';ref=a.get('ref','')
            if layer_name=='transportation':
                if kind!=2 or cl not in RANK or sub in ('subway','metro'):continue
                rank=RANK[cl];name=name or ref
            elif layer_name=='transportation_name':
                if kind!=2 or cl not in RANK:continue
                rank=10;name=(ref+' '+name).strip() if ref and name!=ref else name or ref
                if not name:continue
            elif layer_name=='place':
                if kind!=1 or not name or cl in ('country','continent','state','province','ocean'):continue
                rank=11
            elif layer_name=='poi':
                if kind!=1 or (cl not in POIS and sub not in POIS):continue
                rank=12;name=name or POIS.get(sub) or POIS.get(cl)
            elif layer_name=='waterway':
                if kind!=2:continue
                rank=9
            elif layer_name=='water':
                if kind!=3 or cl=='ocean':continue
                rank=13
            name=re.sub(r'[\x00-\x1f]+',' ',name)[:38]
            for line in geom(feat.get(4,b''),4096/extent):
                if rank not in (11,12) and len(line)<2:continue
                if rank in (11,12):
                    x,y=line[0];key=(name,x,y)
                    if not 0<=x<4096 or not 0<=y<4096 or key in seen:continue
                    seen.add(key)
                rows.append([rank,name,line])
    return rows

def valid(z,x,y):return 6<=z<=14 and 0<=x<2**z and 0<=y<2**z

def tile_file(z,x,y):return PATH/f'{z}-{x}-{y}.pbf'
@functools.lru_cache(maxsize=18)
def parsed(path,mtime,z):return unpack(path.read_bytes(),z)

def get(z,x,y,online):
    if not valid(z,x,y):raise ValueError('无效图块。')
    path=tile_file(z,x,y)
    with LOCKS[hash((z,x,y))%len(LOCKS)]:
        stale=path.is_file() and time.time()-path.stat().st_mtime>14*86400
        if online and (not path.is_file() or stale):
            try:
                with LIMIT:
                    r=requests.get(REMOTE.format(z,x,y),headers={'User-Agent':'LingyingTransitAtlas/2.1 (local observation planner)'},timeout=(3.5,7));r.raise_for_status();raw=r.content
                if raw[:2]==b'\x1f\x8b':
                    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:raw=stream.read(8_000_001)
                if len(raw)>8_000_000 or (raw and raw[:1]!=b'\x1a'):raise ValueError('无效路网切片。')
                temp=path.with_suffix('.partial');temp.write_bytes(raw);os.replace(temp,path);stale=False
            except (ValueError,requests.RequestException,OSError):
                if not path.is_file():return None,False
        if not path.is_file():return None,False
        return parsed(path,path.stat().st_mtime_ns,z),stale

@functools.lru_cache(maxsize=1)
def overview_data():
    with gzip.open(D/'main-roads.json.gz','rt',encoding='utf8') as f:rows=json.load(f)
    bounds=[]
    for rank,label,pts in rows:
        y,x=zip(*pts);bounds.append([min(y),min(x),max(y),max(x),rank])
    return rows,np.array(bounds).T

def overview(bbox,major=False):
    rows,(ys,xs,yn,xe,rank)=overview_data();s,w,n,e=bbox;idx=np.flatnonzero((yn>=s)&(ys<=n)&(xe>=w)&(xs<=e)&(rank<=(0 if major else 2)))
    return [rows[i] for i in idx]

def install_roads(app):
    @app.get('/api/roads/<int:z>/<int:x>/<int:y>')
    def roads(z,x,y):
        obj,stale=get(z,x,y,request.args.get('online')=='1');return jsonify(ready=obj is not None,stale=stale,rows=obj or [])
    @app.post('/api/roads/overview')
    def broad():
        q=request.get_json();return jsonify(overview(list(map(float,q['bounds'])),bool(q.get('major'))))

# Map and export share the same tile vocabulary. Never fetch or guess imagery in the exporter.
PALETTE=['#d47d3d','#dc993d','#dfa946','#dcae61','#d2b584','#b5ada0','#b2b0a7','#aa9581','#858892','#69acd4']
def paper_roads(page,west,south,east,north,k,xy,stroke,fill):
    opts=page.q.get('roads') or {}
    if not opts.get('show'):return ''
    detailed=False;labels=[];features=[];alpha=lambda col,a:tuple(bytes.fromhex(col[1:]))+(a,)
    weights=[3.2,2.8,2.55,2.35,1.95,1.5,1.2,1.1,1.3,1.8];done=set()
    if page.q.get('extent')=='view' and k>=200:
        for item in opts.get('tiles',[])[:64]:
            z,x,y=map(int,item)
            if not valid(z,x,y) or (z,x,y) in done:continue
            n=1<<z
            done.add((z,x,y));rows,_=get(z,x,y,False)
            if rows is None:continue
            detailed=True;unit=360/n*k/4096;ty=math.degrees(math.atan(math.sinh(math.pi*(1-2*y/n))));ox,oy=xy(ty,x/n*360-180)
            for rank,name,points in rows:
                if rank==8 and not opts.get('rail'):continue
                if rank in (9,13) and not opts.get('water'):continue
                if rank==12 and not opts.get('poi'):continue
                if rank in (10,11) and not opts.get('text'):continue
                if rank in (6,7) and not opts.get('minor'):continue
                pts=np.asarray(points)*unit+[ox,oy]
                if pts[:,0].max()<0 or pts[:,0].min()>2080 or pts[:,1].min()>1254 or pts[:,1].max()<126:continue
                if rank in (10,11,12):
                    if rank==10 and np.ptp(pts,axis=0).max()<70:continue
                    labels.append((rank,name,*pts[len(pts)//2]));continue
                if rank==13:
                    if len(pts)>=3:fill(pts,(121,186,218,122))
                else:features.append((rank,pts))
    if detailed:
        for rank,pts in sorted(features,key=lambda p:-p[0]):stroke(pts,alpha(PALETTE[rank],213),weights[rank]*1.27)
        seen=set()
        for rank,name,x,y in sorted(labels,key=lambda o:0 if o[0]==11 else o[0]):
            key=(name,int(x//470),int(y//380));width=min(245,len(name)*18+10)
            if key in seen or not name or not page.space(x-width/2,y-14,width,28):continue
            seen.add(key);page.text(x,y,name,18 if rank==11 else 16,'#3a566b' if rank!=12 else '#137759',rank==11,'m',width,halo='#ffffff')
        return 'OpenFreeMap © OpenMapTiles · 数据 © OpenStreetMap  /  '
    if k>4200:return ''
    for rank,_,ll in overview([south,west,north,east],k<82):
        arr=np.asarray(ll);a,b=xy(arr[:,0],arr[:,1]);stroke(np.column_stack((a,b)),(189,148,105,122) if not rank else (158,154,141,89),1.35 if not rank else 1.)
    return '干线概览 Natural Earth  /  '
