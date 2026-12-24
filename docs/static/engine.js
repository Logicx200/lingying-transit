/* Lingying • independent browser solver. All epochs are UTC Unix seconds, distances km unless labelled. */
'use strict';
importScripts('libs.js','terrain-web.js','tle-engine.js');
const {sqrt,sin,cos,asin,acos,atan2,abs,hypot,PI,floor,max,min}=Math, D=PI/180,C=299792.458,A=6378.137,B=6356.752314245,E=1-B*B/(A*A),MU=398600.4418,R={sun:695700,moon:1737.4};
const add=(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]],sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]],mul=(a,b)=>[a[0]*b,a[1]*b,a[2]*b],dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2],norm=a=>sqrt(dot(a,a)),unit=a=>mul(a,1/max(1e-20,norm(a))),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],rot=(m,a)=>[m[0]*a[0]+m[1]*a[1]+m[2]*a[2],m[3]*a[0]+m[4]*a[1]+m[5]*a[2],m[6]*a[0]+m[7]*a[1]+m[8]*a[2]],clip=(v,a,b)=>min(b,max(a,v)),round=(v,d=3)=>Math.round(v*10**d)/10**d;
const stations={},notes={CSS:[],ISS:[]},url={CSS:'https://www.cmse.gov.cn/gfgg/zgkjzgdcs/',ISS:'https://nasa-public-data.s3.amazonaws.com/iss-coords/current/ISS_OEM/ISS.OEM_J2K_EPH.txt'};
let sky,table,regions=[],initialized=false;
async function resource(path,tries=3){
 const stable=path==='cn.json'||path.startsWith('elevation.');
 for(let attempt=0;attempt<tries;attempt++){
  try{
   const suffix=attempt?(path.includes('?')?'&':'?')+'retry='+attempt:'';
   const signal=typeof AbortSignal!=='undefined'&&AbortSignal.timeout?AbortSignal.timeout([15000,30000,70000][attempt]):undefined;
   const r=await fetch('../data/'+path+suffix,{cache:stable?'default':'no-cache',signal});
   if(!r.ok)throw Error('HTTP '+r.status);
   const data=await r.arrayBuffer();if(!data.byteLength)throw Error('empty');
   return {arrayBuffer:async()=>data,json:async()=>JSON.parse(new TextDecoder().decode(data))}
  }catch(error){if(attempt+1===tries)throw Error('未能获取 '+path.split('?')[0]+'（'+error.message+'）')}
 }
}
async function loadTerrain(){
 // Published builds also serve byte-identical chunks. Retry only the missing pieces on slow connections.
 let data;
 try{let r=await resource('elevation.bin.gz',1);data=new Uint8Array(await r.arrayBuffer())}
 catch{
  const pieces=await Promise.all(Array.from({length:8},async(_,i)=>new Uint8Array(await (await resource('elevation.'+i+'.bin')).arrayBuffer())));
  let p=0;data=new Uint8Array(pieces.reduce((s,v)=>s+v.length,0));for(const piece of pieces){data.set(piece,p);p+=piece.length}
 }
 Terrain.init(data[0]===31?Lib.gunzipSync(data):data)
}
async function unpackData(path){let a=new Uint8Array(await (await resource(path)).arrayBuffer());return a[0]===31&&a[1]===139?Lib.gunzipSync(a):a}
function time(s){if(/^\d{4}-\d{3}T/.test(s))s=new Date(Date.UTC(+s.slice(0,4),0,+s.slice(5,8))).toISOString().slice(0,10)+s.slice(8);let a=s.replace(/Z$/,'').split('.');return Date.parse(a[0]+'Z')/1000+(a[1]?Number('0.'+a[1]):0)}
async function orbit(k,raw,source){
 if(raw[0]===80&&raw[1]===75){let parts=Object.values(Lib.unzipSync(raw,{filter:i=>/\.(txt|dat|kvn|oem)$/i.test(i.name)&&i.originalSize<16000000}));raw=parts.sort((a,b)=>b.length-a.length)[0]}
 if(!raw||raw.length>16000000)throw Error('请选择 16 MB 以内的 OEM 文本或 ZIP。');
 let m={},comments=[],rows=[],cut=new Set(),cov=false;for(let s of new TextDecoder().decode(raw).split(/\r?\n/)){
  s=s.trim();if(s.startsWith('COMMENT')){comments.push(s.slice(7).trim().slice(0,500));continue}if(s==='COVARIANCE_START')cov=true;if(s==='COVARIANCE_STOP')cov=false;if(cov)continue;
  if(s==='META_START'&&rows.length)cut.add(rows.length-1);
  if(s.includes('=')){let [key,v]=s.split('=').map(x=>x.trim());m[key]=v;
   if((key==='TIME_SYSTEM'&&v!=='UTC')||(key==='CENTER_NAME'&&v.toUpperCase()!=='EARTH')||(key==='REF_FRAME'&&!['EME2000','GCRF','ICRF','J2000'].includes(v.toUpperCase())))throw Error('只支持地心 UTC J2000 系 OEM。');
   if(key==='OBJECT_ID'&&!(k==='CSS'?['CSS','48274','2021-035A','2021-035-A']:['ISS','25544','1998-067A','1998-067-A']).includes(v.toUpperCase()))throw Error('空间站与 OEM 目标不符。');continue}
  if(!/^\d/.test(s))continue;let a=s.split(/\s+/);const v=[time(a[0]),...a.slice(1,7).map(Number)];if(v.length!==7||!v.every(Number.isFinite)||v[0]<rows.at(-1)?.[0]||abs(norm(v.slice(1))-6750)>500||abs(norm(v.slice(4))-7.7)>1)throw Error('OEM 时序、单位或数值无效。');rows.push(v)
 }
 if(!m.REF_FRAME||!m.TIME_SYSTEM||!m.OBJECT_ID||!m.CREATION_DATE||rows.length<4||rows.length>90000)throw Error('缺少有效 OEM 元数据。');
 let id=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw))).slice(0,6).map(v=>v.toString(16).padStart(2,'0')).join('');let energy=rows.map(a=>{let r=norm(a.slice(1));return dot(a.slice(4),a.slice(4))/2-MU/r*(1-.5*1.08262668e-3*(A/r)**2*(3*(a[3]/r)**2-1))});let dv=rows.slice(1).map((a,i)=>(energy[i+1]-energy[i])*1000/norm(rows[i].slice(4))),gaps=[],signals=[];
 for(let i=0;i<dv.length;i++){let t=rows[i][0],end=rows[i+1][0],dt=end-t;let sample=dv.slice(max(0,i-4),i+5).sort((a,b)=>a-b),res=dv[i]-sample[floor(sample.length/2)];if(dt>361)gaps.push([t,end]);if(abs(res)>.2&&dt<=361)signals.push({t,end,dv:round(res)});if(abs(res)>.2||dt>361||dt<.1)cut.add(i)}
 const flags=/MANEUV|REBOOST|BURN|DELTA.?V|PHASING|BOOST|DEORBIT|THRUST|调相|变轨|机动|点火|轨控/i;
 const info={station:k,id,source,url:url[k],start:rows[0][0],end:rows.at(-1)[0],created:time(m.CREATION_DATE),frame:m.REF_FRAME,count:rows.length,notices:comments.filter(s=>flags.test(s)).slice(0,100),comments:comments.slice(0,240),signals:signals.slice(0,100),gaps};
 // Four-node Hermite basis. Never include a neighbouring state across a manoeuvre or discontinuity.
 let left=0,stencil=[];for(let i=0;i<rows.length-1;i++){
  if(i&&cut.has(i-1))left=i;let j=max(left,i-1),end=min(rows.length-1,i+3);for(let n=i;n<end;n++)if(cut.has(n)){end=n;break}
  j=max(left,min(j,end-3));let len=4;if(end-j<3||cut.has(i)){j=i;len=2}
  const nodes=[];for(let x=j;x<j+len;x++){let h=1,l=0;for(let y=j;y<j+len;y++)if(x!==y){let d=rows[x][0]-rows[y][0];h*=d||1;l+=1/(d||1)}nodes.push([rows[x],1/h,2*l])}stencil.push(nodes)
 }
 let i=0;function at(t,burn){if(t<rows[i][0]||t>=rows[i+1][0]){let l=0,h=rows.length-1;while(h>l+1){let m=(l+h)>>1;if(rows[m][0]<=t)l=m;else h=m}i=l}
  const nodes=stencil[i],p=[0,0,0];for(let a=0;a<nodes.length;a++){let [v,w,m]=nodes[a];for(let b=0;b<nodes.length;b++)if(b!==a)w*=t-nodes[b][0][0];let f=t-v[0],c=w*w*(1-f*m),d=w*w*f;for(let j=0;j<3;j++)p[j]+=v[j+1]*c+v[j+4]*d}
  if(!burn||t<=burn[0])return p;const n=burn[2],theta=(t-burn[0])*n,s=burn[1]/1000/n,r=unit(p),u=unit(cross(cross(p,rows[i].slice(4)),r));return add(p,add(mul(r,2*s*(1-cos(theta))),mul(u,s*(4*sin(theta)-3*theta))))
 }
 return {info,at,valid:t=>t>=info.start&&t<=info.end&&!gaps.some(([a,b])=>t>a&&t<b)}
}
function frame(t){let u=(t-sky.origin)/sky.step,i=floor(u)-3,f=u-i,p=new Float64Array(15);if(i<0||i+7>=table.length/15)throw Error('超出站点的日月星历覆盖期。');for(let a=0;a<8;a++){let l=1;for(let b=0;b<8;b++)if(b!==a)l*=(f-b)/(a-b);for(let j=0;j<15;j++)p[j]+=table[(i+a)*15+j]*l}return p}
const src=(v,k)=>k==='sun'?v.subarray(9,12):v.subarray(12,15),vertical=(y,x)=>[cos(y*D)*cos(x*D),cos(y*D)*sin(x*D),sin(y*D)];
function ll(p){let r=hypot(p[0],p[1]),a=atan2(A*p[2],B*r);return [atan2(p[2]+E*A*A/B*sin(a)**3,r-E*A*cos(a)**3)/D,atan2(p[1],p[0])/D]}
function ecef(y,x,h){let n=A/sqrt(1-E*sin(y*D)**2);let a=vertical(y,x);return [a[0]*(n+h/1000),a[1]*(n+h/1000),a[2]*(n*(1-E)+h/1000)]}
function hit(s,d,h){let a=A+h/1000,b=B+h/1000;let u=[s[0]/a,s[1]/a,s[2]/b],v=[d[0]/a,d[1]/a,d[2]/b];let q=dot(u,v),l=dot(v,v),det=q*q-l*(dot(u,u)-1);if(det<=0||q>=0)return null;let r=(-q-sqrt(det))/l;return {g:add(s,mul(d,r)),r}}
function shade(s,sun){let w=unit(sub(sun,s)),e=mul(unit(s),-1),sep=atan2(norm(cross(e,w)),dot(e,w)),rs=asin(R.sun/norm(sub(sun,s))),b=unit(sub(w,mul(e,dot(w,e)))),q=6371/norm(s),v=unit(add(mul(e,-q),mul(b,sqrt(1-q*q)))),z=v[2]**2,re=1/sqrt((1-z)/(A*A)+z/(B*B)),ra=asin(re/norm(s));return sep<ra-rs?0:sep<ra+rs?1:2}
function regionIndex(obj){regions=[];for(const f of obj.features){let name=f.properties.name;if(!name)continue;const rings=[];for(const poly of f.geometry.type==='MultiPolygon'?f.geometry.coordinates:[f.geometry.coordinates]){const ring=poly[0];let l=180,r=-180,s=90,n=-90,lines=[];for(let i=0,j=ring.length-1;i<ring.length;j=i++){let [x,y]=ring[i],[u,v]=ring[j];l=min(l,x);r=max(r,x);s=min(s,y);n=max(n,y);if(v!==y)lines.push([x,y,u,v])}rings.push({l,r,s,n,lines})}regions.push({name,rings,l:min(...rings.map(o=>o.l)),r:max(...rings.map(o=>o.r)),s:min(...rings.map(o=>o.s)),n:max(...rings.map(o=>o.n))})}}
function province(y,x){for(const f of regions){if(y<f.s||y>f.n||x<f.l||x>f.r)continue;for(const a of f.rings){if(y<a.s||y>a.n||x<a.l||x>a.r)continue;let inside=false;for(const [u,v,i,j] of a.lines)if((v>y)!==(j>y)&&x<(i-u)*(y-v)/(j-v)+u)inside=!inside;if(inside)return f.name}}return ''}
function center(o,k,t,burn,coarse=false){let m=frame(t),q=src(m,k),s=rot(m,o.at(t,burn)),h=0,p=hit(s,unit(sub(s,q)),h);if(!p)return null;let pos=ll(p.g);if(!coarse){for(let n=0;n<3;n++){h=Terrain.ell(...pos);s=rot(m,o.at(t-p.r/C,burn));p=hit(s,unit(sub(s,q)),h);if(!p)return null;pos=ll(p.g)}}return {...p,m,s,pos,h,q}}
function outline(o,k,t,burn,minimum){let a=center(o,k,t,burn);if(!a||!o.valid(t-a.r/C))return null;const {g,m,s,r,pos,h,q}=a,u=unit(sub(q,g)),alt=asin(clip(dot(u,vertical(...pos)),-1,1))/D;if(alt<minimum)return null;
 let rad=asin(R[k]/norm(sub(q,g))),v=frame(t+.04),p=rot(v,o.at(t+.04-r/C,burn)),velocity=mul(sub(unit(sub(p,g)),unit(sub(src(v,k),g))),25),side=unit(cross(u,velocity)),edges=[];
 for(let sign of [-1,1]){let ray=add(mul(u,-cos(rad)),mul(side,sign*sin(rad))),b=hit(s,ray,h);for(let i=0;i<2&&b;i++)b=hit(s,ray,Terrain.ell(...ll(b.g)));if(!b){let left=0,right=1;for(let i=0;i<17;i++){const f=(left+right)/2,mid=hit(s,unit(add(mul(u,f-1),mul(ray,f))),h);if(mid){b=mid;left=f}else right=f}}edges.push(b?b.g:g)}
 let l=ll(edges[0]),z=ll(edges[1]);return {region:province(...pos)||province(...l)||province(...z),row:[...pos,t,...l,...z,alt,norm(sub(...edges)),2*rad/norm(velocity),shade(s,src(m,'sun')),h-Terrain.geoid(...pos)].map((v,i)=>round(v,i<7?7:3))}}
