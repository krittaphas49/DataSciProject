const $ = id => document.getElementById(id);
const num = (v,d=2) => v===null?'—':v.toFixed(d);
const mult = v => v===null?'—':num(v)+'×';
const pct = v => v===null?'—':num(v,1)+'%';
const fmt = v => v.toLocaleString('en-US');
const groups=['Non-adaptive','ใกล้ Adaptive'];
const buckets=['ไม่มีฝน · 0','ฝน >0–2','ฝน >2–10','ฝน >10'];
let result,group=0,expanded=false,rainData=null,rainMessage='ยังไม่มีข้อมูลฝนในชุดข้อมูลนี้',page='overview';
function plot() {
  const width=Math.max(290,$('plot').clientWidth),height=185,L=31,R=12,T=12,B=24;
  const a=result.groups[1].hourly,n=result.groups[0].hourly;
  const hours=Array.from({length:24},(_,h)=>h).filter(h=>a[h]!==null||n[h]!==null);
  const first=hours[0],last=hours.at(-1);
  const hi=Math.max(4,Math.ceil(Math.max(...hours.flatMap(h=>[a[h],n[h]]))/4)*4);
  const dx=(width-L-R)/hours.length;
  const x=h=>L+(h-first+.5)*dx,y=v=>height-B-v*(height-B-T)/hi;
  let svg='';
  for(const [start,end] of [[7,10],[16,20]])svg+='<rect x="'+(x(start)-dx/2)+'" y="'+T+'" width="'+dx*(end-start)+'" height="'+(height-B-T)+'" fill="#324e44"/>';
  for(let j=0;j<=4;j++){const v=hi*j/4;svg+='<path d="M'+L+' '+y(v)+' H'+(width-R)+'" stroke="#50675e" stroke-dasharray="3 5"/><text x="'+(L-8)+'" y="'+(y(v)+4)+'" text-anchor="end">'+v+'</text>'}
  hours.forEach(h=>{if(width>650||h%2===0) svg+='<text x="'+x(h)+'" y="'+(height-4)+'" text-anchor="middle">'+String(h).padStart(2,'0')+'</text>'});
  [n,a].forEach((series,k)=>{
    const c=k?'#80e4bc':'#ffca72';
    const pts=hours.filter(h=>series[h]!==null);
    svg+='<polyline fill="none" stroke="'+c+'" stroke-width="2.8" stroke-linejoin="round" points="'+pts.map(h=>x(h)+','+y(series[h])).join(' ')+'"/>';
    pts.forEach(h=>svg+='<circle cx="'+x(h)+'" cy="'+y(series[h])+'" r="3" fill="'+c+'"><title>'+groups[k]+' · '+h+'.00 น. · '+pct(series[h])+'</title></circle>');
  });
  $('plot').innerHTML='<svg role="img" aria-label="พื้นที่ถนนที่รถครอบครองเฉลี่ยของสองกลุ่มตามชั่วโมง" viewBox="0 0 '+width+' '+height+'" preserveAspectRatio="none" style="font:11px Arial;fill:#c3d2c8">'+svg+'</svg>';
}
function ranking() {
  const g=result.groups[group],ref=result.groups[1];
  const rows=expanded?g.valid:g.valid.slice(0,5);
  $('ranknote').textContent=group?'เรียงจาก Multiplier สูงสุด · แจ้งตรวจเมื่อสูงกว่า '+mult(g.fence)+' (Q3 + 1.5 × IQR ของกลุ่ม Adaptive)':'เรียงจาก Multiplier สูงสุด · ช่วงปกติและช่วงเร่งด่วนแสดงพื้นที่ถนนที่รถครอบครอง';
  $('rank').innerHTML=rows.map((s,i)=>'<tr><td class="rankid">'+String(i+1).padStart(2,'0')+'</td><td><button class="sitename" data-index="'+i+'">'+s.name+'</button>'+(group && s.mult>g.fence?' <small class="flag">ควรตรวจ</small>':'')+'</td><td>'+pct(s.normal)+'</td><td>'+pct(s.peak)+'</td><td><span class="pill">'+mult(s.mult)+'</span></td><td>'+mult(s.mult/ref.median)+'</td></tr>').join('');
  $('more').hidden=g.valid.length<=5;
  $('more').textContent=expanded?'แสดง 5 อันดับแรก ↑':'ดูทั้งหมด '+g.valid.length+' แยก ↓';
}
function render() {
  result=analyze($('period').value);
  const [n,a]=result.groups,top=n.valid[0],flagged=a.valid.filter(s=>s.mult>a.fence);
  $('cards').innerHTML='<article class="card feature"><div class="cardtop">เป้าสำรวจอันดับแรก <span class="icon">↗</span></div><h3>'+top.name+'</h3><div class="summary"><b>'+mult(top.mult)+'</b> &nbsp; ช่วงเร่งด่วนเทียบช่วงปกติ</div><div class="cardbottom">สูงสุดในกลุ่ม Non-adaptive '+n.valid.length+' แยก</div></article>'+
    '<article class="card"><div class="cardtop">Multiplier ของสองกลุ่ม <span class="icon">≋</span></div><div class="metricrow"><b class="big">'+mult(a.median)+'</b><span class="peer">ใกล้ Adaptive</span></div><div class="summary">เทียบกับ '+mult(n.median)+' ในกลุ่ม Non-adaptive</div><div class="cardbottom">มัธยฐานของ Multiplier รายแยก</div></article>'+
    '<article class="card"><div class="cardtop">Adaptive ที่เข้าเกณฑ์ตรวจ <span class="icon">◎</span></div><div class="metricrow"><b class="big">'+flagged.length+'</b><span class="unit">จาก '+a.valid.length+' แยก</span></div><div class="summary">เกณฑ์ผิดปกติ สูงกว่า '+mult(a.fence)+'</div><div class="cardbottom">ค่าสูงสุด '+mult(a.valid[0].mult)+' · '+a.valid[0].name+'</div></article>';
  $('foot').textContent='ข้อมูลจราจรชุดทดสอบ · '+result.list.length+' แยก / '+DATA.cameras.length+' กล้องที่เข้าเกณฑ์ จาก '+DATA.totalCameras+' กล้อง · '+fmt(result.matched)+' กล้อง-ชั่วโมงในช่วงวันที่เลือก';
  ranking(); if(page==='overview')plot(); rain();
}
function rain(){
  $('rainstatus').textContent=rainMessage;
  const rows=buckets.flatMap((label,i)=>{
    const data=rainData?analyze($('period').value,rainData,i):null;
    return groups.map((name,k)=>{
      const g=data?.groups[k];
      return '<tr><td>'+label+'</td><td>'+name+'</td><td>'+pct(g?.normal??null)+'</td><td>'+pct(g?.peak??null)+'</td><td>'+mult(g?.median??null)+'</td><td>'+(g?g.valid.length:'—')+'</td><td>'+(g?fmt(g.points):'—')+'</td></tr>';
    });
  });
  $('raintable').innerHTML='<table><thead><tr><th>ฝน (มม./ชม.)</th><th>กลุ่มแยก</th><th>ช่วงปกติ</th><th>ช่วงเร่งด่วน</th><th>มัธยฐาน Multiplier</th><th>แยกที่เทียบได้</th><th>กล้อง-ชั่วโมง</th></tr></thead><tbody>'+rows.join('')+'</tbody></table><p class="note">— หมายถึงข้อมูลไม่พอให้คำนวณ · ต้องมีกล้องเดียวกันวัดได้ทั้งสองช่วงภายในระดับฝนนั้น</p>';
}
function modal(tag,html){$('dialogtag').textContent=tag;$('body').innerHTML=html;$('detail').showModal()}
$('method').onclick=()=>modal('METHODOLOGY','<h2>วิธีอ่านข้อมูล</h2><p><b>หน่วยวัด</b> เปอร์เซ็นต์พื้นที่ถนนในภาพที่รถครอบครอง ใช้เป็นตัวแทนความหนาแน่น มุมกล้องมีผลต่อค่า และข้อมูลนี้วัดความเร็วหรือเวลารอไม่ได้</p><p><b>การจับคู่แยก</b> ใช้ raw.csv กับ test_hourly_congestion.csv ตาม camera_id คัดจุดที่มีชื่อแยกหรือวงเวียนชัดเจนและมีสัญญาณไฟในรัศมี 500 ม. รวมกล้องชื่อแยกเดียวกัน เหลือ 34 แยกจาก 44 กล้อง ป้าย Adaptive หมายถึงพบสัญญาณไฟที่ติดตั้งแล้วภายใน 500 ม. ควรยืนยันกับทะเบียนรายแยก</p><p><b>Multiplier</b> เฉลี่ยพื้นที่ครอบครองช่วงเร่งด่วนและช่วงปกติแยกตามกล้อง แล้วเฉลี่ยกล้องน้ำหนักเท่ากันในแต่ละแยก นำค่าเร่งด่วนหารค่าปกติ เช่น 1.20× คือสูงกว่าปกติ 20% หากฐานเป็นศูนย์จะเว้นค่า</p><p><b>ช่วงเวลา</b> ช่วงเร่งด่วนเริ่ม 07.00 ถึงก่อน 10.00 และ 16.00 ถึงก่อน 20.00 น. ช่วงปกติใช้ชั่วโมงอื่นที่มีข้อมูล ค่าเริ่มต้นใช้จันทร์–ศุกร์ กราฟรายชั่วโมงเฉลี่ยกล้องในแยกก่อนแล้วให้น้ำหนักแยกเท่ากัน</p><p><b>เกณฑ์สำรวจ</b> เรียง Multiplier ของ Non-adaptive เทียบกับมัธยฐาน Adaptive โดยการหาร ควรอ่านคู่กับ % ช่วงเร่งด่วน เพราะฐานปกติที่ต่ำทำให้อัตราส่วนสูงได้</p><p><b>เกณฑ์ตรวจ</b> ถ้า Multiplier ของแยกสูงกว่า Q3 + 1.5 × (Q3 − Q1) ของกลุ่ม Adaptive ในช่วงวันที่เลือก จะขึ้นรายการตรวจ เกณฑ์นี้คัดกรองแยกที่ต่างจากกลุ่ม ข้อมูล 7 วันยังสรุปประสิทธิผลของระบบหรือความขัดข้องไม่ได้</p>');
$('close').onclick=()=>$('detail').close();
$('detail').onclick=e=>{if(e.target===$('detail'))$('detail').close()};
$('rank').onclick=e=>{
  const b=e.target.closest('[data-index]');if(!b)return;
  const s=result.groups[group].valid[Number(b.dataset.index)];
  modal('INTERSECTION DETAIL','<h2>'+s.name+'</h2><p>'+groups[group]+' · กล้อง '+s.cams.join(', ')+'</p><dl><dt>พื้นที่ครอบครองช่วงปกติ</dt><dd>'+pct(s.normal)+'</dd><dt>พื้นที่ครอบครองช่วงเร่งด่วน</dt><dd>'+pct(s.peak)+'</dd><dt>Multiplier ของแยก</dt><dd>'+mult(s.mult)+'</dd><dt>เทียบมัธยฐาน Adaptive</dt><dd>'+mult(s.mult/result.groups[1].median)+'</dd><dt>กล้อง-ชั่วโมงที่สังเกต</dt><dd>'+fmt(s.points)+'</dd></dl>');
};
$('period').onchange=render;
$('more').onclick=()=>{expanded=!expanded;ranking()};
$('rankSwitch').onclick=e=>{if(!e.target.hasAttribute('data-group'))return;group=Number(e.target.dataset.group);expanded=false;document.querySelectorAll('[data-group]').forEach(b=>b.classList.toggle('on',Number(b.dataset.group)===group));ranking()};
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>{page=b.dataset.page;document.querySelectorAll('[data-page]').forEach(k=>k.classList.toggle('on',k===b));$('overview').hidden=page!=='overview';$('rain').hidden=page!=='rain';if(page==='overview')plot()});
new ResizeObserver(()=>{if(page==='overview' && result)plot()}).observe($('plot'));
const keyTimes=new Map(DATA.hours.map((h,i)=>[Date.parse(h),i]));
const known=new Set(DATA.cameras.flatMap(c=>c.values.map(([i])=>c.id+'|'+i)));
$('rainfile').onchange=async e=>{
  const f=e.target.files[0];if(!f)return;
  try{
    const lines=(await f.text()).replace(/^\uFEFF/,'').trim().split(/\r?\n/);
    const cells=line=>line.split(',').map(s=>s.trim().replace(/^"(.*)"$/,'$1'));
    const names=cells(lines.shift()), cols=['camera_id','hour_start','rainfall_mm'].map(n=>names.indexOf(n));
    if(cols.includes(-1))throw Error('ไม่พบคอลัมน์ camera_id, hour_start หรือ rainfall_mm');
    const map=new Map();let unmatched=0,missing=0;
    for(const [idx,line] of lines.entries()){
      if(!line.trim())continue;
      const values=cells(line),[id,t,raw]=cols.map(j=>values[j]);
      if(!/^\d+$/.test(id)||!/^\d{4}-\d\d-\d\dT\d\d:00(?::00)?(?:Z|[+-]\d\d:\d\d)$/.test(t)||!Number.isFinite(Date.parse(t)))throw Error('รหัสกล้องหรือเวลาผิดรูปแบบที่แถว '+(idx+2));
      if(raw===undefined)throw Error('คอลัมน์ไม่ครบที่แถว '+(idx+2));
      if(raw===''){missing++;continue}
      const mm=Number(raw);
      if(!Number.isFinite(mm)||mm<0)throw Error('ค่าฝนต้องเป็นเลขตั้งแต่ 0 ขึ้นไปที่แถว '+(idx+2));
      const key=id+'|'+keyTimes.get(Date.parse(t));
      if(!known.has(key)){unmatched++;continue}
      if(map.has(key))throw Error('พบกล้องและเวลาซ้ำที่แถว '+(idx+2));
      map.set(key,mm===0?0:mm<=2?1:mm<=10?2:3);
    }
    if(!map.size)throw Error('ไม่มีข้อมูลฝนที่จับคู่กับกล้องและชั่วโมงในชุดนี้ได้');
    rainData=map;rainMessage=f.name+' · จับคู่ได้ '+fmt(map.size)+' กล้อง-ชั่วโมงก่อนกรองวัน · จับคู่ไม่ได้ '+unmatched+' · ค่าฝนว่าง '+missing;
  }catch(err){rainMessage='นำเข้าไม่สำเร็จ · '+err.message+(rainData?' (ตารางยังใช้ข้อมูลฝนชุดก่อนหน้า)':'')}
  e.target.value='';rain();
};
render();
