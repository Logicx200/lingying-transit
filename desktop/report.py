"""Lingying 2.0: offline, resolution-independent plotting for the local report window."""
from pathlib import Path
import datetime as dt, functools, io, json, math, os, re, threading, uuid
from PIL import Image, ImageDraw, ImageFont
from flask import request, Response, jsonify
import numpy as np
from scipy.ndimage import map_coordinates
from roads import paper_roads
from shapely.geometry import LineString, Polygon, box as clipbox
from shapely import get_parts
ROOT=Path(__file__).resolve().parent
STATIC=ROOT/'static'; DATA=ROOT/'data'; LOCK=threading.Lock()
NAVY='#143451';INK='#153550';BLUE='#205eb4';ORANGE='#c65b0c';PLUM='#923f94';GREEN='#11794d';BROWN='#8e5727';RED='#bd3930';SUB='#536e84';GRID='#d6e2ea';WHITE='#ffffff';GOLD='#ee9829'
WIDTH=2080;HEIGHT=1338;TOP=126;BOTTOM=1254
KIND={'map':'凌越带分布图','disk':'盘面凌越轨迹图','along':'沿线高度与光照','ridge':'山脊线与遮挡','weather':'气象观测指数'}
STATIONS={'ISS':'国际空间站 ISS','CSS':'天宫 CSS'}; OBJECT={'moon':'凌月','sun':'凌日'};LIGHT=['本影','半影','受光']
TZ=dt.timezone(dt.timedelta(hours=8));FONTS=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'

def timefmt(t,fmt='%m-%d %H:%M:%S',ms=False):
    d=dt.datetime.fromtimestamp(round(float(t)*1000)/1000,TZ)
    return d.strftime(fmt)+(f'.{d.microsecond//1000:03}' if ms else '')

def number(x,m=-1e12,n=1e12):
    f=float(x)
    if not m<=f<=n:raise ValueError('图件数据超出范围。')
    return f

def chosen_color(e):return PLUM if e.get('sim') else BLUE if e['body']=='moon' else ORANGE

def alpha(hexcode,a):return tuple(bytes.fromhex(hexcode[1:]))+(a,)

def clean(s,size=64):return re.sub(r'[\x00-\x1f]',' ',str(s)).strip()[:size]

