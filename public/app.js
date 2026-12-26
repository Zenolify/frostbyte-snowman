const $=id=>document.getElementById(id)
const esc=value=>String(value??'').replace(/[&<>"']/g,ch=>'&#'+ch.charCodeAt(0)+';')
const pct=n=>n==null?'—':Number(n).toFixed(1).replace(/\.0$/,'')+'%'
const bytes=n=>n==null?'—':n>=1e9?(n/1e9).toFixed(1)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':Math.round(n/1000)+' KB'
const rate=n=>n<1000?n+' B/s':bytes(n)+'/s'
const age=n=>n>=86400?Math.floor(n/86400)+'d '+Math.floor(n/3600%24)+'h':n>=3600?Math.floor(n/3600)+'h '+Math.floor(n/60%60)+'m':Math.floor(n/60)+'m '+Math.floor(n%60)+'s'
const time=t=>new Date(t).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})
const row=(title,info,end='')=>'<div class="row"><div><b>'+esc(title)+'</b><div class="sub">'+esc(info)+'</div></div>'+end+'</div>'
const tag=(s,cls='')=>'<span class="tag '+cls+'">'+esc(s)+'</span>'
let state, days=1, page, diagnostic, toastTimer, refreshTimer, chartTimer, failures=0
let requestId=0, currentRequest, activeChart
const fragments=new Map()
function update(id,html){
  if(fragments.get(id)===html)return
  fragments.set(id,html)
  $(id).innerHTML=html
}
async function api(path,body,signal){
  const res=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store',signal})
  if(!res.headers.get('Content-Type')?.includes('application/json'))throw Error('Request failed ('+res.status+')')
  const data=await res.json()
  if(!res.ok)throw Error(data.error||'Request failed')
  return data
}
function toast(msg){
  $('toast').textContent=msg
  $('toast').hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,5000)
}
function mode(s){
  const items=Object.values(s.services),v=s.vitals,o=s.settings
  if(items.some(i=>i.busy||i.incident.acted&&i.incident.since&&i.incident.until>Date.now()/1000+240))return ['fix','Checking recovery']
  if(v.cpuPercent>=o.cpu)return ['cpu','Working hard']
  if(v.memoryPercent>=o.ram)return ['ram','Memory is filling up']
  if(v.diskPercent>=o.disk)return ['disk','Running out of space']
  if(s.alerts.length||items.some(i=>i.ok===false))return ['warn','Needs attention']
  if(items.some(i=>i.activity.streams))return ['tv','Movie time']
  if(items.some(i=>i.activity.newAssets||i.activity.activeJobs))return ['camera','Sorting photos']
  if(s.recovery.resting||((new Date().getHours()<6||new Date().getHours()>=23)&&v.cpuPercent<10))return ['sleep','Resting']
  return ['coffee','Coffee break']
}
function details(item){
  const info=[item.detail]
  if(item.ms!=null)info.push(item.ms+' ms')
  const labels={streams:'streams',transcoding:'transcoding',assets:'photos & videos',newAssets:'new',activeJobs:'active jobs',failedJobs:'failed jobs',certificateDays:'days of TLS left',syncFailures:'sync errors'}
  for(const [k,v] of Object.entries(item.activity)){
    if(k==='spotifyConfigured')info.push(v?'Spotify configured':'Spotify setup needed')
    if(k==='storageBytes')info.push(bytes(v)+' used')
    if(k==='lastSync')info.push('Last sync '+new Date(v*1000).toLocaleString())
    if(k==='ageSeconds')info.push('Heartbeat age '+age(v))
    if(k==='jobsUnavailable')info.push('Job stats unavailable')
    if(labels[k])info.push(v+' '+labels[k])
  }
  return info.join(' · ')
}
function serviceStatus(item){
  if(item.maintenance && item.ok==null)return tag('Maintenance')
  if(item.ok==null)return tag('Waiting')
  return item.ok?tag('Online','good'):tag('Failed','bad')
}
function serviceDetails(item){
  const {outageSeconds,lastOutageSeconds}=item.incident
  const info=[details(item)]
  if(item.ok===false && outageSeconds!=null)info.push('Observed outage '+age(outageSeconds))
  if(item.maintenance && item.ok==null && outageSeconds>0)info.push('Observed outage before pause '+age(outageSeconds))
  if(lastOutageSeconds!=null)info.push('Last observed outage '+age(lastOutageSeconds))
  if(item.maintenanceWindow)info.push('Daily maintenance '+item.maintenanceWindow+' server time')
  return info.join(' · ')
}
function driveRow(letter,drive){
  if(drive.total==null || drive.free==null)return row(letter,'Fixed volume unavailable')
  const info=[bytes(drive.free)+' free of '+bytes(drive.total)]
  if(drive.disk!=null)info.push('Physical disk '+drive.disk)
  if(drive.readBps!=null && drive.writeBps!=null){
    info.push('Read '+rate(drive.readBps),'Write '+rate(drive.writeBps))
  }else info.push('Physical disk I/O unavailable')
  if('temperatureC' in drive)info.push(drive.temperatureC==null?'Temperature unavailable':drive.temperatureC+' °C')
  if('failurePredicted' in drive){
    const prediction=drive.failurePredicted
    info.push(prediction==null?'Failure prediction unavailable':prediction?'Failure predicted':'No failure predicted')
  }
  const used=drive.total>0?tag(pct(100*(drive.total-drive.free)/drive.total)+' used',drive.failurePredicted?'bad':''):''
  return row(letter,info.join(' · '),used)
}
function render(){
  const s=state,v=s.vitals,o=s.settings,p=s.progress,services=Object.entries(s.services)
  const stale=s.lastCheck&&Date.now()/1000-s.lastCheck>90
  const warnings=[...s.alerts,...services.filter(([,i])=>i.incident.since).map(([n])=>n+' incident')]
  if(!s.persisted)warnings.push('History write failed')
  if(stale)warnings.push('Service checks are stale')
  $('warning').hidden=!warnings.length
  $('warning').textContent=warnings.join(' · ')
  $('live').textContent=warnings.length?'Needs attention':'● Connected'
  $('live').className='tag '+(warnings.length?'bad':'good')
  document.body.dataset.theme=o.theme
  $('system').textContent=' · '+s.system
  if(page==='pet'){
    const [action,mood]=mode(s)
    if(document.activeElement!==$('theme'))$('theme').value=o.theme
    $('eyebrow').textContent=s.system.toUpperCase()+'  /  UP '+age(v.uptimeSeconds).toUpperCase()
    $('greeting').textContent=o.name+'’s '+({winter:'snow village',spring:'blossom garden',summer:'beach',autumn:'woodland',city:'server room'})[o.theme]
    $('mood').textContent=mood
    $('level').textContent='Lv '+(1+Math.floor(p.xp/60))+' · '+p.xp+' XP'
    scene.set(o,action)
    $('scene').setAttribute('aria-label',o.theme+' · '+o.name+' · '+mood)
    const metrics=[['Processor',v.cpuPercent,'CPU'],['Memory',v.memoryPercent,bytes(v.memoryTotal)+' total'],['Storage',v.diskPercent,bytes(v.diskFree)+' free']]
    $('cards').innerHTML=metrics.map(([n,value,sub])=>'<article><small>'+n.toUpperCase()+'</small><div class="metric">'+pct(value)+'</div><div class="track"><i style="width:'+(value||0)+'%"></i></div><div class="sub">'+sub+'</div></article>').join('')+
      '<article><small>NETWORK</small><div class="metric">↓ '+bytes(s.network[0])+'/s</div><div class="sub">↑ '+bytes(s.network[1])+'/s · All interfaces</div></article>'
    update('services',services.map(([n,i])=>row(n,details(i),serviceStatus(i))).join('')||'<p>No checks configured.</p>')
    update('notes',s.notes.map(i=>'<div class="row"><span>'+esc(i.text)+'</span><time>'+time(i.time)+'</time></div>').join(''))
    $('pokes').textContent=s.pokes+(s.pokes===1?' pet':' pets')
    $('streak').textContent=age(p.streak)+' healthy'
    update('medals',[['First hello',s.pokes],['One hour healthy',p.streak>=3600],['First rescue',p.rescues],['100 XP',p.xp>=100]].map(([title,won])=>tag((won?'✓ ':'')+title,won?'won':'')).join(''))
  }
  if(page==='monitor'){
    $('windows-storage').hidden=s.system!=='Windows'
    if(s.system==='Windows'){
      update('drives',Object.entries(s.drives||{}).map(([letter,drive])=>driveRow(letter,drive)).join('')||'<p>Drive readings unavailable.</p>')
    }
    update('checks',services.map(([n,i])=>row(n,serviceDetails(i),serviceStatus(i))).join('')||'<p>No checks configured.</p>')
    $('docker').textContent=s.docker
    update('containers',Object.entries(s.containers).map(([n,i])=>row(n,[i.status,i.cpu&&'CPU '+i.cpu,i.memory&&'RAM '+i.memory,i.network&&'Net '+i.network].filter(Boolean).join(' · '),tag(i.state,i.state==='running'?'good':''))).join('')||'<p>No container readings.</p>')
    update('peers',Object.entries(s.peers).map(([n,i])=>row(n,i?'CPU '+pct(i.cpu)+' · RAM '+pct(i.ram)+' · Disk '+pct(i.disk)+' · '+i.services+' online':'Unavailable')).join('')||'<p>Add local forwarded ports in home.json to monitor other servers.</p>')
    const kwh=o.watts*168/1000
    $('cost').textContent=o.watts&&o.tariff?kwh.toFixed(2)+' kWh · £'+(kwh*o.tariff/100).toFixed(2)+' per week at '+o.watts+' W and '+o.tariff+'p/kWh.':'Enter average power and your tariff for a weekly estimate.'
  }
  if(page==='developer'){
    $('checked').textContent=s.lastCheck?'Checked '+time(s.lastCheck*1000):'Starting'
    let actions=services.map(([n,i])=>{
      const r=i.incident
      const cooldown=Math.max(0,Math.ceil((r.until||0)-Date.now()/1000))
      return row(n+' · '+i.policy,details(i)+(r.since?' · '+r.fails+' failures · '+r.attempts+'/2 attempts':'')+(cooldown?' · wait '+age(cooldown):''),i.eligible?'<button data-recover="'+esc(n)+'">Review recovery</button>':tag(i.busy?'Working':r.since?'Incident':i.ok?'Online':'Checking'))
    }).join('')
    if($('actions').innerHTML!==actions)$('actions').innerHTML=actions
    $('daily').textContent=s.daily?s.daily.join(' · '):'Collecting first samples…'
    $('ask').elements.question.hidden=!s.model
    $('ask').querySelector('button').textContent=s.model?'Ask local AI':'Generate current report'
    $('demo').disabled=s.demo.active
    $('worker').textContent=s.recovery.message+' Demo '+s.demo.status+' · '+s.demo.queued+' queued.'
    update('queue',s.demo.completed.map(i=>row(i.job,i.result)).join(''))
    $('reportLink').hidden=!diagnostic?.reportAvailable
    $('trigger').textContent=diagnostic?.trigger?.status&&diagnostic.trigger.status!=='disabled'?'Trigger.dev · '+diagnostic.trigger.status+' '+(diagnostic.trigger.summary||''):''
    renderEvents()
  }
}
function renderEvents(){
  const filter=$('filter').value
  const all=filter==='pet'?[]:(state?.events||[]).map(([t,...a])=>[t*1000,...a])
  if(filter!=='home')for(const e of diagnostic?.events||[])all.push([Date.parse(e.time),e.source,e.title,e.detail])
  update('events',all.sort((a,b)=>b[0]-a[0]).map(([t,n,title,d])=>row(n+' · '+title,d,'<time>'+new Date(t).toLocaleString()+'</time>')).join('')||'<p>No matching events yet.</p>')
}
async function charts(){
  clearTimeout(chartTimer)
  activeChart?.abort()
  if(document.hidden || page!=='monitor')return
  const controller=activeChart=new AbortController()
  const selected=days
  let h
  try {h=await api('history?days='+selected,null,controller.signal)}
  catch(e){if(!controller.signal.aborted)toast(e.message);return}
  finally{
    if(activeChart===controller && !document.hidden && page==='monitor')chartTimer=setTimeout(charts,60000)
  }
  if(activeChart!==controller || page!=='monitor' || document.hidden || selected!==days)return
  const end=Date.now()/1000, start=end-selected*86400
  const date=t=>days===1?time(t*1000):new Date(t*1000).toLocaleDateString()
  $('charts').innerHTML=['CPU','Memory','Storage','Network'].map((name,index)=>{
    const sets=index===3?[4,5]:[index+1]
    const max=index===3?Math.max(1000,...h.points.flatMap(p=>[p[4],p[5]])):100
    const format=v=>index===3?bytes(v)+'/s':pct(v)
    const lines=sets.map((j,k)=>{
      const color=k?'#e17c34':'var(--blue)'
      let prev=0,d='',dots=''
      for(const p of h.points){
        if(p[j]==null)continue
        const x=4+392*(p[0]-start)/(end-start),y=114-108*p[j]/max
        d+=(p[0]-prev>days*490?'M':'L')+x+' '+y+' '
        prev=p[0]
        dots+='<circle cx="'+x+'" cy="'+y+'" r="2" fill="'+color+'"><title>'+date(p[0])+' · '+format(p[j])+'</title></circle>'
      }
      return '<path d="'+d+'" fill="none" stroke-width="2" stroke="'+color+'"/>'+dots
    }).join('')
    const values=sets.map(j=>format(h.points.at(-1)?.[j])).join(' ↑ ')
    return '<article><div class="line"><h2>'+name+'</h2><span>'+(index===3?'↓ ':'')+values+'</span></div><svg viewBox="0 0 400 120" role="img" aria-label="'+name+' over '+days+' days"><path d="M0 6H400 M0 60H400 M0 114H400" stroke="#dbe3ec"/>'+lines+'</svg><div class="axis"><span>'+date(start)+'</span><span>Scale 0 – '+format(max)+'</span><span>Now</span></div></article>'
  }).join('')
  update('availability',Object.entries(h.availability).map(([name,r])=>row(name,r.count+' checks · '+(r.latency==null?'No response':r.latency+' ms average'),tag(r.percent+'%',r.percent===100?'good':''))).join('')||'<p>Waiting for checks…</p>')
}
async function refresh(){
  clearTimeout(refreshTimer)
  currentRequest?.abort()
  const id=++requestId
  if(document.hidden)return
  const view=page, controller=currentRequest=new AbortController()
  const timeout=setTimeout(()=>controller.abort(),12000)
  try{
    const next=await api('state?view='+view,null,controller.signal)
    const diagnostics=view==='developer'?await api('diagnostics',null,controller.signal):null
    if(id!==requestId)return
    state=next
    diagnostic=diagnostics
    render()
    failures=0
  }catch(error){
    if(id!==requestId)return
    failures=Math.min(4,failures+1)
    $('live').textContent='Offline'
    $('live').className='tag bad'
    $('warning').hidden=false
    $('warning').textContent='Readings may be stale. '+error.message
  }finally{
    clearTimeout(timeout)
    if(id===requestId && !document.hidden){
      let normal=5000
      if(view==='monitor')normal=state?.docker==='Checking'?2000:15000
      if(view==='developer' && state?.demo?.active)normal=1000
      refreshTimer=setTimeout(refresh,failures?Math.min(60000,5000*2**failures):normal)
    }
  }
}
function syncView(){
  scene.visible(page==='pet' && !document.hidden)
  clearTimeout(chartTimer)
  activeChart?.abort()
  if(page==='monitor' && !document.hidden)charts()
  refresh()
}
function navigate(){
  page=['monitor','developer'].includes(location.hash.slice(1))?location.hash.slice(1):'pet'
  document.querySelectorAll('main section').forEach(s=>s.hidden=s.id!==page)
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+page))
  syncView()
  window.scrollTo(0,0)
}
async function submit(path,body={}){
  try{
    const result=await api(path,body)
    if(result.message&&path!=='ask')toast(result.message)
    await refresh()
    return result
  }catch(error){toast(error.message)}
}
$('period').onclick=e=>{
  if(!e.target.dataset.days)return
  days=Number(e.target.dataset.days)
  document.querySelectorAll('[data-days]').forEach(b=>b.classList.toggle('primary',Number(b.dataset.days)===days))
  charts().catch(err=>toast(err.message))
}
$('theme').onchange=e=>submit('settings',{theme:e.target.value})
$('poke').onclick=()=>{scene.pat();submit('poke')}
$('demo').onclick=()=>submit('demo')
$('light').onclick=e=>e.target.textContent=scene.daylight()
$('weather').onclick=e=>{
  const on=scene.weather()
  e.currentTarget.textContent=on?'Motion on':'Motion off'
  e.currentTarget.setAttribute('aria-pressed',String(on))
}
$('full').onclick=async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen();else await $('world').requestFullscreen()}
  catch{toast('Full screen is unavailable in this browser.')}
}
document.onfullscreenchange=()=>$('full').textContent=document.fullscreenElement?'Exit':'Full screen'
$('filter').onchange=renderEvents
$('actions').onclick=event=>{
  const name=event.target.dataset.recover
  if(name&&confirm('Start the stopped container or restart the running container for '+name+'? Active sessions may be interrupted.'))submit('recover',{name,confirm:true})
}
$('ask').onsubmit=async e=>{
  e.preventDefault()
  $('answer').textContent='Preparing report…'
  const result=await submit('ask',{question:$('ask').elements.question.value||'Summarise server health.'})
  $('answer').textContent=result?.message||'Report unavailable.'
}
function prefs(){
  if(!state)return
  const fields=$('prefs').elements
  fields.hat.innerHTML=Object.entries(state.hats).map(([n,x])=>'<option value="'+n+'" '+(x>state.progress.xp?'disabled':'')+'>'+n+' · '+x+' XP</option>').join('')
  for(const [k,v] of Object.entries(state.settings))if(fields.namedItem(k))fields.namedItem(k).value=v
  $('preferences').showModal()
}
$('edit').onclick=prefs
document.querySelectorAll('.limits').forEach(b=>b.onclick=prefs)
$('cancel').onclick=()=>$('preferences').close()
$('prefs').onsubmit=async e=>{
  e.preventDefault()
  const data=Object.fromEntries(new FormData(e.target))
  for(const k of ['cpu','ram','disk','watts','tariff'])data[k]=Number(data[k])
  if(await submit('settings',data))$('preferences').close()
  else alert('Could not save changes. Check the fields and try again.')
}
window.onhashchange=navigate
document.addEventListener('visibilitychange',syncView)
navigate()
