const Draw=(()=>{let target=null;
 const image=new Image();let pixels=null;image.onload=()=>{let c=document.createElement('canvas');c.width=image.width;c.height=image.height;let x=c.getContext('2d',{willReadFrequently:true});x.drawImage(image,0,0);pixels=x.getImageData(0,0,c.width,c.height).data}; image.src='./static/moon.jpg';
 function context(id,w,h){const c=target||document.getElementById(id);if(!c)return;let factor=target?8:2;c.width=w*factor;c.height=h*factor;const g=c.getContext('2d');g.scale(factor,factor);g.fillStyle='#f8fafc';g.fillRect(0,0,w,h);g.font='11px Segoe UI,Microsoft YaHei';return g}
 function line(g,arr,color,width=1,dash=[]){g.beginPath();arr.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y));g.lineWidth=width;g.strokeStyle=color;g.setLineDash(dash);g.stroke();g.setLineDash([])}
 function text(g,s,x,y,color='#46677d',align='left'){g.fillStyle=color;g.textAlign=align;g.fillText(s,x,y)}
 function circle(g,x,y,r,fill,stroke){g.beginPath();g.arc(x,y,r,0,2*Math.PI);if(fill){g.fillStyle=fill;g.fill()}if(stroke){g.strokeStyle=stroke;g.lineWidth=1;g.stroke()}}
 function along(ev,i){const g=context('along',320,126);if(!g)return;const ps=ev.path,x=j=>32+276*j/(ps.length-1),y=alt=>101-79*alt/90;
 for(let a of [0,30,60,90]){line(g,[[32,y(a)],[308,y(a)]],'#d4e0ea');text(g,a+'°',24,y(a)+4,'#527089','right')}
 let p=ps.map((v,j)=>[x(j),y(v[7])]);g.beginPath();g.moveTo(32,101);p.forEach(a=>g.lineTo(...a));g.lineTo(308,101);g.closePath();let grad=g.createLinearGradient(0,14,0,105);grad.addColorStop(0,'#2c78b954');grad.addColorStop(1,'#2c78b907');g.fillStyle=grad;g.fill();line(g,p,'#1c69ad',1.65);
 for(let j=0;j<ps.length;j++){g.fillStyle=['#59738e','#945995','#ef9536'][ps[j][10]];g.fillRect(x(j),109,Math.max(1,276/(ps.length-1)),4)}
 line(g,[[x(i),13],[x(i),114]],'#3e576a',1,[3,3]);circle(g,...p[i],3.5,'#fff','#145c99');text(g,'高度角',34,14)}
 function disk(d,flip=false){const g=context('disk',320,320);if(!g)return;const isMoon=d.body==='moon',R=111,c=160,inv=flip?-1:1;
 if(isMoon&&!pixels&&!image.complete){image.addEventListener('load',()=>{if(g.canvas.isConnected)disk(d,flip)},{once:true});return}
 let temp=document.createElement('canvas');temp.width=temp.height=512;let ctx=temp.getContext('2d'),data=ctx.createImageData(512,512),a=data.data;
 const mul=(row,x,y,z)=>row[0]*x+row[1]*y+row[2]*z;
 for(let j=0;j<512;j++)for(let i=0;i<512;i++){
   const x=inv*((i+.5)/256-1),y=inv*(1-(j+.5)/256),z2=1-x*x-y*y;if(z2<0)continue;let z=Math.sqrt(z2),p=(j*512+i)*4;
   if(isMoon){const [X,Y,Z]=d.axes,lon=Math.atan2(mul(Y,x,y,z),mul(X,x,y,z)),lat=Math.asin(Math.min(1,Math.max(-1,mul(Z,x,y,z)))),sx=Math.floor((lon/(Math.PI*2)+.5)*image.width)%image.width,sy=Math.min(image.height-1,Math.floor((.5-lat/Math.PI)*image.height)),offset=4*(sy*image.width+sx);let light=mul(d.illumination,x,y,z);let m=light>0?.28+.92*Math.pow(light,.35):.13;
    for(let n=0;n<3;n++){const gray=pixels?pixels[offset+n]:160;a[p+n]=Math.max(9,Math.min(254,(gray*.98+5)*m+(n===2?6:0)))}
   }else{let v=.43+.57*z;a[p]=255*Math.pow(v,.45);a[p+1]=209*v;a[p+2]=106*v*v}
   a[p+3]=255;
 }
 ctx.putImageData(data,0,0);g.drawImage(temp,c-R,c-R,2*R,2*R);circle(g,c,c,R,null,'#8595a6');
 const at=([x,y])=>[c+x*R*inv,c-y*R*inv];let path=d.track.map(at),color=d.duration?'#0b61b0':'#b53c1c';
 for(let t=0;t<360;t+=30){let a=t*Math.PI/180,bx=Math.cos(a),by=Math.sin(a);line(g,[[c+bx*(R+4),c+by*(R+4)],[c+bx*(R+9),c+by*(R+9)]],'#7991a3')}
 if(d.offset<1.36){line(g,path,'#ffffffea',3.9);line(g,path,color,1.7,d.duration?[]:[5,3]);if(d.contacts.length){const b=d.contacts.map(at);b.forEach(([x,y],i)=>{circle(g,x,y,4.4,i?'#aa3081':'#168252','#ffffff');text(g,i?'出':'入',x+(x-c)*.15,y+(y-c)*.15+4,i?'#aa3081':'#148050','center')});let ang=Math.atan2(b[1][1]-b[0][1],b[1][0]-b[0][0]);g.save();g.translate(...at(d.mid));g.rotate(ang);g.fillStyle='#fca634';g.strokeStyle=color;g.lineWidth=1.5;g.beginPath();g.moveTo(7,0);g.lineTo(-5,-5);g.lineTo(-3,0);g.lineTo(-5,5);g.closePath();g.fill();g.stroke();g.restore()}}
 else text(g,'轨迹在画幅外',160,296,'#a35a27','center');
 text(g,flip?'↓ 地平':'↑ 天顶',160,18,'#40637e','center');text(g,flip?'方位角 −':'方位角 +',310,18,'#41657d','right');text(g,`${d.diameter.toFixed(1)}′`,10,307);if(isMoon)text(g,`照明 ${(d.fraction*100).toFixed(1)}%`,310,307,'#46677d','right');
 }
 function horizon(d){let g=context('skyline',320,212);if(!g)return;let h=d.horizon,ps=h.ridge,a=h.angles,w=a.at(-1)-a[0],low=Math.min(-1,Math.floor(Math.min(...ps))),high=Math.max(2,Math.ceil(Math.max(...ps)+.5),d.alt<=Math.max(6,Math.max(...ps)+4)?d.alt+1:2);let y=v=>181-154*(v-low)/(high-low);let x=i=>34+275*i/(ps.length-1);
 for(let j=0;j<5;j++){let v=low+j*(high-low)/4;line(g,[[34,y(v)],[309,y(v)]],'#d7e1e7');text(g,v.toFixed(1)+'°',30,y(v)+4,'#607992','right')}
 let points=ps.map((v,i)=>[x(i),y(v)]);g.beginPath();g.moveTo(34,181);points.forEach(p=>g.lineTo(...p));g.lineTo(309,181);g.closePath();g.fillStyle='#e6d5b8';g.fill();line(g,points,'#8b5429',1.6);line(g,[[34,y(0)],[309,y(0)]],'#597a96',1,[3,4]);
 for(let j=0;j<=4;j++){let v=(a[0]+w*j/4+360)%360;text(g,v.toFixed(0)+'°',34+275*j/4,201,'#58758b',j===4?'right':j===0?'left':'center')}
 const cx=x((ps.length-1)/2);line(g,[[cx,22],[cx,183]],'#2464ab',1,[3,3]);let cy=y(d.alt);if(cy>23&&cy<182){let r=d.diameter/120;g.beginPath();g.ellipse(cx,cy,Math.max(2,275*r/w/Math.max(.05,Math.cos(d.alt*Math.PI/180))),Math.max(2,154*r/(high-low)),0,0,2*Math.PI);g.fillStyle='#ffac46';g.fill();g.strokeStyle='#d17528';g.stroke()}text(g,(d.alt>high?'↑ 超出纵轴 · ':'')+'目标 '+d.alt.toFixed(2)+'°',cx,15,'#155e94','center');circle(g,cx,y(h.height),3,'#135a95');
 }
 return {along,disk,horizon,async view(k,d,i){if(k==='disk')await image.decode();target=document.createElement('canvas');try{if(k==='disk')disk(d,i);else if(k==='along')along(d,i);else horizon(d);return target}finally{target=null}}}
})();
