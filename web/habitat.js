// Each coordinate is a physical pixel of the landscape, scaled with nearest-neighbour rendering.
const W = 360, H = 154;
function seedRandom(seed) {
  return () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
}
function terrain(c, points, color) {
  c.fillStyle = color;
  for (let i=1;i<points.length;i++) {
    const [a,y] = points[i-1], [b,z] = points[i];
    for (let x=a;x<b;x+=2) {
      const top = Math.round((y+(z-y)*(x-a)/(b-a))/2)*2;
      c.fillRect(x,top,2,H-top);
    }
  }
}
function pine(c,x,y,s,far) {
  const rect=(dx,dy,w,h,color)=>{c.fillStyle=color;c.fillRect(x+dx*s,y+dy*s,w*s,h*s);};
  const dark=far?'#244259':'#193e4c', mid=far?'#406178':'#386774', snow=far?'#7794a4':'#b3d4d7';
  rect(-1,-5,3,5,dark);
  for(const [top,w,h] of [[-24,4,9],[-19,6,10],[-13,9,11]]) {
    for(let i=0;i<h;i++) {
      const half=Math.floor((i+1)*w/h);
      rect(-half,top+i,half*2+1,1,dark);
      if (half>1) rect(-half,top+i,half,1,mid);
      if (i%4<2) rect(-half,top+i,Math.max(1,Math.floor(half*.85)),1,snow);
    }
  }
}
function scenery() {
  const base=document.createElement('canvas');base.width=W;base.height=H;
  const c=base.getContext('2d'); const rand=seedRandom(818);
  const sky=c.createLinearGradient(0,0,0,116);
  sky.addColorStop(0,'#111c36');sky.addColorStop(.56,'#28435a');sky.addColorStop(1,'#638693');
  c.fillStyle=sky;c.fillRect(0,0,W,H);
  // A low arctic glow with dithered edges.
  for(let x=0;x<W;x+=2) {
    const ridge=30+13*Math.sin(x/45)+7*Math.sin(x/23);
    for(let j=0;j<29;j+=2) {
      c.fillStyle='rgba(102,211,176,'+(.105*(1-j/30)*(0.3+0.7*Math.abs(Math.sin(x/30))))+')';
      c.fillRect(x,Math.round(ridge-j),2,5);
    }
  }
  for(let i=0;i<140;i++) {
    const x=Math.floor(rand()*W),y=Math.floor(rand()*88);
    c.fillStyle=['#60808f','#91a7ac','#ccd7ce'][i%3];c.fillRect(x,y,1,1);
    if(i%25===0){c.fillRect(x-1,y,3,1);c.fillRect(x,y-1,1,3);}
  }
  const moon=['    #####    ','  #########  ',' ########### ',' ########### ','#############','#############','#############',' ########### ',' ########### ','  #########  ','    #####    '];
  moon.forEach((row,y)=>[...row].forEach((p,x)=>{if(p==='#'){c.fillStyle=y>7?'#d2dfcf':'#f5efd1';c.fillRect(256+x,18+y,1,1);}}));
  terrain(c,[[0,89],[23,76],[37,82],[69,56],[96,81],[126,63],[147,79],[179,60],[206,78],[239,58],[267,79],[305,51],[349,76],[360,70]],'#4d697a');
  terrain(c,[[0,90],[36,86],[71,62],[80,73],[91,77],[104,90],[130,73],[153,93],[184,72],[211,89],[243,67],[264,87],[309,58],[331,75],[360,84]],'#3b576d');
  terrain(c,[[0,68],[47,89],[76,79],[112,101],[150,87],[181,101],[237,81],[274,94],[318,74],[360,84]],'#304b60');
  for(let i=0;i<62;i++) pine(c,i*6+Math.floor(rand()*4),103+Math.floor(rand()*6),.45+rand()*.6,true);
  terrain(c,[[0,98],[46,107],[93,105],[143,111],[212,100],[260,105],[300,99],[360,100]],'#92b6c4');
  terrain(c,[[0,111],[53,113],[118,110],[165,116],[220,107],[284,109],[333,104],[360,106]],'#d0dfe0');
  for (const [x,y,s] of [[13,112,1.7],[33,111,1.2],[51,110,.78],[80,109,.62],[293,105,.8],[319,107,1.38],[347,111,2.05],[361,109,1.55]]) pine(c,x,y,s,false);
  terrain(c,[[0,117],[45,120],[87,116],[138,119],[191,112],[238,117],[294,110],[337,115],[360,112]],'#e1eae6');
  terrain(c,[[0,134],[38,128],[99,134],[157,125],[215,130],[263,122],[309,128],[360,119]],'#c1d8de');
  terrain(c,[[0,144],[57,136],[111,140],[166,133],[237,138],[295,130],[360,136]],'#d8e6e5');
  for(let i=0;i<122;i++) { c.fillStyle=i%3?'#afc9d1':'#edf0df';c.fillRect(Math.floor(rand()*W),118+Math.floor(rand()*36),1+Math.floor(rand()*4),1); }
  return base;
}
const colors={X:'#203341',S:'#9abfca',I:'#c8e0df',W:'#eef2df',L:'#fff9dc',C:'#eeae92',N:'#e88d42',O:'#bb683b',K:'#293440',A:'#b6414c',R:'#ea6661',P:'#fe9b83',T:'#274b56',M:'#7da8ad',B:'#855540',D:'#5b4140',H:'#547f83'};
const sprite=[
'             LLLL             ',
'            LWWWWI            ',
'            IWWWWI            ',
'          XXXXXXXX            ',
'         XARRRRRRAX           ',
'        XARRPRRARRAX          ',
'        XARRPRRARRAX          ',
'       XARRRPRRARRRAX         ',
'      XAAAAARRAAAAAAX         ',
'      XPRRPRRRPRRRRAX         ',
'       XXXXXXXXXXXXX          ',
'        XIXLWWWWWISX          ',
'       XILLLWWWWWWISX         ',
'       XLLLKWWWWKWWIX         ',
'       XWWKKWWWWKKWIX         ',
'       XIWCWWNNNNWCIX         ',
'        XIWWWONWWISX          ',
'        XSIWKWKWWISX          ',
'   BD    XSIWWWWISX     B D   ',
' D  BD  XAAAAARRAAAX   BBD    ',
'  DBBD XRRPRRRPRRRRAX BD      ',
'    DBBXARRRRAAARRAAXBD       ',
'      BXXIWWWISXRRAXBD        ',
'       XILWWWWWXRRAX          ',
'      XILLLWWWWXRPAX          ',
'     XILLLLWWKKWXARX          ',
'     XILLLWWWKKWXAAX          ',
'    XSILLLWWWWWWWISX          ',
'    XSILLWWWWWWWWIISX         ',
'    XSIWWWWWWKKWWIISX         ',
'    XSIWWWWWWKKWWISXX         ',
'     XSIIWWWWWWWISSX          ',
'      XSSIIIIIISSSX           ',
'       XXSSSSSSSXX            ',
'         XXXXXXX              '];
export function createHabitat(canvas) {
  canvas.width=W;canvas.height=H;
  const c=canvas.getContext('2d'), bg=scenery();
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let state='cozy',pokeUntil=0,frame=0;
  function draw(t) {
    c.drawImage(bg,0,0);
    c.fillStyle='#a2bfc8';c.fillRect(155,129,49,3);c.fillRect(162,132,33,2);
    const lift=!reduced.matches && t<pokeUntil? Math.floor(6*Math.abs(Math.sin((pokeUntil-t)/150))):0;
    const squat=state==='hot'?1.68:2;
    const baseY=131-lift-Math.ceil(sprite.length*squat);
    sprite.forEach((row,y)=>[...row].forEach((p,x)=>{
      if(!colors[p])return;
      c.fillStyle=colors[p];
      if(state==='hot' && y===17 && (x===12||x===14)) c.fillStyle=colors.W;
      c.fillRect(151+x*2,baseY+Math.floor(y*squat),2,Math.ceil(squat));
    }));
    if(state==='hot') {
      c.fillStyle='#6eaaba';c.fillRect(194,93,2,4);c.fillRect(193,96,4,2);
      c.fillStyle='#608491';c.fillRect(202,99,2,4);
    }
    const phase=reduced.matches?0:t/210;
    for(let i=0;i<36;i++) {
      const x=Math.floor((i*67+Math.sin(phase/10+i)*3+W)%W),y=Math.floor((i*23+phase*(.3+i%3*.12))%H);
      c.fillStyle=i%3?'#c3d4d5':'#f2efdb';c.fillRect(x,y,1,1);
    }
  }
  function animate(t) {
    if(!document.hidden && (t-frame>115 || t<pokeUntil)){draw(t);frame=t;}
    requestAnimationFrame(animate);
  }
  draw(0);requestAnimationFrame(animate);
  return {setMood(m){state=m;},poke(){pokeUntil=performance.now()+720;}};
}
