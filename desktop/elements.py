"""CSS/ISS two-line elements, independent of OEM. A single group request for both stations."""
import calendar, datetime as dt, hashlib, json, math, os, threading, time
from pathlib import Path
import requests

SOURCE='https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle'
IDS={'ISS':'25544','CSS':'48274'}
CHECK_GAP=7200
MAX_SPAN=7*86400
lock=threading.RLock()

def checksum(line):
    return len(line)==69 and line.isascii() and line[-1].isdigit() and sum(int(c) if c.isdigit() else int(c=='-') for c in line[:68])%10==int(line[-1])

def validate(a,b):
    if not (a.startswith('1 ') and b.startswith('2 ') and a[2:7]==b[2:7] and a[2:7] in IDS.values()):raise ValueError('需要同一目标的 ISS 25544 或 CSS 48274 两行根数。')
    if not (checksum(a) and checksum(b)):raise ValueError('TLE 校验位或 69 列格式错误，请保留行内空格。')
    yy=int(a[18:20]);year=yy+(2000 if yy<57 else 1900);day=float(a[20:32]);k='ISS' if a[2:7]=='25544' else 'CSS'
    if not 1<=day<366+calendar.isleap(year):raise ValueError('TLE 历元无效。')
    epoch=dt.datetime(year,1,1,tzinfo=dt.timezone.utc).timestamp()+(day-1)*86400
    if not (abs(float(b[8:16])-(51.64 if k=='ISS' else 41.47))<2 and 13<float(b[52:63])<17 and 0<=float('0.'+b[26:33])<.05):raise ValueError('轨道参数与所选空间站不符。')
    if not all(math.isfinite(float(v)) for v in [a[33:43],b[17:25],b[34:42],b[43:51]]):raise ValueError('非数值轨道参数。')
    return k,dict(norad=IDS[k],line1=a,line2=b,epoch=round(epoch,6),id=hashlib.sha256((a+'\n'+b).encode('ascii')).hexdigest()[:12])

def parse(text):
    lines=[s.strip() for s in text.splitlines() if s.strip()];out={}
    for a,b in zip(lines,lines[1:]):
        if a.startswith('1 ') and a[2:7] in IDS.values():
            k,v=validate(a,b)
            if k not in out or out[k]['epoch']<v['epoch']:out[k]=v
    if not out:raise ValueError('没有识别到 ISS / CSS TLE。')
    return out

def read(path):
    try:
        obj=json.loads(path.read_text(encoding='utf8'))
        for name,v in list(obj['items'].items()):
            k,t=validate(v['line1'],v['line2'])
            if k!=name:raise ValueError('TLE 文件目标错误。')
            obj['items'][k]=t
        return obj
    except (ValueError,KeyError,OSError,TypeError):return {'items':{},'checked':0,'result':'missing'}

def save(path,obj):
    path.parent.mkdir(exist_ok=True,parents=True);tmp=path.with_suffix('.partial');tmp.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')),encoding='utf8');os.replace(tmp,path)

def newest(*paths):
    objects=[read(p) for p in paths];out=max(objects,key=lambda obj:obj.get('checked',0)).copy();out['items']={}
    for obj in objects:
        for k,v in obj['items'].items():
            if v['epoch']>out['items'].get(k,{}).get('epoch',0):out['items'][k]=v
    return out

def merge(obj,text,now):
    found=parse(text);items=obj['items'].copy();updated=[];older=[]
    for k,v in found.items():
        if v['epoch']>now+6*3600:raise ValueError('上游历元异常。')
        old=items.get(k)
        if old and v['epoch']<=old['epoch']:
            if v['epoch']<old['epoch']:older.append(k)
            continue
        items[k]=v;updated.append(k)
    return dict(items=items,checked=now,success=now,result='updated' if updated else ('older' if older else 'same'),updated=updated,older=older,missing=[k for k in IDS if k not in found])

def refresh(obj,manual=False):
    now=int(time.time())
    if now-obj.get('checked',0)<CHECK_GAP:return obj
    if obj.get('http') and not manual:return obj
    try:
        response=requests.get(SOURCE,headers={'User-Agent':'LingyingTransit/2.3 (github.com/Logicx200/lingying-transit)'},allow_redirects=False,timeout=(5,12))
        if response.status_code!=200:
            return {**obj,'result':'failed','checked':now,'http':response.status_code,'error':'CelesTrak HTTP '+str(response.status_code)+'，已暂停自动请求。'}
        if len(response.content)>1000000:raise ValueError('数据大小异常')
        return merge(obj,response.content.decode('ascii'),now)
    except (ValueError,requests.RequestException,OverflowError) as exc:
        return {**obj,'result':'failed','checked':now,'error':'未能获取或校验新 TLE，保留上次版本。'}

def build(root):
    out=root/'docs'/'data'/'tle.json';previous=root/'.last-oem'/'tle.json';prior=newest(out,previous);data=refresh(prior,manual=os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch')
    if data['result']=='failed':print('::warning::',data.get('error','TLE unavailable'))
    print('CelesTrak:',data['result'],[(k,i['id'],i['epoch']) for k,i in data['items'].items()]);save(out,data)
