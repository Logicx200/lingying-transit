'use strict';
// Reference vectors share Leaflet's mercator transform; no opaque street tiles in the overlay.
const Network=(()=>{
 const pane=map.createPane('network');pane.style.cssText='z-index:343;pointer-events:none';
 const canvas=L.DomUtil.create('canvas','leaflet-zoom-hide roadCanvas',pane);canvas.setAttribute('aria-hidden','true');canvas.style.pointerEvents='none';
 let stamp=0,overview=[],displayed=[],frame,debounce=0,failed=0,expected=0,stale=0,drawnNames=[],attributed=false;
 const memory=new Map(),localStyle=['#dc7738','#dfa344','#e5ae52','#e2bd73','#aa956c','#8c8b83','#969a90','#95816c','#85808e','#53a2ca'],sizes=[3.05,2.7,2.3,2.0,1.7,1.33,1,.95,1.15,1.45];
 const credits='<a href="https://openfreemap.org/" target="_blank">OpenFreeMap</a> © <a href="https://openmaptiles.org/" target="_blank">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a>';
 const archive='干线概览 Natural Earth';let previousCredit='';
 const checked=k=>$(k).checked, opts=()=>({show:checked('roadShow'),minor:checked('roadMinor'),text:checked('roadText'),water:checked('roadWater'),rail:checked('roadRail'),poi:checked('roadPoi'),online:checked('roadNet'),opacity:Number($('roadFade').value)/100});
 const snapshot=()=>({...opts(),tiles:displayed.map(t=>t.id),partial:expected>displayed.length,visible:displayed.length>0});
 function credit(v){if(previousCredit===v)return;if(previousCredit)map.attributionControl.removeAttribution(previousCredit);if(v)map.attributionControl.addAttribution(v);previousCredit=v}
 function message(s,bad=false){txt('roadStatus',s);$('roadStatus').classList.toggle('inkWarn',bad);txt('roadInfo',s);$('roadInfo').classList.toggle('inkWarn',bad)}
 function shortName(s){return String(s||'').replace(/\s+$/,'').trim().slice(0,28)}
 function schedule(){clearTimeout(debounce);stamp++;debounce=setTimeout(refresh,130)}
 function renderLater(){cancelAnimationFrame(frame);frame=requestAnimationFrame(render)}
 function render(){
  const size=map.getSize(),w=size.x,h=size.y,z=map.getZoom(),op=opts();if(!w||!h)return;
  const scale=Math.min(2,window.devicePixelRatio||1);canvas.width=Math.ceil(w*scale);canvas.height=Math.ceil(h*scale);canvas.style.width=w+'px';canvas.style.height=h+'px';canvas.style.opacity=op.opacity;L.DomUtil.setPosition(canvas,map.containerPointToLayerPoint([0,0]));
  const g=canvas.getContext('2d');g.scale(scale,scale);g.lineJoin='round';g.lineCap='round';const labels=[],placed=[],groups=Array.from({length:10},()=>new Path2D()),sat=$('atlas').classList.contains('satellite');drawnNames=[];
  if(!op.show){credit('');return}
  const pb=map.getPixelBounds().min,basePx=256*2**z,local=p=>[basePx*(p[1]+180)/360-pb.x,basePx*(1-Math.asinh(Math.tan(p[0]*Math.PI/180))/Math.PI)/2-pb.y];
  if(overview.length&&(!displayed.length||failed>0)){
   const lines=[new Path2D(),new Path2D()];for(let [rank,name,pts] of overview){const path=lines[rank?1:0];pts.forEach((q,i)=>{let p=local(q);if(i)path.lineTo(...p);else path.moveTo(...p)})}
   g.setLineDash(z>9?[4,5]:[]);for(let i of [1,0]){g.lineWidth=i?.8:z>=6?1.36:.88;g.strokeStyle=sat?(i?'#ebefed88':'#ffcf84de'):i?'#a99c8870':z<5?'#ab8e6e61':'#c5935ab5';g.stroke(lines[i])}g.setLineDash([])
  }
  if(displayed.length){
   for(const t of displayed){let [tz,tx,ty]=t.id;let tilePx=basePx/(1<<tz),a=tilePx/4096,ox=tx*tilePx-pb.x,oy=ty*tilePx-pb.y;
    for(let [rank,name,line] of t.rows){
     if((rank===6||rank===7)&&!op.minor||rank===8&&!op.rail||[9,13].includes(rank)&&!op.water||[10,11].includes(rank)&&!op.text||rank===12&&!op.poi)continue;
     if(rank>=10&&rank<=12){let mid=line[Math.floor(line.length/2)],x=ox+mid[0]*a,y=oy+mid[1]*a;if(x<0||x>w||y<0||y>h)continue;let length=0;
      if(rank===10){let p0=line[0],p1=line.at(-1);length=Math.hypot(p0[0]-p1[0],p0[1]-p1[1])*a;if(length<28&&z<15)continue}
      labels.push({rank,name:shortName(name),x,y,length});continue
     }
     const path=rank===13?new Path2D():groups[rank];if(!path)continue;let x1=ox+line[0][0]*a,y1=oy+line[0][1]*a;path.moveTo(x1,y1);for(let i=1;i<line.length;i++)path.lineTo(ox+line[i][0]*a,oy+line[i][1]*a);
     if(rank===13){path.closePath();g.fillStyle=sat?'#64bbe654':'#a8d8ebc7';g.fill(path)}
    }
   }
   let wide=Math.max(.7,Math.min(2.65,1+(z-11)*.16));for(let i=9;i>=0;i--){let path=groups[i];let width=sizes[i]*wide;
    if(i===7||i===8)g.setLineDash(i===7?[3,3]:[6,3]);if(i<7){g.lineWidth=width+(sat?1.9:1.3);g.strokeStyle=sat?'#273139c7':'#ffffffec';g.stroke(path)}
    g.strokeStyle=sat&&i>=4&&i<=7?'#f9f1dd':localStyle[i];g.lineWidth=width;g.stroke(path);if(i<=5&&z>=12&&!sat&&width>1.8){g.strokeStyle=i<=2?'#ffe1a2':'#ffffff';g.lineWidth=Math.max(.6,width-.95);g.stroke(path)}g.setLineDash([])
   }
  }
  if(checked('showNames'))for(const el of document.querySelectorAll('#map .city')){const b=el.getBoundingClientRect(),m=$('map').getBoundingClientRect();placed.push([b.left-m.left-3,b.top-m.top-3,b.right-m.left+3,b.bottom-m.top+3])}
  const seen=[];labels.sort((a,b)=>a.rank===b.rank?b.length-a.length:(({11:0,10:1,12:2})[a.rank]-({11:0,10:1,12:2})[b.rank]));
  for(const l of labels){let {rank,name,x,y}=l;if(!name)continue;let poi=rank===12,road=rank===10,fs=poi?11:road?11.5:12.5;g.font=`${road?500:600} ${fs}px Microsoft YaHei, sans-serif`;const tw=g.measureText(name).width;if(tw>w*.48||x<tw/2+5||x>w-tw/2-5||y<15||y>h-23)continue;
   if(placed.some(([x0,y0,x1,y1])=>x+tw/2+8>x0&&x-tw/2-8<x1&&y+10>y0&&y-10<y1)||seen.some(l=>l.name===name&&Math.hypot(x-l.x,y-l.y)<220))continue;
   placed.push([x-tw/2-3,y-9,x+tw/2+3,y+9]);seen.push(l);const color=poi?'#00684d':road?'#734617':'#203e5d';g.textAlign='center';g.textBaseline='middle';g.lineWidth=3.6;g.strokeStyle='#fffffffa';g.strokeText(name,x,y);g.fillStyle=color;g.fillText(name,x,y);
   if(poi){g.beginPath();g.arc(x-tw/2-6,y,3.4,0,Math.PI*2);g.fill()}
   let ll=map.containerPointToLatLng([x,y]);drawnNames.push([name,ll.lat,ll.lng,road?'道路标注':poi?'设施':'地名'])
  }
  credit(displayed.length?credits:overview.length?archive:'');
 }
 async function tile(id,online){const key=id.join('/');if(memory.has(key))return memory.get(key);const j=await WebEngine.vector(id,online);if(!j)return null;if(!j.ready)return null;let t={id,rows:j.rows,stale:j.stale};memory.set(key,t);while(memory.size>42)memory.delete(memory.keys().next().value);return t}
 async function refresh(){let task=++stamp;const z=map.getZoom(),cfg=opts();expected=failed=stale=0;overview=[];displayed=[];renderLater();$('roadToggle').classList.toggle('active',cfg.show);$('roadToggle').setAttribute('aria-pressed',String(cfg.show));
  if(!cfg.show){message('路网已关闭');return}
  const b=map.getBounds();let bounds=[b.getSouth(),b.getWest(),b.getNorth(),b.getEast()];
  async function coarse(){if(z>10.25)return;try{let roads=await api('roads/overview',{bounds,major:z<6});if(task===stamp){overview=roads;renderLater()}}catch(e){if(task===stamp)message('干线概览载入失败',true)}}
  if(z<7.75){await coarse();if(task===stamp)message('干线概览 · 放大至 Z8 显示街路');return}
  let level=Math.max(6,Math.min(14,Math.floor(z)-1));let ids=[];
  do{ids=[];const a=map.project(b.getNorthWest(),level).divideBy(256).floor(),c=map.project(b.getSouthEast(),level).divideBy(256).floor();for(let x=a.x;x<=c.x;x++)for(let y=a.y;y<=c.y;y++)if(x>=0&&y>=0&&x<(1<<level)&&y<(1<<level))ids.push([level,x,y]);if(ids.length<=36||level===6)break;level--}while(true);
  const center=map.project(map.getCenter(),level).divideBy(256);ids.sort((a,b)=>Math.hypot(a[1]+.5-center.x,a[2]+.5-center.y)-Math.hypot(b[1]+.5-center.x,b[2]+.5-center.y));expected=ids.length;let queue=ids.slice();message(`加载路网 0 / ${expected}`);
  async function worker(){while(task===stamp&&queue.length){let id=queue.shift(),t;try{t=await tile(id,cfg.online)}catch{}if(task!==stamp)return;if(t){displayed.push(t);if(t.stale)stale++;renderLater()}else failed++;message(`加载路网 ${displayed.length+failed} / ${expected}`)}}
  await Promise.all(Array.from({length:Math.min(5,ids.length)},worker));if(task!==stamp)return;if(failed)await coarse();if(task!==stamp)return;
  let msg=failed?`${cfg.online?'路网缺图':'离线缺图'} ${failed} / ${expected}${overview.length?' · 干线兜底':' · 可重试'}`:`${cfg.online?'详细路网':'缓存路网'} · ${displayed.length} 块${stale?' · 含旧缓存':''}`;message(msg,!!failed||!!stale);renderLater()
 }
 map.on('moveend resize',schedule);map.on('movestart',()=>{stamp++;clearTimeout(debounce)});
 const ids=['roadShow','roadMinor','roadRail','roadWater','roadText','roadPoi','roadNet','roadFade'];
 try{let saved=JSON.parse(localStorage.getItem('lingying.road.options')||'{}');for(const i of ids){if(i==='roadFade')$(i).value=saved[i]??86;else if(i in saved)$(i).checked=!!saved[i]}}catch{}
 function changed(){txt('opacityText',$('roadFade').value+'%');try{localStorage.setItem('lingying.road.options',JSON.stringify(Object.fromEntries(ids.map(i=>[i,i==='roadFade'?$(i).value:checked(i)]))))}catch{}schedule()}
 for(const id of ids)$(id).onchange=changed;
 $('roadFade').oninput=()=>{txt('opacityText',$('roadFade').value+'%');canvas.style.opacity=+$('roadFade').value/100};
 on('layerClose',()=>show('layerMenu',false));on('roadToggle',()=>{$('roadShow').checked=!checked('roadShow');changed()});on('retryRoad',()=>{memory.clear();schedule()});map.on('baselayerchange',schedule);all('[name=basemap]').forEach(n=>n.addEventListener('change',schedule));$('showNames').addEventListener('change',renderLater);
 on('streetView',()=>{const p=site||map.getCenter();show('layerMenu',false);setMode('');if(innerWidth<=740){show('sidebar',false);show('detail',false)}$('roadShow').checked=true;map.invalidateSize();map.setView(p,Math.max(15,map.getZoom()));changed()});
 on('finder',()=>{modal('快速定位',`<div class="caption">搜索城市、当前画面已显示的道路或地名，或粘贴 WGS84 坐标（纬度，经度）。定位只移动视野，不更改机位。</div><input class="block" id="findInput" placeholder="如：晋中、太原、37.761,112.725" autocomplete="off"><div id="findList"></div><div class="btnrow"><button id="gotoSite" ${site?'':'disabled'}>定位已有机位</button><button id="gotoCenter">放大到地图中心</button></div>`);
  function jump(p,z){$('modal').close();setMode('');if(innerWidth<=740){show('sidebar',false);show('detail',false)}$('roadShow').checked=true;map.invalidateSize();map.setView(p,z);changed()}
  on('gotoSite',()=>jump(site,15));on('gotoCenter',()=>jump(map.getCenter(),15));let entries=[];
  function suggest(){const val=$('findInput').value.trim(),parts=val.split(/[,，、;；\s]+/).map(Number);entries=[];if(parts.length===2&&parts[0]>=0&&parts[0]<=57&&parts[1]>=68&&parts[1]<=143)entries=[['指定位置',...parts,'WGS84']];else if(val){const a=[...drawnNames,...cities.map(([n,p])=>[capitals[n]||n,...p,'省会 / 城市']),...towns.map(v=>[...v.slice(0,3),'城市'])],seen=new Set();for(let e of a){if(e[0].toLowerCase().includes(val.toLowerCase())&&!seen.has(e[0])){entries.push(e);seen.add(e[0])}if(entries.length>=20)break}}
   html('findList',entries.length?entries.map(([n,y,x,t],i)=>`<button class="findrow" data-found="${i}"><b>${esc(n)}</b><span>${esc(t)} · ${fmt(y,4)}, ${fmt(x,4)}</span></button>`).join(''):val?hint('没有匹配结果。小路和村庄仅搜索当前地图上已标注的位置。'):'');all('[data-found]').forEach(b=>b.onclick=()=>{let [n,y,x,t]=entries[+b.dataset.found];jump([y,x],t.includes('城')?11:15)})}
  $('findInput').oninput=suggest;$('findInput').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();e.stopPropagation();$('findList').querySelector('button')?.click()}};$('findInput').focus()});
 txt('opacityText',$('roadFade').value+'%');schedule();return {snapshot,refresh,render,visible:()=>displayed.slice()};
})();
