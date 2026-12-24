"""Slow rotation TEME -> GCRS at hourly UTC knots for the browser's SGP4 output."""
import json, os
import numpy as np
import erfa
from astropy.time import Time
from astropy import units as u

def build_frames(start,end,eos,folder):
    origin=int(start-3*3600)
    t=Time(np.arange(origin,end+4*3600,3600),format='unix',scale='utc')
    ut=t.ut1;tt=t.tt;xp,yp=eos.pm_xy(t);x=xp.to_value(u.rad);y=yp.to_value(u.rad)
    g=erfa.c2t06a(tt.jd1,tt.jd2,ut.jd1,ut.jd2,x,y)
    teme=erfa.c2tcio(np.broadcast_to(np.eye(3),t.shape+(3,3)),erfa.gmst82(ut.jd1,ut.jd2),erfa.pom00(x,y,np.zeros(t.shape)))
    a=g.swapaxes(-1,-2)@teme
    if not np.isfinite(a).all() or not np.allclose(np.linalg.det(a),1,atol=1.e-11):raise ValueError('Invalid TEME conversion')
    f=folder/'teme.json';tmp=folder/'teme.part';tmp.write_text(json.dumps(dict(origin=origin,rows=a.reshape(-1,9).round(15).tolist()),separators=(',',':')),encoding='ascii');os.replace(tmp,f)