@functools.lru_cache(maxsize=110)
def font(n,bold=False):
    options=[FONTS/('msyhbd.ttc' if bold else 'msyh.ttc'), FONTS/'simhei.ttf',Path('/System/Library/Fonts/PingFang.ttc'),Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')]
    for p in options:
        if p.is_file():return ImageFont.truetype(str(p),n)
    raise ValueError('未找到中文字体，请使用系统微软雅黑或 Noto Sans CJK。')

@functools.lru_cache(maxsize=1)
def base_image():
    im=Image.open(STATIC/'regional.jpg');im.load();return im
@functools.lru_cache(maxsize=1)
def map_content():
    b=json.loads((DATA/'cn.json').read_text(encoding='utf8'));places=[];rings=[]
    for f in b['features']:
        name=f['properties']['name'];point=f['properties'].get('center')
        if name and point:places.append((re.sub('壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区|省|市','',name),*point[::-1],0))
        g=f['geometry'];polys=g['coordinates'] if g['type']=='MultiPolygon' else [g['coordinates']]
        for poly in polys:
            for ring in poly:
                r=np.asarray(ring,float);x=r[:,0];y=r[:,1];rings.append((x.min(),x.max(),y.min(),y.max(),r))
    towns=json.loads((STATIC/'towns.json').read_text(encoding='utf8'))
    return rings,places,towns

def merc(y):return np.degrees(np.arcsinh(np.tan(np.radians(np.clip(y,-85,85)))))
def inv(y):return np.degrees(np.arctan(np.sinh(np.radians(y))))
def nice(v):
    f=10**math.floor(math.log10(max(1e-10,v)))
    return next((s*f for s in (1,2,2.5,5,10) if s*f>=v),10*f)
def stops(l,r,step):return np.arange(math.ceil(l/step),math.floor(r/step)+1)*step

def rgb_score(s):
    return '#'+''.join(f'{round(np.interp(s,[0,50,100],x)):02x}' for x in ((211,242,26),(64,177,162),(71,59,112)))

class Page:
    # All coordinates are expressed in the same 2080 x 1338 artboard.
    def __init__(self,payload,bounds):
        self.q=q=payload;self.kind=q['kind'];self.bounds=bounds;self.title=clean(q.get('title',''),42) or KIND[self.kind]
        self.scale=2;self.width=int(q.get('width',2080));self.width=self.width if self.width in (2080,3120,4160) else 2080
        self.im=Image.new('RGB',(WIDTH*2,HEIGHT*2),WHITE);self.g=ImageDraw.Draw(self.im,'RGBA');self.e=q.get('event') or {};self.d=q.get('detail') or {};self.occupied=[]
    def pt(self,p):return tuple(round(i*2) for i in p)
    def rect(self,box,c,outline=None,w=1):self.g.rectangle(self.pt(box),fill=c,outline=outline,width=max(1,round(w*2)))
    def line(self,points,c,w=1):self.g.line([self.pt(p) for p in points],fill=c,width=max(1,round(w*2)),joint='curve')
    def poly(self,points,c):self.g.polygon([self.pt(p) for p in points],fill=c)
    def circ(self,x,y,r,c,stroke=None,w=1):self.g.ellipse(self.pt((x-r,y-r,x+r,y+r)),fill=c,outline=stroke,width=max(1,round(w*2)))
    def text(self,x,y,s,n=22,c=INK,b=False,align='l',maxw=0,halo=None):
        s=clean(s,200);f=font(round(n*2),b)
        if maxw and f.getlength(s)>maxw*2:
            while s and f.getlength(s+'…')>maxw*2:s=s[:-1]
            s+='…'
        self.g.text(self.pt((x,y)),s,font=f,fill=c,anchor=align+'m',stroke_width=4 if halo else 0,stroke_fill=halo)
    def dash(self,p,q,c,w=1.5):
        x,y=p;u,v=q;length=max(math.hypot(x-u,y-v),.1);n=math.ceil(length/17)
        for i in range(n):self.line([[x+(u-x)*f/n,y+(v-y)*f/n] for f in (i,i+.54)],c,w)
    def arrow(self,p,q,c,r=12):
        x,y=q;a=math.atan2(y-p[1],x-p[0]);self.poly([[x,y]]+[[x-r*math.cos(a+i*.46),y-r*math.sin(a+i*.46)] for i in [-1,1]],c)
    def header(self,sub,topright,lowright=''):
        self.rect((0,0,WIDTH,TOP),NAVY);self.rect((36,26,42,101),'#62b5e2');self.text(62,45,self.title,36,WHITE,True,maxw=1250);self.text(62,91,sub,21,'#c8dfef',maxw=1330)
        self.text(2040,44,topright,24,WHITE,True,'r',690);self.text(2040,89,lowright or '凌影  v2.3    /    空间站凌日月工具箱',20,'#c8dfef',False,'r',640)
    def footer(self,keys,right):
        self.rect((0,BOTTOM,WIDTH,HEIGHT),'#f2f6fa');self.line([(0,BOTTOM),(WIDTH,BOTTOM)],'#c5d5e1',1);x=40
        for label,col in keys:
            self.circ(x+7,1295,7,col);self.text(x+26,1294,label,21,col,True);x+=font(42,True).getlength(label)/2+70
        self.text(2040,1294,right,19,SUB,False,'r',2020-x)
    def space(self,x,y,w,h):
        if x<12 or y<TOP+10 or x+w>2068 or y+h>BOTTOM-10:return False
        if any(x<r+7 and x+w>l-7 and y<b+6 and y+h>t-6 for l,t,r,b in self.occupied):return False
        self.occupied.append((x,y,x+w,y+h));return True
    def label(self,x,y,s,col,filled=True):
        w=font(40,True).getlength(s)/2+24
        for dx,dy in [(28,-66),(28,30),(-w-28,-66),(-w-28,30),(-w/2,-95),(-w/2,60)]:
            a=x+dx;b=y+dy
            if not self.space(a,b,w,36):continue
            self.line([(x,y),(max(a,min(x,a+w)),b+(36 if dy<0 else 0))],col,1.4);self.circ(x,y,5,col,WHITE,1.2)
            self.rect((a,b,a+w,b+36),col if filled else WHITE,col,1.5);self.text(a+w/2,b+17,s,20,WHITE if filled else col,True,'m');return True
        return False
    def title_event(self,suffix):
        e=self.e;sim='模拟 · ' if e.get('sim') else '';w=f"{sim}{STATIONS[e['station']]}  /  {OBJECT[e['body']]}"
        self.header(suffix,w,f"{timefmt(e['start'],'%Y-%m-%d')}    北京时间  UTC+8    /    凌影  v2.3")
    def info(self,rows,y=230,step=78):
        for i,(label,value) in enumerate(rows):
            yy=y+i*step;self.text(1310,yy,label,21,SUB);self.text(1998,yy,value,24,INK,True,'r',460);self.line([(1310,yy+step*.49),(1998,yy+step*.49)],GRID)
    def description(self):
        e=self.e;d=self.d
        return f"机位  {d['site'][0]:.5f}°N,  {d['site'][1]:.5f}°E     /     海拔 {d['elevation']:.1f} m    +    相机 {d['camera']:.1f} m     /     {d['quality']}"
    def coords(self):
        e=self.e;d=self.d
        return f"OEM {clean(e['version'],16)}   ·   北京时间   ·   预报受轨道变化影响，拍摄前请更新复核"
    def chart(self):
        q=self.q;wx=q.get('weather') if self.kind=='weather' else None;events=q['items'];points=[a['path'] for a in events]
        if not 1<=len(events)<=1000 or sum(map(len,points))>360000:raise ValueError('请选择 1 至 1000 条带段。')
        arrays=[np.asarray(p,float) for p in points]
        for a in arrays:
            if a.ndim!=2 or a.shape[0]<2 or a.shape[1]<7 or not np.isfinite(a).all() or (np.abs(a[:,[0,1,3,4,5,6]])>180).any():raise ValueError('地图几何数据不正确。')
        auto=q.get('extent')!='view';pad=1.14 if auto else 1.;begin=min(e['start'] for e in events);end=max(e['end'] for e in events)
        if not auto:
            south,west,north,east=map(float,q['view']);south=max(-84,south);north=min(84,north)
        elif wx:
            ax=[p['lon'] for p in wx['points']];ay=[p['lat'] for p in wx['points']];dd=.058 if wx['grid'] else 0;south,north=min(ay)-dd,max(ay)+dd;west,east=min(ax)-dd,max(ax)+dd
        else:
            all_xy=np.concatenate(arrays);south,north=all_xy[:,[0,3,5]].min(),all_xy[:,[0,3,5]].max();west,east=all_xy[:,[1,4,6]].min(),all_xy[:,[1,4,6]].max()
        yy0,yy1=merc(south),merc(north);cx=(east+west)*.5;cy=(yy0+yy1)*.5
        k=min(WIDTH/max(.0008,east-west),(BOTTOM-TOP)/max(.0008,yy1-yy0))/pad
        left=cx-WIDTH/(2*k);right=cx+WIDTH/(2*k);up=cy+(BOTTOM-TOP)/(2*k);down=cy-(BOTTOM-TOP)/(2*k)
        def px(x):return (x-left)*k
        def py(y):return TOP+(up-merc(y))*k
        def xy(y,x):return px(x),py(y)
        def project(a,j=0):return np.column_stack((px(a[:,j+1]),py(a[:,j])))
        def visible(x,y):return 0<=x<=WIDTH and TOP<=y<BOTTOM
        bg=base_image();(sy,sx),(ny,nx)=self.bounds;my=merc(ny);mx=bg.width/(nx-sx);box=((left-sx)*mx,(my-up)*mx,(right-sx)*mx,(my-down)*mx)
        base=bg.transform((WIDTH*2,(BOTTOM-TOP)*2),Image.Transform.EXTENT,box,Image.Resampling.BILINEAR,fillcolor='#dcebf3');self.im.paste(base,(0,TOP*2));del base
        frame=clipbox(-4,TOP-4,WIDTH+4,BOTTOM+4)
        def stroke(pts,col,width):
            if np.max(np.abs(pts))<10000:self.line(pts,col,width);return
            for seg in get_parts(LineString(pts).intersection(frame)):
                if seg.geom_type=='LineString' and not seg.is_empty:self.line(seg.coords,col,width)
        def fill(points,col):
            if np.max(np.abs(points))<10000:self.poly(points,col);return
            poly=Polygon(points)
            if not poly.is_valid:poly=poly.buffer(0)
            for seg in get_parts(poly.intersection(frame)):
                if seg.geom_type=='Polygon' and not seg.is_empty:self.poly(seg.exterior.coords,col)
        rings,places,towns=map_content()
        for x0,x1,y0,y1,ring in rings:
            if x0>right or x1<left or y0>north+10 or y1<south-10:continue
            if (x1-x0)*k<1.1:continue
            stroke(np.column_stack((px(ring[:,0]),py(ring[:,1]))),'#a9bcae',1.25)
        if q.get('grid',True):
            step=nice(163/k);ns=inv(up);ss=inv(down);ystep=nice(122/k*math.cos(math.radians(inv(cy))))
            for lon in stops(left,right,step):
                x=px(lon);self.line([(x,TOP),(x,BOTTOM)],(114,155,175,85),1.1)
                if x<1980:self.text(x+7,TOP+26,f'{lon:g}°E',18,'#617e90',halo='#f7f8f1')
            for lat in stops(ss,ns,ystep):
                y=py(lat);self.line([(0,y),(WIDTH,y)],(114,155,175,85),1.1)
                if TOP+65<y<BOTTOM-18:self.text(10,y-14,f'{abs(lat):g}°'+('N' if lat>=0 else 'S'),18,'#617e90',halo='#f7f8f1')
        self.occupied.extend([(0,TOP,WIDTH,TOP+42),(10,BOTTOM-87,335,BOTTOM),(1970,TOP,WIDTH,TOP+165)])
        roads_credit=paper_roads(self,left,inv(down),right,inv(up),k,xy,stroke,fill)
        site=q.get('site');pick=q.get('focus');n=len(events);labeled=[];visible_count=0
        if wx and wx['grid']:
            for p in wx['points']:
                lat,lon=p['lat'],p['lon'];dlat=4.5/111.2;dlon=dlat/math.cos(math.radians(lat));a,b=xy(lat+dlat,lon-dlon);c,d=xy(lat-dlat,lon+dlon)
                self.rect((a,b,c,d),alpha(rgb_score(p['score']),146),WHITE,1)
        for e,a in zip(events,arrays):
            pts=project(a);col=chosen_color(e);area=np.vstack([project(a,3),project(a,5)[::-1]])
            if area[:,0].max()<0 or area[:,0].min()>WIDTH or area[:,1].max()<TOP or area[:,1].min()>BOTTOM:continue
            visible_count+=1
            if n<18 or k>100:fill(area,alpha(col,52 if n<10 else 28))
            if n<8:
                for ix in [3,5]:stroke(project(a,ix),alpha(col,148),1.35)
            if e.get('sim') and len(e.get('baseline',[]))>1:
                b=project(np.array(e['baseline'],float));
                for i in range(0,len(b)-1,8):stroke(b[i:i+5],'#657385',2)
            stroke(pts,alpha(col,242 if n<10 else 180),4 if n<10 else 2.1)
            if n<14 and not wx:
                idx=np.flatnonzero((pts[:,0]>15)&(pts[:,0]<2065)&(pts[:,1]>TOP+12)&(pts[:,1]<BOTTOM-12))
                if len(idx):
                    for frac in ([0,.5,1] if n==1 else [.5]):
                        j=idx[round((len(idx)-1)*frac)];x,y=pts[j];label=(e['station']+'  ' if n>1 or frac==.5 else '')+timefmt(a[j,2],'%m-%d %H:%M' if n>1 else '%H:%M:%S')
                        if e.get('sim'):label='模拟 '+label
                        labeled.append((x,y,label,col,frac==.5))
                    j=idx[round(.68*(len(idx)-1))]
                    if j:self.arrow(pts[j-1],pts[j],col,18)
        if wx:
            for p in wx['points']:
                x,y=xy(p['lat'],p['lon']);val=p['score'];r=24 if wx['grid'] else 17
                if not visible(x,y):continue
                if not wx['grid']:self.circ(x,y,r,rgb_score(val),WHITE,2)
                if self.space(x-r,y-r,2*r,2*r):self.text(x,y-1,str(val),24 if wx['grid'] else 17,INK,True,'m',halo=WHITE if wx['grid'] else None)
        comp=q.get('comparison') if n==1 and not wx else None
        if comp:
            for part in comp.get('series',[]):
                if len(part)<2:continue
                points=project(np.asarray(part,float));length=0.
                for f0,f1 in zip(points,points[1:]):
                    size=float(np.linalg.norm(f1-f0))
                    if not .001<size<1e8:continue
                    # Clip first when drawing close-up maps, then apply consistent 16/10 px dashes.
                    if max(abs(f0[0]),abs(f1[0]),abs(f0[1]),abs(f1[1]))>5000:
                        seg=LineString([f0,f1]).intersection(frame)
                        if seg.is_empty or seg.geom_type!='LineString':continue
                        f0,f1=np.asarray(seg.coords);size=float(np.linalg.norm(f1-f0))
                        if size<.001:continue
                    start=0.
                    while start<size:
                        pos=(length+start)%26;end=min(size,start+(16-pos if pos<16 else 26-pos));end=max(end,start+.0001)
                        if pos<16:self.line([f0+(f1-f0)*(r/size) for r in (start,end)],'#007c72',4.1)
                        start=end
                    length+=size
        if site:
            x,y=xy(site[0],site[1]);
            if visible(x,y):
                self.occupied.append((x-15,y-15,x+15,y+15));self.label(x,y,'观测机位',RED);self.circ(x,y,12,WHITE,RED,3);self.circ(x,y,5,RED)
        if pick and not wx and n==1:
            x,y=xy(pick[0],pick[1]);
            if visible(x,y) and (not site or math.dist((x,y),xy(site[0],site[1]))>26):self.label(x,y,'沿线  '+timefmt(pick[2],'%H:%M:%S'),NAVY)
        for it in labeled:
            if site and math.dist(it[:2],xy(site[0],site[1]))<65:continue
            if pick and math.dist(it[:2],xy(pick[0],pick[1]))<43:continue
            self.label(*it)
        if q.get('names',True):
            occupied_names=set();locs=places+(towns if k>46 else [])
            for label,lat,lon,minor in locs:
                if label in occupied_names:continue
                x,y=xy(lat,lon);length=20*len(label)+14
                if not self.space(x-3,y-13,length,25):continue
                occupied_names.add(label);self.circ(x,y,3.4,'#416477',WHITE,.8);self.text(x+8,y,label,18 if minor else 20,'#465e67',not minor,halo='#fcfcf7')
        # Scale refers to map centre, north is up in this projection.
        dpp=111.195*math.cos(math.radians(inv(cy)))/k;km=nice(90*dpp);length=km/dpp
        self.rect((25,BOTTOM-77,65+length,BOTTOM-13),(255,255,255,213));self.text(44+length/2,BOTTOM-55,f'{km:g} km' if km>=1 else f'{km*1000:g} m',18,NAVY,True,'m');self.line([(44,BOTTOM-39),(44,BOTTOM-28),(44+length,BOTTOM-28),(44+length,BOTTOM-39)],NAVY,2.6)
        self.text(2020,TOP+48,'N',22,NAVY,True,'m');self.poly([(2020,TOP+67),(2003,TOP+121),(2020,TOP+108),(2037,TOP+121)],NAVY)
        sim=any(e.get('sim') for e in events);sub=f"{timefmt(begin,'%Y-%m-%d  %H:%M:%S')}  —  {timefmt(end,'%Y-%m-%d  %H:%M:%S')}    /    北京时间  UTC+8"
        if n==1:sub+=f"    /    {STATIONS[events[0]['station']]}  {OBJECT[events[0]['body']]}"
        toptext=f"{n} 条带段    /    {'适配全带' if auto else '当前视域'}"
        if wx:toptext=f"{len(wx['points'])} 个格点   /   预报 {timefmt(wx['hour'],'%m-%d %H:%M')}";sub+='    /    非实测视宁度'
        if sim:toptext='含调相模拟   ·   '+toptext
        self.header(sub,toptext)
        keys=[]
        if wx:keys=[('指数 0',rgb_score(0)),('50',rgb_score(50)),('100',rgb_score(100))]
        else:
            if any(e['body']=='sun' and not e.get('sim') for e in events):keys.append(('凌日',ORANGE))
            if any(e['body']=='moon' and not e.get('sim') for e in events):keys.append(('凌月',BLUE))
            if comp:keys.append(('虚线 TLE · '+timefmt(comp['epoch']),'#007c72'))
            if sim:keys.append(('调相模拟',PLUM))
            if site:keys.append(('观测机位',RED))
        if not visible_count and not wx:self.text(1040,TOP+63,'当前视域内无所选凌越带，请调整范围后重新出图',23,RED,True,'m',halo=WHITE)
        self.footer(keys,('气象 © Open-Meteo   /   ' if wx else '')+roads_credit+'Mapzen · DataV   /   WGS84   /   规划示意，非导航地图')

    def disk(self):
        d=self.d;e=self.e;moon=d['body']=='moon';direction=-1 if self.q.get('flip') else 1
        self.title_event(self.description());self.rect((38,166,1220,1212),'#f6f9fc',GRID)
        self.rect((1254,166,2042,1212),WHITE,GRID);self.rect((1254,166,2042,241),'#eaf1f7')
        self.text(1296,201,'机位预报',28,NAVY,True);trans=d['duration'] is not None
        self.text(2000,201,'盘面相交' if trans else '未发生凌越',23,GREEN if trans else RED,True,'r')
        cx=630;cy=693;r=419;N=r*4;v=np.arange(N,dtype=np.float32);u=direction*((v+.5)*2/N-1);x,y=u[None,:],-u[:,None];z2=1-x*x-y*y;inside=z2>=0;z=np.sqrt(np.maximum(0,z2))
        if moon:
            def mul(row):return x*row[0]+y*row[1]+z*row[2]
            X,Y,Z=d['axes'];lon=np.arctan2(mul(Y),mul(X));lat=np.arcsin(np.clip(mul(Z),-1,1));tex=np.asarray(Image.open(STATIC/'moon.jpg').convert('RGB'));U=(lon/(2*np.pi)+.5)*(tex.shape[1]-1);V=(.5-lat/np.pi)*(tex.shape[0]-1)
            lit=mul(d['illumination']);brightness=np.where(lit>0,.24+.85*np.maximum(lit,0)**.35,.14)
            rgb=np.stack([(map_coordinates(tex[:,:,i],[V,U],order=1,mode='nearest')+4.)*brightness+(i==2)*4 for i in range(3)],axis=-1)
        else:
            a=.43+.57*z;rgb=np.stack([255*a**.45,204*a,92*a*a],axis=-1)
        rgb[~inside]=[246,249,252];self.im.paste(Image.fromarray(np.clip(rgb,0,255).astype('uint8')),self.pt((cx-r,cy-r)))
        self.circ(cx,cy,r,None,'#8e9dad',1.2)
        for i in range(36):
            a=math.radians(i*10);self.line([(cx+math.sin(a)*w,cy-math.cos(a)*w) for w in [r+13,r+(31 if i%3==0 else 21)]],'#708ba0',2 if i%3==0 else 1)
        self.text(cx,204,'天顶 ↑' if direction==1 else '地平 ↑',23,NAVY,True,'m');self.text(cx,1170,'地平 ↓' if direction==1 else '天顶 ↓',23,NAVY,True,'m');self.text(1170,cy,'方位角 '+('+' if direction==1 else '−'),19,SUB,True,'r');self.text(79,cy,'方位角 '+('−' if direction==1 else '+'),19,SUB,True)
        def at(xy):return (cx+direction*r*xy[0],cy-direction*r*xy[1])
        pts=[at(p) for p in d['track'] if math.hypot(*p)<1.26]
        if len(pts)>1:
            self.line(pts,WHITE,8);self.line(pts,BLUE if trans else RED,4.5);ix=int(len(pts)*.68);self.arrow(pts[ix-1],pts[ix],NAVY,24)
        else:self.text(cx,1117,'轨迹位于画幅外',24,RED,True,'m',halo=WHITE)
        self.occupied.extend([(515,168,745,238),(485,1140,775,1212),(1195,130,2045,1240)])
        if trans:
            for p,name,col in zip(d['contacts'],('入盘','出盘'),(GREEN,PLUM)):
                a,b=at(p);self.label(a,b,name,col);self.circ(a,b,10,col,WHITE,2.5)
        if d['offset']<1.24:
            a,b=at(d['mid']);self.circ(a,b,10,GOLD,WHITE,2.5)
        table=[('入盘时刻',timefmt(d['enter'],'%H:%M:%S',True) if trans else '—'),('最近时刻',timefmt(d['time'],'%H:%M:%S',True)),('出盘时刻',timefmt(d['exit'],'%H:%M:%S',True) if trans else '—'),('凌越时长',f"{d['duration']:.3f} 秒" if trans else '—'),('方位角  /  高度角',f"{d['az']:.2f}°  /  {d['alt']:.2f}°"),('目标视直径',f"{d['diameter']:.2f}′"),('盘心最近角距',f"{d['offset']*d['diameter']/2:.2f}′"),('斜距  /  参考视尺寸',f"{d['range']:.1f} km  /  {d['apparent']:.1f}″"),('空间站光照',LIGHT[d['light']]),('月面照明' if moon else '太阳高度角',f"{d.get('fraction',1)*100:.1f}%" if moon else f"{d['sunAlt']:.2f}°")]
        self.info(table,286,75);self.text(1304,1069,('正像 · 天顶向上' if direction==1 else '正像 · 旋转 180°')+('    /    '+d['horizon']['visibility'] if d.get('horizon') else '    /    未核查山脊遮挡'),21,SUB);self.text(1304,1116,'月面：NASA / GSFC / ASU · LROC，暗面提亮。' if moon else '严禁裸眼观日；须使用合格物镜前置太阳滤镜。',20,SUB if moon else RED,maxw=700);self.text(1304,1162,'质心过盘 · 毫秒显示不代表预报精度。',20,SUB)
        self.footer([('入盘',GREEN),('最近',ORANGE),('出盘',PLUM)] if trans else [('未穿盘',RED)],self.coords())

    def profile(self):
        ridge=self.kind=='ridge';d=self.d;e=self.e;path=np.asarray(e['path'],float)
        left=137;right=1994;top=255;bottom=908
        self.rect((left,top,right,bottom),'#fcfdfe','#c6d6e2')
        if ridge:
            h=d['horizon'];xs=np.array(h['angles']);ys=np.array(h['ridge']);alt=d['alt'];j=len(xs)//2;xx=xs[j];ymin=min(-1,math.floor(ys.min()-.2));ymax=max(1.5,ys.max()+.7);ymax=max(ymax,alt+1) if alt<=ymax+6 else ymax
            self.title_event(self.description());title='地形仰角 (°)';axis='真方位角 (°)    /    正北 0°，顺时针为正';col=BROWN
            cards=[('目标方位角',f"{d['az']:.2f}°"),('目标高度角',f"{alt:.2f}°"),('山脊仰角',f"{h['height']:.2f}°"),('目标方向净空',f"{h['clearance']:+.2f}°"),('最高遮挡距离',f"{h['distance']:.2f} km")]
        else:
            xs=path[:,2];ys=path[:,7];j=min(len(xs)-1,max(0,int(self.q.get('index',len(xs)//2))));xx=xs[j];ymin=0;ymax=min(90,max(5,math.ceil((ys.max()+1)/5)*5));col=BLUE;title='高度角 (°)';axis='中心线经过时刻（北京时间）';self.title_event(' → '.join(e['regions']))
            cards=[('选定时刻',timefmt(xx,'%H:%M:%S',True)),('选定高度角',f'{ys[j]:.2f}°'),('中心线时长',f'{path[j,9]:.2f} s'),('预计带宽',f'{path[j,8]:.2f} km'),('空间站光照',LIGHT[int(path[j,10])])]
        step=nice((ymax-ymin)/7);ymax=math.ceil(ymax/step)*step;ymin=math.floor(ymin/step)*step
        def x(v):return left+(v-xs[0])/(xs[-1]-xs[0])*(right-left)
        def y(v):return bottom-(v-ymin)/(ymax-ymin)*(bottom-top)
        self.text(left,201,title,24,NAVY,True);self.text(right,201,('目标时刻 '+timefmt(d['time'],'%H:%M:%S',True)) if ridge else '全段最高 '+f'{ys.max():.2f}°     /     最长约 {path[:,9].max():.2f} 秒',22,SUB,False,'r')
        for v in stops(ymin,ymax,step):
            self.line([(left,y(v)),(right,y(v))],GRID,1.5);self.text(left-20,y(v),f'{v:g}°',20,SUB,False,'r')
        for v in np.linspace(xs[0],xs[-1],9):
            self.line([(x(v),top),(x(v),bottom)],GRID,1);label=f'{v%360:.1f}°' if ridge else timefmt(v,'%H:%M:%S',xs[-1]-xs[0]<10);self.text(x(v),bottom+65,label,20,SUB,False,'m')
        pts=[(x(u),y(v)) for u,v in zip(xs,ys)];self.poly([(left,bottom),*pts,(right,bottom)],(204,162,101,110) if ridge else (85,154,221,51));self.line(pts,col,4.5);self.line([(left,top),(left,bottom),(right,bottom)],'#718da2',1.6)
        self.dash((x(xx),top),(x(xx),bottom),NAVY,2)
        if ridge:
            self.dash((left,y(0)),(right,y(0)),SUB,1.6);a=x(xx);b=y(max(ymin,min(ymax,alt)));self.circ(a,y(ys[j]),9,BROWN,WHITE,2)
            if ymin<=alt<=ymax:self.circ(a,b,13,GOLD,NAVY,2)
            else:self.arrow((a,b+(50 if alt>ymax else -50)),(a,b),ORANGE,19)
            self.text(a+23,max(top+30,min(bottom-30,b-22)),f"目标 {alt:.2f}°"+('（图外）' if not ymin<=alt<=ymax else ''),22,ORANGE,True,halo=WHITE)
            self.text(1045,1021,axis,20,SUB,False,'m');cover=h['sightCoverage'];note=f"{h['visibility']}  ·  目标方向细高程覆盖 {cover:g}%  ·  {'仅供初筛' if cover<98 else '几何估计'}，不含折射和地物";keys=[('地形与地球曲率遮挡区',BROWN),('目标',ORANGE)]
        else:
            for i in range(len(xs)-1):self.rect((x(xs[i]),bottom+13,x(xs[i+1])+1,bottom+29),[SUB,PLUM,GOLD][int(path[i,10])])
            self.circ(x(xx),y(ys[j]),10,ORANGE,WHITE,2);self.text(1045,1021,axis,20,SUB,False,'m');keys=[('高度角',BLUE),('本影',SUB),('半影',PLUM),('受光',ORANGE)];note=f"选定点  {path[j,0]:.5f}°N, {path[j,1]:.5f}°E    /    OEM {clean(e['version'],16)}    /    非单机位全程时长"
        for i,(label,value) in enumerate(cards):
            a=66+i*393;self.rect((a,1079,a+374,1200),'#f2f6fa',GRID);self.text(a+22,1113,label,19,SUB);self.text(a+22,1160,value,29,NAVY,True)
        self.footer(keys,note)
    def render(self):
        if self.kind in ('map','weather'):self.chart()
        elif self.kind=='disk':self.disk()
        else:self.profile()
        if self.width!=self.im.width:self.im=self.im.resize((self.width,round(HEIGHT*self.width/WIDTH)),Image.Resampling.LANCZOS)
        buff=io.BytesIO();self.im.save(buff,format='PNG',compress_level=3,dpi=(150,150));return buff.getvalue()

def render(payload,bounds):
    if payload.get('kind') not in KIND:raise ValueError('请选择一种图件。')
    with LOCK:return Page(payload,bounds).render()

def install_reports(app,bounds):
    @app.post('/api/picture')
    def picture():
        if (request.content_length or 0)>48*1024**2:raise ValueError('图件范围过大，请减少带段。')
        d=request.get_json();png=render(d,bounds)
        if request.args.get('save')=='1':
            # Only allow server-generated image bytes and names in the dedicated output folder.
            folder=ROOT/'成果图';folder.mkdir(exist_ok=True);stamp=dt.datetime.now(TZ).strftime('%Y%m%d_%H%M%S');name=f"凌影_{KIND[d['kind']]}_{stamp}_{uuid.uuid4().hex[:5]}.png"
            with (folder/name).open('xb') as f:f.write(png)
            return jsonify(file=str(folder/name))
        return Response(png,mimetype='image/png',headers={'Cache-Control':'no-store'})
