import test from 'node:test';
import assert from 'node:assert/strict';
import {DemoStation} from '../public/station/demo.js';
import {sendDiaryTick} from '../integrations/trigger/diary.js';
function tick(s,n){for(let i=0;i<n;i++)s.advance(s.now+2000);}
test('demo spike pauses and recovers once; a new spike can be replayed',()=>{
  const s=new DemoStation(120000);
  s.action('heat');tick(s,1);assert.equal(s.paused,true);
  tick(s,3);assert.equal(s.paused,false);assert.equal(s.heat,0);
  assert.deepEqual(s.events.filter(e=>e.kind==='repair').map(e=>e.title),['Diary resumed','Diary paused']);
  s.action('heat');assert.ok(s.heat);
});
test('manual fix requires sustained pressure and recovery runs when auto-fix is off',()=>{
  const s=new DemoStation(120000);s.action('auto-off');s.action('heat');
  assert.match(s.action('fix'),/Checking/);tick(s,2);assert.equal(s.paused,false);
  s.action('fix');assert.equal(s.paused,true);tick(s,3);assert.equal(s.paused,false);
});
test('bot authenticates to VM proxy and diary separately; reports pause as a normal outcome',async()=>{
  const result=await sendDiaryTick(new Date(185000),{FROSTBYTE_URL:'https://example.test',FROSTBYTE_DIARY_KEY:'test-diary',EXE_VM_TOKEN:'test-proxy'},async(url,opts)=>{
    assert.equal(url.href,'https://example.test/api/diary');assert.equal(opts.redirect,'error');
    assert.equal(opts.headers['X-Frostbyte-Key'],'test-diary');assert.equal(opts.headers['X-Frostbyte-Minute'],'3');
    assert.equal(opts.headers['X-Exedev-Authorization'],'Bearer test-proxy');
    return Response.json({message:'Diary paused'});
  });
  assert.deepEqual(result,{message:'Diary paused'});
});
test('bot rejects HTTP, unexpected auth redirects and scheduler misconfiguration',async()=>{
  await assert.rejects(sendDiaryTick(new Date(),{FROSTBYTE_URL:'http://example.test',FROSTBYTE_DIARY_KEY:'k'}),/HTTPS/);
  const env={FROSTBYTE_URL:'https://example.test',FROSTBYTE_DIARY_KEY:'k'};
  await assert.rejects(sendDiaryTick(new Date(),env,async()=>new Response('',{status:401})),/401/);
  await assert.rejects(sendDiaryTick(new Date(),env,async()=>Response.json({message:'Local scheduler owns the diary'})),/FROSTBYTE_DIARY/);
});
