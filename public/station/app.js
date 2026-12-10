import {stationMode, hasVM} from './config.js';
import {DemoStation} from './demo.js';
import {createHabitat} from './habitat.js';

const $ = id => document.getElementById(id);
const icons={
 pet:'<path d="M5 6h14v12H5z M8 3v3m8-3v3m-7 6h1m4 0h1m-6 3h5"/>',
 pulse:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',
 heart:'<path d="M20.4 5.6a5.1 5.1 0 0 0-7.2 0L12 6.9l-1.2-1.3a5.1 5.1 0 0 0-7.2 7.2L12 21l8.4-8.2a5.1 5.1 0 0 0 0-7.2Z"/>',
 wrench:'<path d="M20.5 4.3a6.2 6.2 0 0 1-7.8 7.8L6 19a2 2 0 1 1-3-3l7-6.8a6.2 6.2 0 0 1 7.8-7.8l-4 4L16.5 8z"/>',
 bolt:'<path d="m13 2-9 12h7l-1 8 10-13h-7z"/>',log:'<path d="M5 3h14v18H5z M8 7h8m-8 4h8m-8 4h5"/>',
 server:'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M6 6.5h1m-1 11h1"/>',
 cpu:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M10 2v4m4-4v4m-4 12v4m4-4v4M2 10h4m-4 4h4m12-4h4m-4 4h4"/><rect x="9" y="9" width="6" height="6"/>',
 ram:'<path d="M2 6h20v11H2z M5 9v4m4-4v4m4-4v4m4-4v4M5 17v3m4-3v3m4-3v3m4-3v3"/>',
 disk:'<path d="m3 14 3-9h12l3 9v4H3z M3 14h18m-5 2h2"/>',uptime:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>'
};
function icon(name){return '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">'+icons[name]+'</svg>';}
document.querySelectorAll('i[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon));
const metrics=[['cpu','CPU load','#9ce0c1'],['ram','Memory','#b5a4db'],['disk','Disk usage','#e5bd84'],['uptime','Uptime','#8abbd0']];
for(const [key,label,color] of metrics) {
  const row=document.createElement('div');row.className='metric';row.style.setProperty('--accent',color);
  row.innerHTML='<span class="metric-label">'+icon(key)+label+'</span><svg class="chart" viewBox="0 0 100 26" preserveAspectRatio="none" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg><span class="metric-value">—</span>';
  row.id='row-'+key;$('vitals').append(row);
}
$('globe-link').hidden=!hasVM;
$('demo-link').hidden=!hasVM;
if (stationMode==='demo') { $('demo-link').textContent='Live station'; $('demo-link').href=location.pathname; }
const habitat=createHabitat($('land'));
const demo=stationMode==='demo'?new DemoStation():null;
let state=null,key='',pending=null,busy=false,reading=false,offline=false,petUntil=0,lastLog='';
const timeFmt=new Intl.DateTimeFormat('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit',timeZone:'UTC',hour12:false});
function updateClock(){ $('clock').textContent=timeFmt.format(new Date()).slice(0,5)+' UTC'; }
updateClock();setInterval(updateClock,10000);
function drawEvents(el,events,full) {
  const nodes=events.map(e=>{
    const li=document.createElement('li'), dot=document.createElement('span'), body=document.createElement('div'), title=document.createElement('strong'), when=document.createElement('time');
    dot.className='pin '+e.kind;title.textContent=e.title;body.append(title);
    if(full){const p=document.createElement('p');p.textContent=e.detail;body.append(p);}
    when.className='time';when.dateTime=e.at;when.textContent=timeFmt.format(new Date(e.at));
    when.title=e.at;li.append(dot,body,when);return li;
  });
  if(!nodes.length){const li=document.createElement('li');li.className='empty';li.textContent='No matching events yet.';nodes.push(li);}
  el.replaceChildren(...nodes);
}
function logs(){
  if(!state)return;
  const sig=state.events[0]?.at+':'+state.events[0]?.id+':'+$('filter').value;
  if(sig===lastLog)return;lastLog=sig;
  drawEvents($('recent-list'),state.events.slice(0,3),false);
  drawEvents($('all-events'),state.events.filter(e=>$('filter').value==='all'||e.kind===$('filter').value),true);
}
function formatUptime(s) {
  if(s>=86400)return [Math.floor(s/86400)+'d '+Math.floor(s%86400/3600),'h'];
  if(s>=3600)return [Math.floor(s/3600)+'h '+Math.floor(s%3600/60),'m'];
  if(s>=60)return [String(Math.floor(s/60)),'m'];
  return [String(s),'s'];
}
function drawVitals(hist) {
  for(const [key] of metrics){
    const row=$('row-'+key),v=row.querySelector('.metric-value');
    if(!hist.length||hist.at(-1)[key]==null){v.textContent='—';row.querySelector('path[fill="none"]').setAttribute('d','');continue;}
    const m=hist.at(-1);
    const [n,u]=key==='uptime'?formatUptime(m[key]):[String(Math.round(m[key])),'%'];
    const small=document.createElement('small');small.textContent=u;v.replaceChildren(n,small);
    const points=hist.slice(-45),values=points.map(p=>p[key]).filter(Number.isFinite);
    const min=Math.min(...values),max=Math.max(...values);
    const scale=key==='uptime'?Math.max(max-min,1):Math.max(20,max-min+4);
    const path=values.map((x,i)=>(i?'L':'M')+(i*100/Math.max(1,values.length-1)).toFixed(1)+' '+(key==='uptime'?24-(x-min)/scale*20:13-((x-(min+max)/2)/scale)*22).toFixed(1)).join(' ');
    row.querySelector('.chart path').setAttribute('d',path);
  }
}
function render() {
  const hist=state?.history??[], m=hist.at(-1);
  const stale=offline||(!demo&&m&&Date.now()-Date.parse(m.at)>10000);
  const valid=Boolean(m&&!stale);
  const hot=valid&&(m.cpu>=80||state.paused);
  const storage=valid&&m.disk>=85,memory=valid&&m.ram>=90;
  const mood=!valid?'Waiting':hot?'Melting':storage?'Crowded':memory?'Uneasy':m.cpu>=45?'Busy':'Cozy';
  $('mood').textContent=mood;$('mood').classList.toggle('warn',mood!=='Cozy');
  habitat.setMood(hot?'hot':'cozy');
  $('source').textContent=demo?'Demo mode':stale?'Connection lost':'Live station';
  $('cadence').textContent=stale?'Telemetry stale':'2s interval';
  $('host').textContent=state?.host??'Awaiting telemetry';
  if(Date.now()>petUntil)$('pet-message').textContent=!valid?'Waiting for fresh telemetry.':state.paused?'“Taking a breather while the server cools.”':hot?'“Phew. Is it getting warm in here?”':storage?'“The disk is getting a little crowded.”':memory?'“There’s not much memory to spare.”':mood==='Busy'?'“My little snow brain is working hard.”':'“Nice and frosty. Just how I like it.”';
  $('diagnosis').textContent=!valid?'Waiting for telemetry':state.paused?'Diary paused · monitoring recovery':hot?'High CPU detected':storage?'Disk space is running low':memory?'Memory use is high':'All systems comfortable';
  $('remedy').textContent=!valid?'The next healthy sample will refresh the station.':state.paused?'Diary work resumes after three readings at or below 55% CPU.':hot?'Two readings at or above 80% CPU qualify for a diary pause.':storage||memory?'Review the affected resource on the VM. Auto-fix handles sustained CPU load.':'Frostbyte can pause diary jobs when CPU stays high.';
  $('toggle').setAttribute('aria-checked',String(!!state?.auto));$('toggle').disabled=!valid||busy;
  $('fix').disabled=!valid||busy;$('heat').hidden=!demo;$('heat').disabled=!!demo&&(demo.heat>0||demo.paused);
  $('row-uptime').querySelector('.metric-label').lastChild.textContent=m?.uptimeSource==='app'?'App age':'Uptime';
  drawVitals(stale?[]:hist);logs();
}
async function refresh(){
  if(reading)return;reading=true;
  try{
    if(demo){state=demo;}
    else{
      const r=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(4500)});
      if(!r.ok)throw Error('offline');const next=await r.json();if(next.mode!=='live')throw Error('wrong station');state=next;
    }
    offline=false;
  }catch{offline=true;}finally{reading=false;render();}
}
function report(message){$('feedback').textContent=message;}
async function action(name){
  if(busy)return;
  if(demo){report(demo.action(name));render();return;}
  if(!key){pending=name;$('auth').showModal();$('operator-key').focus();return;}
  busy=true;render();
  try{
    const r=await fetch('/api/'+name,{method:'POST',headers:{'X-Frostbyte-Key':key},signal:AbortSignal.timeout(5000)});
    if(r.status===401){key='';report('Key rejected. Check the operator key configured on this VM.');return;}
    if(!r.ok)throw Error();
    report((await r.json()).message);await refresh();
  }catch{report('Could not confirm the change. Check the connection and refresh the station.');}
  finally{busy=false;render();}
}
$('toggle').onclick=()=>action(state.auto?'auto-off':'auto-on');$('fix').onclick=()=>action('fix');$('heat').onclick=()=>action('heat');
$('poke').onclick=async()=>{
  petUntil=Date.now()+4200;habitat.poke();
  if(demo){$('pet-message').textContent='“A snow hug! That made my day.”';return;}
  try {
    const r=await fetch('/api/poke',{method:'POST',signal:AbortSignal.timeout(4000)});
    if(!r.ok)throw Error();
    const {pokes}=await r.json();$('pet-message').textContent='“Brr! You rang?” · '+pokes+' shared '+(pokes===1?'poke':'pokes');
  }catch{$('pet-message').textContent='Frostbyte didn’t feel that. Try again in a moment.';}
};
$('cancel').onclick=()=>$('auth').close();
$('auth').addEventListener('close',()=>{$('operator-key').value='';pending=null;});
$('auth-form').onsubmit=e=>{e.preventDefault();const next=pending;key=$('operator-key').value.trim();$('auth').close();if(key&&next)action(next);};
$('filter').onchange=logs;
function route(){const log=location.hash==='#log';$('overview').hidden=log;$('log').hidden=!log;
  for(const [id,current] of [['nav-overview',!log],['nav-log',log]]){if(current)$(id).setAttribute('aria-current','page');else $(id).removeAttribute('aria-current');}
  window.scrollTo(0,0);
}
window.addEventListener('hashchange',route);route();refresh();
setInterval(()=>{if(demo)demo.advance();refresh();},2000);
