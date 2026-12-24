'use strict';
let autoHidden=false,towns=[],lastPeriod=null,dirty=false;
const grid=L.layerGroup().addTo(map), mainCity=new Set(['北京','上海','四川','新疆','广东','湖北','西藏','黑龙江','陕西','青海','山东','云南','甘肃','台湾','内蒙古','辽宁']);
map.createPane('graticules');map.getPane('graticules').style.cssText='z-index:320;pointer-events:none';
const gridRenderer=L.canvas({pane:'graticules',padding:.35});
function niceStep(raw){const factor=10**Math.floor(Math.log10(Math.max(raw,1e-9)));return ([1,2,2.5,5,10].find(f=>f>=raw/factor)||10)*factor}
function gridLabel(v,step,axis){return (+v.toFixed(Math.min(6,Math.max(0,Math.ceil(-Math.log10(step))+1))))+'°'+(axis==='x'?(v>=0?'E':'W'):(v>=0?'N':'S'))}
function drawGrid(){grid.clearLayers();if(!map._loaded)return;const z=map.getZoom();txt('zoomText',`Z ${z.toFixed(2)}`);if(!$('gridToggle').checked)return;
 const size=map.getSize(),step=niceStep(96*360/(256*2**z)),b=map.getBounds(),w=b.getWest(),e=b.getEast(),n=Math.min(84,b.getNorth()),s=Math.max(-84,b.getSouth());
 const line={renderer:gridRenderer,interactive:false,weight:.8,opacity:.5,color:'#91b5c4'};
 const label=(pt,v)=>L.marker(pt,{interactive:false,keyboard:false,icon:L.divIcon({className:'gridNumber',iconSize:[80,15],iconAnchor:[-4,17],html:v})}).addTo(grid);
 for(let i=Math.ceil(w/step);i<=Math.floor(e/step);i++){const x=i*step;L.polyline([[s,x],[n,x]],line).addTo(grid);const px=map.latLngToContainerPoint([0,x]).x;if(px>70&&px<size.x-53)label(map.containerPointToLatLng([px,size.y-21]),gridLabel(x,step,'x'))}
 for(let i=Math.ceil(s/step);i<=Math.floor(n/step);i++){const y=i*step;L.polyline([[y,w],[y,e]],line).addTo(grid);const py=map.latLngToContainerPoint([y,w]).y;if(py>70&&py<size.y-55)label([y,w],gridLabel(y,step,'y'))}}
function citiesAtZoom(){names.clearLayers();if(!$('showNames').checked||!boundary)return;names.addLayer(boundary);const z=map.getZoom(),candidates=[],seen=new Set(),boxes=[],sz=map.getSize();
 for(const [n,p] of cities){if(z<4.75&&!mainCity.has(n))continue;let label=z<5?n:capitals[n]||n;candidates.push([label,p,false])}
 if(z>=5.5)for(const [n,y,x] of towns){if(n.length>6&&z<7.5)continue;candidates.push([n,[y,x],true])}
 for(const [n,p,minor] of candidates){if(seen.has(n))continue;let pt=map.latLngToContainerPoint(p),x=pt.x,y=pt.y,w=n.length*12+10;if(x<1||x>sz.x-w||y<12||y>sz.y-19)continue;
  let m=minor&&z<7?11:3;if(boxes.some(b=>x<b[2]+m&&x+w>b[0]-m&&y<b[1]+19+m&&y>b[1]-19-m))continue;
  boxes.push([x,y,x+w]);seen.add(n);L.marker(p,{interactive:false,keyboard:false,icon:L.divIcon({className:'city'+(minor?' minor':''),html:esc(n),iconAnchor:[2,9],iconSize:[w,18]})}).addTo(names)
 }}
map.on('moveend resize',()=>{drawGrid();citiesAtZoom()});$('gridToggle').onchange=drawGrid;
function setDirty(v){dirty=v;$('run').classList.toggle('dirty',dirty);layoutStatus()}
function layoutStatus(){
 const scope=area?`${area.r} km 范围`:'全国';txt('scopeHead',scope);txt('siteHead',site?coord(site):'未指定');$('siteHead').title=site?`${coord(site)} · WGS84`:'';
 if(statusData){const os=Object.values(statusData.orbits),valid=os.filter(o=>o.start<=now()&&o.end>=now()).length;txt('orbitHead',valid<2?`${valid} / 2 站覆盖`:$('signal').classList.contains('warn')?'OEM · 建议更新':'OEM · 已就绪');$('orbitHead').className=$('signal').classList.contains('warn')?'warning':'accent'}
 let m=filtered.filter(e=>e.body==='moon').length;
 txt('mapName',active?`${stName[active.station]}${bodyName[active.body]} · ${date(active.start)} ${tm(active.start)}`:`${scope}凌越带分布`);
 txt('mapDesc',active?`${active.regions.map(short).join(' → ')}  /  ${active.sim?'调相模拟':active.lights.map(i=>light[i]).join('、')}`:`${lastPeriod?date(lastPeriod[0])+' 至 '+date(lastPeriod[1])+'  ·  ':''}凌日 ${filtered.length-m} 条　凌月 ${m} 条　/　${site?'已设机位':'未设机位'}`);
 show('returnDetail',!!active&&$('detail').hidden);$('toggleSide').classList.toggle('active',!$('sidebar').hidden);$('toggleSide').setAttribute('aria-expanded',String(!$('sidebar').hidden));
 if(!busy||lastPeriod)txt('jobStatus',dirty?'搜索条件已修改，按 F5 重新计算。':busy?'正在计算凌越带…':`${filtered.length} 条带段　/　已选 ${chosen.size} 条${active?'　/　'+active.station+' '+bodyName[active.body]:''}${burn?'　/　调相模拟':''}`);
 $('jobStatus').className=dirty?'changed':'';txt('tip',mode==='box'?'拖出矩形后松开以放大':mode==='pick'?'点击地图设置观测机位':'拖动平移 · 滚轮缩放 · Esc 取消选点');
 const label={band:'沿线剖面图',site:'日月面轨迹图',ridge:'山脊线图',wx:'气象专题图'}[tab];html('detailPicture',icon('photo')+'导出'+label)
}
on('pan',()=>setMode(''));on('toggleSide',()=>{let open=$('sidebar').hidden;autoHidden=false;show('sidebar',open);if(active&&innerWidth<1200)show('detail',!open);map.invalidateSize();layoutStatus()});
on('returnDetail',()=>{if(active){if(innerWidth<1200)show('sidebar',false);show('detail');map.invalidateSize();layoutStatus()}});
function chosenOrDefault(){const arr=events.filter(e=>chosen.has(e.id));return arr.length?arr:active?[active]:filtered}
on('exportData',()=>{let arr=chosenOrDefault();if(arr.length)exportDialog(arr);else toast('请先搜索凌越带。')});
for(let id of ['moon','sun','ISS','CSS','from','days','radius','minAlt'])$(id).addEventListener('change',()=>setDirty(true));$('searchOrigin').addEventListener('click',()=>setDirty(true));
document.addEventListener('keydown',ev=>{if($('modal').open||ev.ctrlKey||ev.altKey||ev.metaKey)return;if(ev.key==='F5'){ev.preventDefault();search()}if(ev.key==='F1'){ev.preventDefault();help()}});
window.addEventListener('resize',()=>{if(innerWidth<1200&&active&&!$('detail').hidden&&!$('sidebar').hidden){show('sidebar',false);autoHidden=true}layoutStatus()});
const observer=new MutationObserver(()=>{if(!busy)layoutStatus()});observer.observe($('wait'),{attributes:true,attributeFilter:['hidden']});
