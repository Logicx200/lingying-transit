// Run with Node 22+; tests the actual static worker in an isolated VM, with no network calls.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../docs/static');
const ctx={crypto:globalThis.crypto,Response,TextDecoder,TextEncoder,console,Uint8Array,fetch:async f=>new Response(fs.readFileSync(path.resolve(root,f.split('?')[0]))),importScripts:(...names)=>names.forEach(load)};
ctx.self=ctx;vm.createContext(ctx);
function run(code){return vm.runInContext(code,ctx)}
function load(name){run(fs.readFileSync(path.join(root,name),'utf8'))}
load('engine.js');load('compare-math.js');
async function test(){
 const synthetic=run(`(()=>{const pts=Array.from({length:9},(_,i)=>[0,(i-4)*.01,100+i]);const raw={pad:3,points:pts.map(p=>[.001,p[1]-.02,p[2]]),orbit:pts.map(()=>[0,0,0,0])};return PathDelta.stats({path:pts.slice(3,6).map(p=>[...p,-.02,p[1],.02,p[1]])},raw)})()`);
 assert.equal(synthetic.n,3);assert.ok(Math.abs(synthetic.rows[1].lag-2)<1e-6);assert.ok(Math.abs(synthetic.rows[1].lateral+.110574)<.00001);assert.ok(synthetic.rows[1].same>2);
 const actual=await run(`(async()=>{let s=await run('status'),db=await run('tle',{action:'status'}),checks=[];
 for(const k of ['ISS','CSS']){let tle=db.items[k],o=s.orbits[k];if(!tle)continue;
 let start=Math.max(o.start,s.skyFrom,tle.epoch-86400),end=Math.min(o.end,s.skyTo,tle.epoch+86400*2);if(end-start<3600)continue;
 let out=await run('search',{from:start,to:end,targets:['sun','moon'],stations:[k],minAlt:5});
 for(let b of ['sun','moon']){let e=out.events.find(t=>t.body===b&&t.path.length>50);if(!e)continue;
 let p=e.path[Math.floor(e.path.length/2)],arg={version:e.version,demVersion:0,tle:tle.id,body:b,station:k,start:e.start,end:e.end},d=await run('site',{...arg,lat:p[0],lon:p[1],camera:1.6}),q=await run('compare',{...arg,times:e.path.map(v=>v[2])}),site=await run('compare',{...arg,site:d.site});let z=PathDelta.stats(e,q);
 checks.push({station:k,body:b,rows:z.rows.length,covered:z.n,valid:z.rows.every(v=>v.orbit.every(Number.isFinite)),sameSite:!!site.site&&Number.isFinite(site.site.offset)})}}
 return checks})()`);
 for(const c of actual){console.log(c);assert.ok(c.valid&&c.rows>0)}
 console.log('PASS: time displacement and ground offset are distinct;',actual.length,'real test cases in shared window.');
}
test().catch(e=>{console.error(e);process.exitCode=1});