function safety(k){let o=stations[k].info;return min(o.end,sky.to,...notes[k].filter(n=>n.time>=o.start&&(n.state==='uncertain'||n.version!==o.id)).map(n=>n.time))}
function simulation(k,arg){if(!arg||arg.station!==k)return null;let o=stations[k];if(!o.valid(arg.time)||!(abs(arg.dv)>0&&abs(arg.dv)<=10))throw Error('假设调相不在星历覆盖内或参数无效。');if(o.info.signals.some(s=>arg.time>=s.t-600&&arg.time<=s.end+600)||notes[k].some(s=>s.state!=='uncertain'&&abs(s.time-arg.time)<600))throw Error('假设机动与已有事件重合。');return [arg.time,arg.dv,sqrt(MU/norm(o.at(arg.time))**3)]}
function search(d){if(!d.targets.length||!d.stations.length||!(d.to>d.from)||d.to-d.from>16*86400)throw Error('请核对搜索条件。');let events=[],warnings=[],coverage=[];
 for(let k of d.stations){let o=stations[k];if(!o){warnings.push(k+' 暂无可用星历');continue}let a=max(d.from,o.info.start,sky.from),b=min(d.to,safety(k));if(a>=b){warnings.push(k+' 未覆盖该时段，请更新轨道。');continue}if(a>d.from+1||b<d.to-1)warnings.push(k+' 已裁至可用时段。');coverage.push({start:a,end:b,station:k});let burn=simulation(k,d.burn);
 for(let body of d.targets){let buckets=[],prev=-Infinity;for(let t=a+.02;t<b;t+=4){let p=center(o,body,t,burn,true);if(!p||!o.valid(t)||p.pos[0]<.1||p.pos[0]>58||p.pos[1]<68||p.pos[1]>141)continue;if(t-prev>25)buckets.push([t,t]);else buckets.at(-1)[1]=t;prev=t}
  for(let [first,last] of buckets){let rows=[],start=-1,end=-1;function push(){if(start<0)return;let segment=rows.slice(max(0,start-1),end+2).filter(Boolean);start=end=-1;if(segment.length<2)return;let path=segment.map(x=>x.row),event={station:k,body,version:o.info.id,regions:[...new Set(segment.map(x=>x.region).filter(Boolean))],start:path[0][2],end:path.at(-1)[2],lights:[...new Set(path.map(p=>p[10]))].sort(),maxAlt:round(max(...path.map(p=>p[7])),1),minWidth:round(min(...path.map(p=>p[8])),2),maxWidth:round(max(...path.map(p=>p[8])),2),maxDuration:round(max(...path.map(p=>p[9])),2),id:k+'-'+body+'-'+floor(path[floor(path.length/2)][2]),burn:burn?.slice(0,2)||null,sim:!!burn&&burn[0]<path.at(-1)[2],path};if(event.sim)event.baseline=path.map(p=>center(o,body,p[2],null)?.pos).filter(Boolean);events.push(event)}
   for(let t=max(a+.02,first-10);t<min(last+11,b);t+=.75){let p=outline(o,body,t,burn,d.minAlt),i=rows.length;rows.push(p);if(!p){push();continue}if(p.region){if(start<0)start=i;end=i}else if(start>=0&&i-end>=4)push()}push()
  }
 }}return {events:events.sort((x,y)=>x.start-y.start),warnings,coverage,demVersion:Terrain.version}}
