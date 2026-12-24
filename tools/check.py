"""Local and CI validation of the static site tree."""
from pathlib import Path
import re, gzip, json, hashlib, sys
root=Path(__file__).resolve().parents[1];web=root/'docs';D=web/'data'
sys.path.insert(0,str(root/'desktop'))
from orbits import Orbit
import elements
for f in re.findall(r'(?:href|src)="[.]/([^"]+)"',(web/'index.html').read_text(encoding='utf8')):
    assert (web/f.split('?')[0]).is_file(),f
for f in (web/'static').glob('*.js'):
    if f.name not in ['libs.js','leaflet.js']:
        code=f.read_text(encoding='utf8');assert '/api/' not in code and '127.0.0.1' not in code,f
for name in ['CSS','ISS']:
    info=Orbit(name,gzip.decompress((D/(name+'.oem.gz')).read_bytes()),'validated').info();print(name,info['id'],info['count'],info['start'],info['end'])
meta=json.loads((D/'sky.json').read_text());raw=(D/'sky.bin.gz').read_bytes();assert hashlib.sha256(raw).hexdigest()==meta['hash'];assert len(gzip.decompress(raw))%120==0
assert len(gzip.decompress((D/'elevation.bin.gz').read_bytes()))==(1728*1664+248*320)*2
assert all(f.suffix not in ['.user','.log','.pyc','.env','.key'] for f in web.rglob('*'))
basis=json.loads((D/'teme.json').read_text()); assert basis['origin']<=meta['from']-3600 and basis['origin']+3600*(len(basis['rows'])-1)>=meta['to']+3600
assert all(len(r)==9 for r in basis['rows'])
assert set(elements.read(D/'tle.json')['items'])==set(elements.IDS)
for name in ('compare-math.js','compare.js','compare.css'):
    assert (web/'static'/name).read_bytes()==(root/'desktop'/'static'/name).read_bytes()
print('OK: static references, OEM, TLEs, frame conversion, sky table and terrain')
