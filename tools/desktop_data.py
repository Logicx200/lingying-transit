"""Populate shared and redistributable assets for the optional desktop backend, without touching user data."""
from pathlib import Path
import gzip,shutil,sys,requests,skyfield_data,numpy as np
from astropy_iers_data import IERS_A_FILE
root=Path(__file__).resolve().parents[1];desk=root/'desktop';D=desk/'data';web=root/'docs';D.mkdir(exist_ok=True)
for name in ['leaflet.css','leaflet.js','moon.jpg','regional.jpg','towns.json','logo.svg']:shutil.copyfile(web/'static'/name,desk/'static'/name)
for name in ['cn.json','Leaflet-LICENSE.txt','main-roads.json.gz','tle.json']:shutil.copyfile(web/'data'/name,D/name)
for k in ('CSS','ISS'):
    if not (D/(k+'.oem')).exists():(D/(k+'.oem')).write_bytes(gzip.decompress((web/'data'/(k+'.oem.gz')).read_bytes()))
shutil.copyfile(Path(skyfield_data.get_skyfield_data_path())/'de421.bsp',D/'de421.bsp');shutil.copyfile(IERS_A_FILE,D/'finals2000A.all')
if not (D/'egm96.tif').is_file():
    r=requests.get('https://cdn.proj.org/us_nga_egm96_15.tif',timeout=90);r.raise_for_status();(D/'egm96.tif').write_bytes(r.content)
if not (D/'dem.npz').exists():
    # Same footprint as the desktop overview. Resampling does not add precision.
    from PIL import Image
    raw=gzip.decompress((web/'data'/'elevation.bin.gz').read_bytes());a=np.frombuffer(raw,dtype='<i2',count=1728*1664).reshape(1664,1728)
    h=np.asarray(Image.fromarray(a.astype('float32')).resize((6912,6656),Image.Resampling.BILINEAR),dtype='int16');np.savez_compressed(D/'dem.npz',h=h,x=88,y=39,z=7)
    print('Using the resampled browser overview (~3–5 km). Import a local DEM for site work.')
print('Ready. Run python desktop/app.py')
