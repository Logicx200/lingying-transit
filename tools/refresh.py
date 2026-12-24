"""Build a self-contained offline snapshot for Pages. No credentials needed, no desktop caches."""
from pathlib import Path
import argparse, concurrent.futures, datetime as dt, gzip, hashlib, json, os, shutil, sys, time, tempfile
import numpy as np
from astropy.utils import iers
from astropy.time import Time
from astropy.coordinates import get_body
from astropy import units as u
from astropy_iers_data import IERS_A_FILE
import erfa
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'desktop'))
from orbits import Orbit, fetch
from iss import latest
import elements
checks={}
D = root / 'docs' / 'data'

def install(p, b):
    tmp = p.with_suffix('.part');tmp.write_bytes(b);os.replace(tmp, p)

def update(k):
    path = D / (k+'.oem.gz');current=Orbit(k,gzip.decompress(path.read_bytes()),'站点快照')
    previous=root/'.last-oem'/path.name
    if previous.exists():
        try:
            cached=Orbit(k,gzip.decompress(previous.read_bytes()),'已验证的上次构建')
            if cached.created>=current.created:
                install(path,previous.read_bytes());current=cached
        except (ValueError, OSError):print('::warning::Ignoring invalid cached OEM')
    for retry in range(2):
        try:
            if k=='ISS':raw,diag=latest()
            else:raw,diag=fetch(k),{}
            new=Orbit(k,raw,'官方 OEM');
            if new.created<current.created or new.end<time.time() or new.end-new.start>21*86400:raise ValueError('Invalid/older OEM window')
            if new.id!=current.id:install(path,gzip.compress(raw,mtime=0))
            checks[k]={**diag,'checked':int(time.time()),'result':'updated' if new.id!=current.id else 'same','published':new.created}
            print(k,'OEM',new.id,'stop',dt.datetime.fromtimestamp(new.end,dt.timezone.utc));return True
        except Exception as ex:print('::warning::',k,type(ex).__name__,'unavailable; retaining validated snapshot');time.sleep(1)
    checks[k]={'checked':int(time.time()),'result':'failed'}
    return False

def build(kernel, eop_file):
    iers.conf.auto_download=False;iers.conf.auto_max_age=None
    eos=iers.IERS_A.open(str(eop_file));iers.earth_orientation_table.set(eos)
    end_eop=float((eos['MJD'][-1].value-40587)*86400)
    now=int(time.time());start=now//86400*86400-8*86400;end=min(start+30*86400,end_eop)
    if end<now+14*86400:raise ValueError('Please update astropy-iers-data before building.')
    step=600;dates=np.arange(start-5*step,end+6*step,step,dtype=float);t=Time(dates,format='unix',scale='utc');tt=t.tt;ut=t.ut1;xp,yp=eos.pm_xy(t)
    rotation=erfa.c2t06a(tt.jd1,tt.jd2,ut.jd1,ut.jd2,xp.to_value(u.rad),yp.to_value(u.rad))
    from frame_data import build_frames
    build_frames(start,end,eos,D)
    chunks=[rotation.reshape(-1,9)]
    for name in ['sun','moon']:
        v=get_body(name,t,ephemeris=str(kernel)).cartesian.xyz.to_value(u.km).T
        chunks.append(np.einsum('ijk,ik->ij',rotation,v))
    array=np.column_stack(chunks).astype('<f8');assert np.isfinite(array).all()
    blob=gzip.compress(array.tobytes(),compresslevel=6,mtime=0);install(D/'sky.bin.gz',blob)
    v={'from':int(start),'to':int(end),'step':step,'origin':int(dates[0]),'eop':end_eop,'built':now,'kernel':'JPL DE421','checks':checks,'hash':hashlib.sha256(blob).hexdigest()}
    install(D/'sky.json',json.dumps(v).encode());print('sky',v)

def main():
    p=argparse.ArgumentParser();p.add_argument('--kernel');p.add_argument('--eop');p.add_argument('--skip-oem',action='store_true');args=p.parse_args()
    if not args.skip_oem:
        with concurrent.futures.ThreadPoolExecutor(3) as ex:
            tlejob=ex.submit(elements.build,root)
            results=list(ex.map(update,('ISS','CSS')))
            tlejob.result()
    if args.kernel:kernel=Path(args.kernel)
    else:
        import skyfield_data
        kernel=Path(skyfield_data.get_skyfield_data_path())/'de421.bsp'
    build(kernel,Path(args.eop or IERS_A_FILE))
    terrain=(D/'elevation.bin.gz').read_bytes()
    for i in range(8):install(D/f'elevation.{i}.bin',terrain[i*len(terrain)//8:(i+1)*len(terrain)//8])
if __name__=='__main__':main()