function moonAxes(t){const d=(t+69.184)/86400-10957.5,T=d/36525,ang=[125.045,250.089,260.008,176.625,357.529,311.589,134.963,276.617,34.226,15.134,119.743,239.961,25.053].map((x,i)=>D*(x+d*[-.0529921,-.1059842,13.0120009,13.3407154,.9856003,26.4057084,13.064993,-.3287146,1.7484877,-.1589763,.0036096,.1643573,12.9590088][i])),series=(a,f=sin)=>a.reduce((v,x,i)=>v+x*f(ang[i]),0),ra=D*(269.9949+.0031*T+series([-3.8787,-.1204,.07,-.0172,0,.0072,0,0,0,-.0052,0,0,.0043])),dec=D*(66.5392+.013*T+series([1.5419,.0239,-.0278,.0068,0,-.0029,.0009,0,0,.0008,0,0,-.0009],cos)),w=D*(38.3213+13.17635815*d-1.4e-12*d*d+series([3.561,.1208,-.0642,.0158,.0252,-.0066,-.0047,-.0046,.0028,.0052,.004,.0019,-.0044]));let pole=[cos(dec)*cos(ra),cos(dec)*sin(ra),sin(dec)],x=[-sin(ra),cos(ra),0],y=cross(pole,x);return [add(mul(x,cos(w)),mul(y,sin(w))),sub(mul(y,cos(w)),mul(x,sin(w))),pole]}
function detail(d,elevation,quality,alternative=null){const {lat,lon,station:k,body,camera}=d,o=alternative||stations[k],burn=alternative?null:simulation(k,d.burn),h=elevation+camera+Terrain.geoid(lat,lon),site=ecef(lat,lon,h),up=vertical(lat,lon),east=vertical(0,lon+90),north=cross(up,east),low=max(o.info.start+.012,sky.from,d.start-75),high=min(alternative?min(o.info.end,sky.to):safety(k),d.end+75);
 if(o.info.id!==d.version||d.demVersion!==Terrain.version||low>=high)throw Error('数据或时段已变，请重新搜索。');
 function vectors(t){let m=frame(t),sat=rot(m,o.at(t,burn)),delay=norm(sub(sat,site))/C;sat=rot(m,o.at(t-delay,burn));let b=src(m,body),s=unit(sub(sat,site)),q=unit(sub(b,site)),a=asin(R[body]/norm(sub(b,site)));return {s,q,a,sat,b,m,offset:atan2(norm(cross(q,s)),dot(q,s))/a}}
 let mid=low,dist=Infinity;for(let t=low;t<=high;t+=1.25){let val=vectors(t).offset;if(val<dist){mid=t;dist=val}}let l=max(low,mid-2),r=min(high,mid+2);for(let i=0;i<44;i++){let a=l+(r-l)/3,b=r-(r-l)/3;if(vectors(a).offset<vectors(b).offset)r=b;else l=a}const time=(l+r)/2;if(!o.valid(time))throw Error('OEM 在该时刻断档。');let {s,q,a,sat,b,m,offset}=vectors(time),sun=src(m,'sun'),alt=asin(clip(dot(q,up),-1,1))/D,az=(atan2(dot(q,east),dot(q,north))/D+360)%360,right=unit(cross(q,up)),top=cross(right,q),basis=[right,top,mul(q,-1)],range=norm(sub(sat,site));
 function xy(t){let v=vectors(t),a=sub(v.s,v.q);return [dot(a,right)/sin(v.a),dot(a,top)/sin(v.a)]}
 const speed=hypot(...xy(time+.01).map((x,i)=>x-xy(time-.01)[i]))/.02,window=min(35,1.55/max(.01,speed)),start=max(low,time-window),end=min(high,time+window);let enter=null,exit=null;
 function contact(y){let x=time;for(let j=0;j<34;j++){let v=(x+y)/2;if(vectors(v).offset<1)x=v;else y=v}return (x+y)/2}
 if(offset<1&&alt>0&&vectors(start).offset>=1&&vectors(end).offset>=1){enter=contact(start);exit=contact(end)}
 let out={time,enter,exit,duration:enter?exit-enter:null,offset,alt,az,range,light:shade(sat,sun),diameter:a*120/D,sunAlt:asin(dot(up,unit(sub(sun,site))))/D,site:[lat,lon,h],body,station:k,track:Array.from({length:49},(_,i)=>xy(start+(end-start)*i/48)),mid:xy(time),contacts:enter?[xy(enter),xy(exit)]:[],apparent:(k==='ISS'?.1:.055)/range*3600/D,flag:o.info.signals.some(x=>x.t<=time&&x.end>=time),elevation,quality,camera,sim:!!burn&&burn[0]<=time};if(body==='moon'){out.illumination=basis.map(u=>dot(u,unit(sub(sun,b))));out.fraction=(1+out.illumination[2])/2;out.axes=moonAxes(time-norm(sub(b,site))/C).map(v=>basis.map(u=>dot(u,rot(m,v))))}return out}
