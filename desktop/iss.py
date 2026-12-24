"""Compare both permanent NASA TOPO endpoints. Never relabel an old OEM as new."""
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
import re, requests, time
from orbits import URL, Orbit, utc
TXT=URL['ISS'];XML=TXT[:-3]+'xml'

def download(url,header=False):
    h={'Cache-Control':'no-cache','Pragma':'no-cache','User-Agent':'LingyingTransit/2.2'}
    if header:h['Range']='bytes=0-4095'
    with requests.get(url,headers=h,stream=True,timeout=(6,18)) as resp:
        resp.raise_for_status()
        if header:return next(resp.iter_content(4096))
        raw=bytearray()
        for chunk in resp.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>16000000:raise ValueError('OEM 体积异常')
        return bytes(raw)

def convert_xml(b):
    if b'<!DOCTYPE' in b.upper() or b'<!ENTITY' in b.upper():raise ValueError('不接受 DTD')
    root=ET.fromstring(b)
    for el in root.iter():el.tag=el.tag.split('}')[-1]
    header=root.find('.//header');lines=['CCSDS_OEM_VERS = 2.0','CREATION_DATE = '+header.findtext('CREATION_DATE'),'ORIGINATOR = NASA/JSC']
    for seg in root.iter('segment'):
        lines.append('META_START')
        for el in seg.find('metadata'):
            if el.tag in ('OBJECT_NAME','OBJECT_ID','CENTER_NAME','REF_FRAME','TIME_SYSTEM','START_TIME','STOP_TIME'):lines.append(el.tag+' = '+el.text.strip())
        lines.append('META_STOP')
        for el in seg.find('data'):
            if el.tag=='COMMENT':lines.extend('COMMENT '+s for s in (el.text or '').splitlines())
            if el.tag=='stateVector':
                values=[]
                for key in ['EPOCH','X','Y','Z','X_DOT','Y_DOT','Z_DOT']:
                    node=el.find(key);v=node.text.strip();unit=node.get('units','').lower()
                    if unit in ('m','m/s'):v=str(float(v)/1000.)
                    values.append(v)
                lines.append(' '.join(values))
    return ('\n'.join(lines)+'\n').encode('utf8')

def validate(raw):
    item=Orbit('ISS',raw,'NASA');end=re.findall(rb'(?m)^\s*STOP_TIME\s*=\s*(\S+)',raw)
    if not end or abs(utc(end[-1].decode())-item.end)>.5 or item.gaps or item.end<=item.start or item.created>time.time()+21600:raise ValueError('ISS OEM 不完整或时间异常')
    return item

def latest():
    diag={'sources':{},'checked':int(time.time())};raw=None;txt=None;xml=None
    with ThreadPoolExecutor(2) as ex:
        a=ex.submit(download,TXT);b=ex.submit(download,XML,True)
        try:
            data=a.result();txt=validate(data);raw=data;diag['sources']['TXT']=txt.created
        except Exception as why:diag['sources']['TXT']=None
        try:
            m=re.search(rb'<CREATION_DATE>([^<]+)</CREATION_DATE>',b.result());xml=utc(m[1].decode());diag['sources']['XML']=xml
        except Exception:diag['sources']['XML']=None
    if not txt or (xml and xml>txt.created+.001):
        try:
            alt=convert_xml(download(XML));new=validate(alt)
            if not txt or new.created>txt.created:raw=alt;diag['format']='XML'
        except Exception:diag['xmlFailed']=True
    if raw is None:raise ValueError('未能取得并验证 NASA ISS OEM，保留现有星历。')
    diag.setdefault('format','TXT');diag['partial']=bool(diag.get('xmlFailed') or any(x is None for x in diag['sources'].values()))
    diag['checked']=int(time.time());return raw,diag
