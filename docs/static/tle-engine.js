/* TLE lives in a separate slot: it cannot replace the official OEM or inherit a simulated burn. */
'use strict';
importScripts('satellite.min.js');
const TLE=(()=>{
 const ids={CSS:'48274',ISS:'25544'},manual={},maxSpan=604800;let packet={items:{},result:'missing'},basis=null;
 const checksum=s=>s.length===69&&/^\d$/.test(s[68])&&Array.from(s.slice(0,68)).reduce((v,c)=>v+(c==='-'?1:/\d/.test(c)?+c:0),0)%10===Number(s[68]);
 async function parse(k,raw){if(!ids[k]||raw.length>131072)throw Error('目标或文本长度无效');let lines=raw.split(/\r?\n/).map(s=>s.trim()).filter(Boolean),best;
  for(let i=0;i<lines.length-1;i++){const a=lines[i],b=lines[i+1];if(!a.startsWith('1 '+ids[k]))continue;
   if(!b.startsWith('2 '+ids[k])||!checksum(a)||!checksum(b))throw Error('TLE 目标、校验位或 69 列格式错误。请保留行内空格。');
   let yy=Number(a.slice(18,20)),y=yy+(yy<57?2000:1900),day=Number(a.slice(20,32)),epoch=Date.UTC(y,0,1)/1000+(day-1)*86400;
   if(!(day>=1&&epoch<Date.UTC(y+1,0,1)/1000&&epoch<=Date.now()/1000+21600))throw Error('TLE 历元无效。');
   const s=satellite.twoline2satrec(a,b),v=satellite.sgp4(s,0);
   if(!v?.position||!Number.isFinite(v.position.x)||!(Math.abs(s.inclo*180/Math.PI-(k==='ISS'?51.64:41.47))<2&&s.ecco>=0&&s.ecco<.05&&s.no*1440/Math.PI/2>13&&s.no*1440/Math.PI/2<17))throw Error('TLE 与所选空间站的轨道不符。');
   const id=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(a+'\n'+b)))).slice(0,6).map(v=>v.toString(16).padStart(2,'0')).join('');
   if(!best||best.epoch<epoch)best={norad:ids[k],line1:a,line2:b,epoch:Math.round(epoch*1e6)/1e6,id};
  }if(!best)throw Error('未找到目标 '+ids[k]+' 的两行根数。');return best
 }
 let started=false;
 async function manage(d){const k=d.station;
  if(!started||d.action==='refresh'){
   try{const res=await resource('tle.json?check='+Math.floor(Date.now()/60000));const p=await res.json();let items={...packet.items};for(const key of Object.keys(ids)){let v=p.items[key];if(!v)continue;let obj=await parse(key,v.line1+'\n'+v.line2);if(!items[key]||obj.epoch>items[key].epoch)items[key]=obj}packet={...p,items};started=true}
   catch{packet={...packet,result:'failed',error:'站点 TLE 快照加载失败。可手动粘贴两行根数。'}}
  }
  if(d.action==='import')manual[k]=await parse(k,d.raw);
  if(d.action==='restore')delete manual[k];
  return {...packet,source:'CelesTrak',url:'https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle',manual:Object.keys(manual),items:{...packet.items,...manual}}
 }
 // CI computes orthogonal TEME-to-GCRS matrices using GMST82, polar motion, IERS UT1 and IAU 2006/2000A.
 // The slowly varying rotation is interpolated at the *emission* time, before using the shared OEM geometry.
 function make(k,v){let rec=satellite.twoline2satrec(v.line1,v.line2);function at(t){let y=satellite.sgp4(rec,(t-v.epoch)/60)?.position;if(!y||!Number.isFinite(y.x+y.y+y.z))throw Error('SGP4 计算失败。');let p=[y.x,y.y,y.z],x=(t-basis.origin)/3600,i=Math.floor(x),f=x-i;
   if(i<1||i+2>=basis.rows.length)throw Error('超过坐标转换表的有效期，请刷新。');let w=[-f*(f-1)*(f-2)/6,(f+1)*(f-1)*(f-2)/2,-(f+1)*f*(f-2)/2,(f+1)*f*(f-1)/6],m=new Float64Array(9);for(let j=0;j<4;j++)for(let a=0;a<9;a++)m[a]+=w[j]*basis.rows[i+j-1][a];return rot(m,p)}
  return {at,info:{start:v.epoch-maxSpan,end:v.epoch+maxSpan,id:v.id,signals:[]},valid:t=>Math.abs(t-v.epoch)<=maxSpan}
 }
 async function compare(d){const k=d.station,o=stations[k],v=manual[k]||packet.items[k];if(!v||d.tle!==v.id)throw Error('TLE 版本有变化，请刷新对照。');if(d.version!==o.info.id||d.demVersion!==Terrain.version)throw Error('主预报已变化，请重新搜索。');
  if(d.sim)throw Error('请关闭假设调相后再作对照。');if(d.start<v.epoch-maxSpan+75||d.end>v.epoch+maxSpan-75)throw Error('与 TLE 历元相距超过约 7 天，不再外推。请换用更近的时段或导入临近历元的 TLE。');
  if(!basis||basis.origin>sky.from||basis.origin+(basis.rows.length-1)*3600<sky.to)basis=await (await resource('teme.json?v='+sky.built)).json();
  const sg=make(k,v);
  if(d.site){let [lat,lon,h]=d.site;let result=detail({...d,lat,lon,camera:0,burn:null,version:v.id},h-Terrain.geoid(lat,lon),'同机位',sg);
   if(Math.min(result.time-d.start+75,d.end+75-result.time)<.1)return {site:null};return {site:result}}
  const pad=60,points=[],orbit=[],times=d.times;function trace(t){let c=center(sg,d.body,t,null);points.push(c&&sg.valid(t)?[round(c.pos[0],8),round(c.pos[1],8),round(t,6)]:null)}
  for(let i=pad;i>0;i--)trace(times[0]-i*.75);
  for(const t of times){trace(t);let p=o.at(t),delta=sub(sg.at(t),p),R=unit(p),N=unit(cross(p,sub(o.at(t+.05),o.at(t-.05)))),T=cross(N,R);orbit.push([norm(delta),dot(delta,R),dot(delta,T),dot(delta,N)].map(n=>round(n,6)))}
  for(let i=1;i<=pad;i++)trace(times.at(-1)+i*.75);return {points,pad,orbit}
 }
 return {manage,compare};
})();