async function loadSky(){let info=await (await resource('sky.json')).json(),r=await resource('sky.bin.gz?v='+info.hash),a=new Uint8Array(await r.arrayBuffer());let hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',a))).map(v=>v.toString(16).padStart(2,'0')).join('');if(hash!==info.hash)throw Error('日月星历更新中，请稍后刷新页面。');let v=Lib.gunzipSync(a);let arr=new Float64Array(v.buffer,v.byteOffset,v.byteLength/8);sky=info;table=arr}
async function update(k,raw){let o=await orbit(k,raw||await unpackData(k+'.oem.gz'),raw?'本地导入':'站点 OEM 快照');if(!raw&&stations[k]&&o.info.created<stations[k].info.created)throw Error('站点版本较旧，保留已导入数据。');stations[k]=o}
const status=()=>({checks:sky.checks||{},orbits:Object.fromEntries(Object.entries(stations).map(([k,v])=>[k,v.info])),dem:Terrain.info(),demVersion:Terrain.version,notes,forecast:{},kernel:sky.kernel,eop:sky.eop,skyFrom:sky.from,skyTo:sky.to,built:sky.built,now:Date.now()/1000});
async function run(path,d){let [cmd,k]=path.split('/');if(!initialized){await Promise.all([loadSky(),loadTerrain(),resource('cn.json').then(r=>r.json()).then(regionIndex),...['CSS','ISS'].map(k=>update(k))]);initialized=true}
 if(path==='tle')return TLE.manage(d);if(path==='compare')return TLE.compare(d);
 if(path==='search')return search(d);if(path==='site')return Terrain.site(d,detail);
 if(cmd==='orbit'){if(!d?.bytes)await loadSky();await update(k,d?.bytes)}
 if(cmd==='notice'){let list=notes[k];if('remove' in d)list.splice(d.remove,1);else{if(!d.memo.trim())throw Error('请注明来源。');if(d.state==='executed'&&d.time>Date.now()/1000)throw Error('未来机动不能标为已执行。');list.push({...d,version:stations[k].info.id})}}
 if(cmd==='terrain'){if(k==='inspect')return Terrain.inspect(d.lat,d.lon);await Terrain.change(d)}return status()}
let serial=Promise.resolve();self.onmessage=({data:{path,d,id}})=>{serial=serial.then(async()=>{try{self.postMessage({id,result:await run(path,d)})}catch(e){self.postMessage({id,error:e.message||String(e)})}})};
