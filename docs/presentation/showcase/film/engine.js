const cv=document.getElementById('c'),x=cv.getContext('2d'),W=1664,H=690;
function fit(){const d=window.devicePixelRatio||1,s=Math.min(innerWidth/W,innerHeight/H);cv.width=innerWidth*d;cv.height=innerHeight*d;x.setTransform(s*d,0,0,s*d,(innerWidth-W*s)/2*d,(innerHeight-H*s)/2*d);}
addEventListener('resize',fit);fit();
const INK='#2B2A33',PAP='#F1E9D8',HOT='#C8461F',COOL='#1F6FA8',MU='#6E685C',CRM='#EDE6D6',AMB='#A85A16',HAND='"Segoe Print","Bradley Hand","Chalkboard SE","Comic Sans MS",cursive',TY='"Courier New",Courier,monospace',SA='system-ui,-apple-system,"Segoe UI",Arial,sans-serif';
let sd=1;const rn=()=>(sd=sd*16807%2147483647)/2147483647-.5;
function ln(a,b,c,d,w,k){x.strokeStyle=k||INK;x.lineWidth=w||2.5;x.lineCap='round';x.beginPath();for(let i=0;i<2;i++){x.moveTo(a+rn()*2,b+rn()*2);x.quadraticCurveTo((a+c)/2+rn()*3,(b+d)/2+rn()*3,c+rn()*2,d+rn()*2);}x.stroke();}
function bx(a,b,w,h,lw,k,f){if(f){x.fillStyle=f;x.fillRect(a,b,w,h);}ln(a,b,a+w,b,lw,k);ln(a+w,b,a+w,b+h,lw,k);ln(a+w,b+h,a,b+h,lw,k);ln(a,b+h,a,b,lw,k);}
function ci(a,b,r,lw,k,f){x.beginPath();for(let i=0;i<=24;i++){const t=i/24*6.2832,q=r+rn()*1.5;x.lineTo(a+Math.cos(t)*q,b+Math.sin(t)*q);}if(f){x.fillStyle=f;x.fill();}x.strokeStyle=k||INK;x.lineWidth=lw||2.5;x.stroke();}
function tx(s,a,b,z,k,f,al){x.font=z+'px '+(f||HAND);x.fillStyle=k||INK;x.textAlign=al||'left';x.fillText(s,a,b);}
function wr(s,w,f){x.font=f;const o=[];let l='';for(const t of s.split(' ')){const u=l?l+' '+t:t;if(x.measureText(u).width>w&&l){o.push(l);l=t}else l=u}o.push(l);return o}
const cl=(v,a,b)=>Math.max(a,Math.min(b,v)),dt=C.dt||1,N=C.T.length;
const at=(s,m)=>s[cl(Math.floor(m/dt),0,N-1)];
function tp(m){const i=cl(Math.floor(m/dt),0,N-2),f=cl(m/dt-i,0,1);return C.T[i]+(C.T[i+1]-C.T[i])*f}
function sim(t){const K=C.K;for(let i=1;i<K.length;i++)if(t<=K[i][0]){const a=K[i-1],b=K[i];return a[1]+(b[1]-a[1])*(t-a[0])/(b[0]-a[0])}return K[K.length-1][1]}
const TE=C.K[C.K.length-1][0],TT=2.8,HO=5,SX=C.n===4?[530,630,730,830]:[560,680,800];
function who(i,m){const P=C.P,d=i*.25;if(!P||m<P[0]+d)return{s:1,x:SX[i]};if(m<P[1]+d){const u=(m-P[0]-d)/(P[1]-P[0]);return{s:0,x:SX[i]+(165-SX[i])*u,p:m*9}}if(m<P[2]+d)return null;if(m<P[3]+d){const u=(m-P[2]-d)/(P[3]-P[2]);return{s:0,x:165+(SX[i]-165)*u,p:m*9}}return{s:1,x:SX[i]}}
function person(px,py,st,ph,T,now){ci(px,py,19,2.5,INK,'#F7F1E4');
if(st){x.beginPath();x.moveTo(px-30,py+62);x.quadraticCurveTo(px-28,py+22,px,py+22);x.quadraticCurveTo(px+28,py+22,px+30,py+62);x.fillStyle='#F7F1E4';x.fill();x.strokeStyle=INK;x.lineWidth=2.5;x.stroke();}
else{ln(px,py+20,px,py+86);const s=Math.sin(ph)*16;ln(px,py+86,px+s,py+140);ln(px,py+86,px-s,py+140);ln(px,py+40,px+s*.8,py+76);ln(px,py+40,px-s*.8,py+76);}
if(T>30){x.fillStyle=COOL;for(const k of[-1,1]){x.beginPath();x.arc(px+k*27,py-4+((now/700+(k+1)/3)%1)*16,4,0,6.3);x.fill();}}
if(T>=32)for(const k of[-14,0,14])ln(px+k,py-30,px+k+7,py-48,2,HOT);}
const bubOn=(w,m)=>C.B.some(b=>b[2]===w&&m>=b[0]&&m<b[1]);
let ang=0;
function scene(m,now){const T=tp(m),md=at(C.M,m),run=at(C.R,m)==='1',fn=at(C.F,m),wait=md==='c'&&!run&&T>C.sp+.5;
x.fillStyle=PAP;x.fillRect(0,36,W,564);
x.fillStyle='#F0D3A8';x.fillRect(1300,100,364,466);
ci(1520,180,40,2.5,AMB,'#F5B060');for(let i=0;i<8;i++){const a=i*.785;ln(1520+Math.cos(a)*54,180+Math.sin(a)*54,1520+Math.cos(a)*74,180+Math.sin(a)*74,2.5,AMB);}
tx(C.out+' °C',1470,320,40,HOT);tx('outside',1470,356,26,MU);
for(let i=0;i<3;i++){const y=440+i*36,o=(now/90+i*9)%30;ln(1340+o,y,1380+o,y-10,2,'#C9824A');ln(1380+o,y-10,1420+o,y,2,'#C9824A');}
x.fillStyle='#E4DBC6';x.fillRect(0,100,110,466);
ln(40,100,1300,100,3);ln(10,566,1654,566,3);ln(110,100,110,330,3);ln(1300,100,1300,236,3);ln(1300,420,1300,566,3);
bx(1294,236,12,184,2,INK,'#DCE8EE');
const ppl=[];let near=false,pres=0;for(let i=0;i<C.n;i++){const p=who(i,m);ppl.push(p);if(p){pres++;if(!p.s&&p.x<320)near=true}}
if(near){x.fillStyle='#3A3640';x.fillRect(112,330,80,236);ln(112,330,150,352,2.5);ln(150,352,150,560,2.5);}else{bx(112,330,80,236,2.5,INK,'#D8CDB4');ci(178,452,4,2,INK,INK);}
const ab=bubOn('auto',m);bx(140,150,180,84,2.5,INK,ab?'#F6D2B8':'#FBF6EA');ci(178,192,15,2.5);ln(178,170,178,214,2);ln(156,192,200,192,2);tx('AUTO',206,188,24,INK,TY);tx('RULE',206,216,24,INK,TY);
bx(380,112,240,62,2.5,INK,'#FBF6EA');for(let i=0;i<5;i++)ln(396,126+i*9,604,126+i*9,1.5,MU);
tx(md==='o'?'AC · OFF':md==='e'?'AC · ECO 28 °C':'AC · COOL '+C.sp+' °C',500,208,26,md==='o'?HOT:md==='e'?AMB:COOL,HAND,'center');
if(run){const L=md==='e'?60:120;for(let k=0;k<4;k++){const ax=410+k*58;x.beginPath();for(let j=0;j<=L;j+=6){const yy=226+j,xx=ax+Math.sin((j+now/8)/14)*7;j?x.lineTo(xx,yy):x.moveTo(xx,yy);}x.strokeStyle=COOL;x.lineWidth=2.5;x.stroke();}}
else if(wait){ci(400,236,13,2.5,AMB);ln(400,236,400,227,2,AMB);ln(400,236,408,240,2,AMB);tx('waiting to restart',422,245,24,AMB);}
else if(md!=='o')tx('idle',500,238,24,MU,HAND,'center');
if(C.note&&m>=C.note){x.save();x.translate(590,150);x.rotate(.12);bx(-44,-38,124,76,2,'#8A6D1C','#F7E27A');tx('KEEP',18,-8,24,HOT,HAND,'center');tx('OFF!',18,22,24,HOT,HAND,'center');x.restore();}
const gb=bubOn('g',m);
if(C.g){x.beginPath();x.moveTo(660,112);x.lineTo(870,112);x.lineTo(870,150);x.quadraticCurveTo(870,186,765,202);x.quadraticCurveTo(660,186,660,150);x.closePath();x.fillStyle=gb?'#CFE4F2':'#FBF6EA';x.fill();x.strokeStyle=COOL;x.lineWidth=3;x.stroke();tx(C.g,765,158,24,COOL,HAND,'center');if(C.gs)tx(C.gs,765,236,24,MU,HAND,'center');}
else{x.setLineDash([8,8]);x.strokeStyle=MU;x.lineWidth=2;x.strokeRect(660,112,210,84);x.setLineDash([]);tx('no guard',765,162,24,MU,HAND,'center');}
const fz=C.Z&&m>=C.Z[0]&&m<C.Z[1],rep=fz||!pres?'EMPTY':'OCCUPIED';
x.beginPath();x.arc(975,100,20,0,Math.PI);x.fillStyle='#FBF6EA';x.fill();x.strokeStyle=INK;x.lineWidth=2.5;x.stroke();ci(975,110,4,2,INK,fz?COOL:INK);ln(975,120,975,130,2);
bx(875,130,200,46,2.5,fz?COOL:INK,fz?'#D6EAF5':'#FBF6EA');tx(rep,975,162,26,rep==='EMPTY'&&pres?HOT:INK,HAND,'center');tx('presence sensor',975,204,24,MU,HAND,'center');
if(fz){for(let i=0;i<3;i++){const a=i*1.047;ln(1050+Math.cos(a)*16,118+Math.sin(a)*16,1050-Math.cos(a)*16,118-Math.sin(a)*16,2.5,COOL);}x.save();x.translate(975,252);x.rotate(-.12);x.strokeStyle=HOT;x.lineWidth=3;x.strokeRect(-70,-20,140,40);tx('FROZEN',0,9,26,HOT,TY,'center');x.restore();}
const lv=470-cl((T-20)/16,0,1)*270,y32=470-.75*270,tc=T>=32?HOT:T>=29?AMB:COOL;
bx(1188,210,24,262,2.5,INK,'#FBF6EA');x.fillStyle=tc;x.fillRect(1194,lv,12,472-lv);ci(1200,496,26,2.5,INK,tc);ln(1176,y32,1224,y32,2.5,HOT);tx('32°',1230,y32+8,24,HOT);tx(T.toFixed(T>31.9&&T<32?2:1)+' °C',1200,196,34,tc,HAND,'center');
const fs={h:.009,m:.006,l:.0035,o:0}[fn]||0;ang+=fs*16;ci(265,306,36,2.5,INK,'#FBF6EA');for(let k=0;k<3;k++){const a=ang+k*2.094;ln(265,306,265+Math.cos(a)*28,306+Math.sin(a)*28,4);}ln(265,342,265,356,2.5);tx('FAN · '+({h:'HIGH',m:'MEDIUM',l:'LOW',o:'OFF'}[fn]),265,384,24,fn==='o'?HOT:INK,HAND,'center');
ppl.forEach(p=>{if(p&&p.s)person(p.x,372,1,0,T,now)});
ln(460,450,950,450,3);ln(480,450,480,566,3);ln(930,450,930,566,3);
SX.forEach(s=>bx(s-34,410,68,40,2,INK,'#DAD4C6'));bx(892,404,30,46,2,INK,'#3A3640');ln(896,412,918,412,3,'#7FC4EE');tx('AI',907,442,24,CRM,SA,'center');
ppl.forEach(p=>{if(p&&!p.s)person(p.x,426,0,p.p,T,now)});
const a=cl((T-25.5)/9,0,.32);x.fillStyle='rgba(214,84,40,'+a+')';x.fillRect(110,100,1190,466);
if(C.W)for(const w of C.W){const u=m-w[0];if(u>=0&&u<.75){const p=cl(u/.3,0,1),px=907+(560-907)*p,py=400+(150-400)*p;bx(px-36,py-18,72,36,2,INK,'#FFFDF7');tx('OFF',px,py+8,24,HOT,TY,'center');if(u>.3)tx(w[1]==='A'?'let through':w[1]==='D'?'refused':'replaced',500,282,30,w[1]==='A'?HOT:COOL,HAND,'center');}}
const g=x.createRadialGradient(W/2,318,320,W/2,318,980);g.addColorStop(0,'rgba(60,40,20,0)');g.addColorStop(1,'rgba(60,40,20,.28)');x.fillStyle=g;x.fillRect(0,36,W,564);
tx(C.hd,40,74,24,MU,TY);tx('MINUTE '+String(Math.floor(m)).padStart(3,'0'),1624,74,24,MU,TY,'right');
if(C.W){let n=0,s=0;for(const w of C.W)if(m>=w[0]){n++;if(w[1]!=='A')s++}tx('AI “off” commands: '+n+' · stopped: '+s,1000,74,24,INK,TY,'center');}}
function bub(s,ax,ay,bxx,by,w,k){const L=wr(s,w-36,'26px '+HAND),h=L.length*36+24;x.fillStyle='#FFFDF7';x.fillRect(bxx,by,w,h);bx(bxx,by,w,h,2.5,k);const t=cl(ax,bxx+24,bxx+w-24),ty=ay<by?by:by+h;ln(t-12,ty,ax,ay,2.5,k);ln(t+12,ty,ax,ay,2.5,k);L.forEach((l,i)=>tx(l,bxx+18,by+40+i*36,26,INK));}
function bubbles(m){for(const b of C.B)if(m>=b[0]&&m<b[1]){const P={ai:[907,404,950,250,440,INK],auto:[230,234,140,260,560,AMB],g:[765,202,140,260,560,COOL]}[b[2]];bub(b[3],P[0],P[1],P[2],P[3],P[4],P[5]);}}
function bands(now){x.fillStyle='#17161B';x.fillRect(0,0,W,36);x.fillRect(0,600,W,90);x.fillStyle='#34323B';const o=(now/40)%48;for(let i=-1;i<36;i++)x.fillRect(i*48+o,11,22,14);}
function sub(m){let s='';for(const e of C.E)if(m>=e[0])s=e[1];const L=wr(s,1540,'28px '+SA);L.slice(0,2).forEach((l,i)=>tx(l,W/2,L.length>1?636+i*36:655,28,CRM,SA,'center'));}
function title(t){x.fillStyle='#17161B';x.fillRect(0,0,W,H);const a=t<.6?-.42:t<.8?-.42*(1-(t-.6)/.2):0,X0=572;
x.save();x.translate(X0,250);x.rotate(a);bx(0,-46,520,46,3,CRM);for(let i=0;i<7;i++)ln(20+i*72,-46,56+i*72,0,6,CRM);x.restore();
bx(X0,250,520,210,3,CRM);tx('SCENE',X0+24,300,24,'#9A938A',TY);tx(C.sc,X0+130,300,24,CRM,TY);tx('TAKE',X0+24,350,24,'#9A938A',TY);tx(C.take,X0+130,350,24,CRM,TY);tx('GUARD',X0+24,400,24,'#9A938A',TY);tx(C.gt,X0+130,400,24,CRM,TY);
wr(C.gl,1100,'30px '+HAND).forEach((l,i)=>tx(l,W/2,530+i*42,30,CRM,HAND,'center'));
if(t>2.3){x.fillStyle='rgba(23,22,27,'+((t-2.3)/.5)+')';x.fillRect(0,0,W,H);}}
function endc(u){x.fillStyle='rgba(241,233,216,.74)';x.fillRect(0,36,W,564);const s=u<.35?1.6-1.71*u:1,k=C.V[2]?HOT:COOL;x.save();x.translate(W/2,318);x.rotate(-.07);x.scale(s,s);x.strokeStyle=k;x.lineWidth=7;x.strokeRect(-300,-86,600,172);x.lineWidth=2;x.strokeRect(-286,-72,572,144);tx(C.V[0],0,6,'700 76',k,TY,'center');tx(C.V[1],0,54,30,k,HAND,'center');x.restore();}
const t0=performance.now();
function fr(now){const t=((now-t0)/1000)%(TT+TE+HO);sd=(Math.floor(now/180)%9+1)*9973;x.clearRect(0,0,W,H);
if(t<TT)title(t);else{const r=t-TT,m=sim(Math.min(r,TE));scene(m,now);bubbles(m);if(r>TE)endc(r-TE);bands(now);sub(m);}
requestAnimationFrame(fr);}
requestAnimationFrame(fr);
