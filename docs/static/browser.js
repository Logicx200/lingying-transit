/* No local server, auth or API key. Only the optional public weather/map services leave this origin. */
'use strict';
const WebEngine=(()=>{
 const worker=new Worker('./static/engine.js?v=231'),waiting=new Map();let seq=0,roadCache,failed=false;
 worker.onmessage=({data:{id,error,result}})=>{const p=waiting.get(id);if(!p)return;waiting.delete(id);if(error)p.reject(Error(error));else p.resolve(result)};
 worker.onerror=e=>{failed=true;for(let p of waiting.values())p.reject(Error('计算模块未能加载，请刷新或换用新版浏览器。'));waiting.clear()};
 async function request(path,d){
  if(path==='roads/overview'){if(!roadCache)roadCache=fetch('./data/main-roads.json.gz').then(r=>r.arrayBuffer()).then(b=>{let a=new Uint8Array(b);return JSON.parse(new TextDecoder().decode(a[0]===31?Lib.gunzipSync(a):a)).map(row=>{let n=-90,s=90,w=180,e=-180;for(let [y,x] of row[2]){n=Math.max(n,y);s=Math.min(s,y);w=Math.min(w,x);e=Math.max(e,x)}return [n,s,e,w,row]})});let [s,w,n,e]=d.bounds;return (await roadCache).filter(a=>a[0]>=s&&a[1]<=n&&a[2]>=w&&a[3]<=e&&(!d.major||!a[4][0])).map(a=>a[4])}
  if(path==='weather')return weather(d);
  if(path.startsWith('orbit/')&&d instanceof FormData){let f=d.get('file');if(f.size>16000000)throw Error('OEM 文件限 16 MB。');d={bytes:new Uint8Array(await f.arrayBuffer())}}
  if(failed)throw Error('浏览器不支持后台计算。请使用近期版本的 Chrome、Edge 或 Firefox。');
  return new Promise((resolve,reject)=>{let id=++seq;waiting.set(id,{resolve,reject});worker.postMessage({id,path,d})})
 }
 async function weather(d){let hour=Math.round(d.epoch/3600)*3600,day=new Date(hour*1000).toISOString().slice(0,10);const vars=['cloud_cover','visibility','relative_humidity_2m','wind_speed_10m','precipitation_probability'],q=new URLSearchParams({latitude:d.points.map(p=>p[0].toFixed(4)).join(','),longitude:d.points.map(p=>p[1].toFixed(4)).join(','),start_date:day,end_date:day,timezone:'GMT',hourly:vars.join(','),timeformat:'unixtime',wind_speed_unit:'ms'});let r=await fetch('https://api.open-meteo.com/v1/forecast?'+q,{signal:AbortSignal.timeout(18000)});if(!r.ok)throw Error('预报服务不可用或时段超出范围。');let data=await r.json(),points=[];for(let [j,p] of (Array.isArray(data)?data:[data]).entries()){let h=p.hourly,i=h.time.indexOf(hour),[cloud,vis,rh,wind,rain]=vars.map(k=>h[k]?.[i]);if(cloud==null)continue;let score=0,w=0;for(let [val,n,part] of [[cloud,5,1-cloud/100],[vis,2,vis/30000],[rh,1,(100-rh)/45],[wind,1,1-wind/12],[rain,1,1-rain/100]])if(val!=null){score+=Math.max(0,Math.min(1,part))*n;w+=n}points.push({lat:d.points[j][0],lon:d.points[j][1],cloud,vis,rh,wind,rain,score:Math.round(score*100/w)})}if(!points.length)throw Error('该时段无气象数据。');return {points,hour}}
 async function vector(id,online){const url='https://tiles.openfreemap.org/planet/latest/'+id.join('/')+'.pbf';let response,cache,stale=false;try{cache=await caches.open('lingying-streets-1');response=await cache.match(url);if(response)stale=Date.now()-Date.parse(response.headers.get('date')||0)>14*86400000}catch{}
  if(online&&(!response||stale)){try{let r=await fetch(url,{signal:AbortSignal.timeout(9500)});if(r.ok){response=r;stale=false;if(cache)cache.put(url,r.clone()).catch(()=>{})}}catch{}}
  if(!response)return null;let a=new Uint8Array(await response.arrayBuffer());if(a[0]===31)a=Lib.gunzipSync(a);let tile=new Lib.VectorTile(new Lib.Pbf(a)),rows=[];
  let ranks={motorway:0,trunk:1,primary:2,secondary:3,tertiary:4,minor:5,residential:5,unclassified:5,living_street:5,service:6,track:7,path:7,pedestrian:7,cycleway:7,rail:8,transit:8,busway:5},poi={parking:'停车场',fuel:'加油站',hospital:'医院',station:'车站',viewpoint:'观景点',toilets:'卫生间',camp_site:'营地',charging_station:'充电站',rest_area:'服务区',motorway_junction:'出入口',school:'学校',hotel:'酒店'};
  for(let name of ['transportation','transportation_name','waterway','place','poi','water']){let layer=tile.layers[name];if(!layer)continue;for(let i=0;i<layer.length;i++){let f=layer.feature(i),a=f.properties,cl=a.class,sub=a.subclass,label=a['name:zh']||a['name:zh-Hans']||a.name||'',rank;
   if(name==='transportation'){if(f.type!==2||!Number.isInteger(ranks[cl])||['subway','metro'].includes(sub))continue;rank=ranks[cl]}
   if(name==='transportation_name'){if(f.type!==2)continue;rank=10;if(a.ref&&label!==a.ref)label=(a.ref+' '+label).trim();if(!label)continue}
   if(name==='waterway'){if(f.type!==2)continue;rank=9}if(name==='water'){if(f.type!==3||cl==='ocean')continue;rank=13}
   if(name==='place'){if(!label||f.type!==1||['country','state','continent'].includes(cl))continue;rank=11}
   if(name==='poi'){let kind=poi[cl]||poi[sub];if(!kind||f.type!==1)continue;rank=12;label=label||kind}
   for(const line of f.loadGeometry()){if(!line.length)continue;rows.push([rank,String(label).slice(0,36),line.map(p=>[p.x*4096/layer.extent,p.y*4096/layer.extent])])}
  }}return {ready:true,rows,stale}
 }
 return {request,vector}
})();
