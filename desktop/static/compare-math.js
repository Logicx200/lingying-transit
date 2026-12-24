/* Compare along a single pass. Units: km, UTC seconds. Never equate orbital separation to path displacement. */
'use strict';
const PathDelta=(()=>{
 const rad=Math.PI/180,esq=.0066943799901413165;
 function xyz(p){let lat=p[0]*rad,lon=p[1]*rad,n=6378.137/Math.sqrt(1-esq*Math.sin(lat)**2),r=n*Math.cos(lat);return [r*Math.cos(lon),r*Math.sin(lon),n*(1-esq)*Math.sin(lat)]}
 function tangent(p){const [x,y,z]=xyz(p),a=p[0]*rad,b=p[1]*rad,c=Math.cos(b),s=Math.sin(b),l=Math.cos(a),h=Math.sin(a);return v=>{let dx=v[0]-x,dy=v[1]-y;return [-s*dx+c*dy,-h*(c*dx+s*dy)+l*(v[2]-z)]}}
 function stats(event,raw){const path=event.path,pts=raw.points,earth=pts.map(p=>p?xyz(p):null),rows=[],pad=raw.pad;
  for(let i=0;i<path.length;i++){
   const origin=path[i],t=origin[2],j=i+pad,enu=tangent(origin),direction=enu(xyz(path[Math.min(i+1,path.length-1)])),prev=enu(xyz(path[Math.max(0,i-1)]));
   const dx=direction[0]-prev[0],dy=direction[1]-prev[1],length=Math.hypot(dx,dy),side=enu(xyz(origin.slice(3,5))),other=enu(xyz(origin.slice(5,7)));
   const width=length>1e-6?Math.abs((side[0]-other[0])*dy-(side[1]-other[1])*dx)/length:0;
   const row={orbit:raw.orbit[i],same:earth[j]?Math.hypot(...enu(earth[j])):null,nearest:null,lateral:null,lag:null,width};rows.push(row);
   if(!earth[j]||length<1e-6)continue;
   // Closest interior foot on a continuous TLE segment, not the time-matched TLE point.
   // Padding both ends avoids a false cross-track offset from a truncated centerline.
   let best=Infinity,foot=null;
   for(let k=Math.max(0,j-pad);k<Math.min(j+pad,pts.length-1);k++){
    if(!earth[k]||!earth[k+1])continue;let [x,y]=enu(earth[k]),[u,v]=enu(earth[k+1]);u-=x;v-=y;let l=u*u+v*v;if(l<1e-12)continue;
    let f=-(x*u+y*v)/l;if(f<0||f>1)continue;
    const mx=x+u*f,my=y+v*f,d=Math.hypot(mx,my);if(d>best||d>300)continue;
    const a=pts[k],b=pts[k+1],dt=a[2]+(b[2]-a[2])*f-t;
    if(Math.abs(dt)>44.9)continue;best=d;foot={nearest:[a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f],lateral:d*(mx*dy-my*dx>=0?1:-1),lag:dt};
   }
   if(foot)Object.assign(row,foot)
  }
  const good=rows.filter(r=>r.nearest),sorted=good.map(r=>Math.abs(r.lateral)).sort((a,b)=>a-b),n=sorted.length;
  let worst=-1;for(let i=0;i<rows.length;i++)if(rows[i].nearest&&(worst<0||Math.abs(rows[i].lateral)>Math.abs(rows[worst].lateral)))worst=i;
  const series=[];let piece=[];for(const p of pts.slice(pad,pad+path.length)){if(p)piece.push(p.slice(0,2));else if(piece.length){series.push(piece);piece=[]}}if(piece.length)series.push(piece);
  return {rows,series,points:pts.slice(pad,pad+path.length),worst,n,median:n?(sorted[Math.floor((n-1)/2)]+sorted[Math.floor(n/2)])/2:null,max:n?sorted[n-1]:null}
 }
 return {stats}
})();
if(typeof module!=='undefined')module.exports=PathDelta;
