const mean = values => values.length ? values.reduce((sum, v) => sum + v, 0) / values.length : null;
function quantile(values, q) {
  if (!values.length) return null;
  const ordered = [...values].sort((a,b) => a-b);
  const pos = (ordered.length-1)*q, low = Math.floor(pos);
  return ordered[low] + (ordered[Math.ceil(pos)]-ordered[low])*(pos-low);
}
const rush = h => (h >= 7 && h < 10) || (h >= 16 && h < 20);
const timeInfo = DATA.hours.map(t => {
  const day = new Date(t.slice(0,10)+'T00:00:00Z').getUTCDay();
  return {h:Number(t.slice(11,13)), weekend:day===0 || day===6};
});
function analyze(period, rainMap=null, bucket=null) {
  const sites = new Map();
  let matched=0;
  for (const c of DATA.cameras) {
    const peaks=[], others=[], hourly=Array.from({length:24},()=>[]);
    for (const [i,v] of c.values) {
      const {h,weekend}=timeInfo[i];
      if ((period==='weekday' && weekend) || (period==='weekend' && !weekend)) continue;
      if (rainMap && rainMap.get(c.id+'|'+i)!==bucket) continue;
      matched++;
      (rush(h)?peaks:others).push(v);
      hourly[h].push(v);
    }
    if (!peaks.length && !others.length) continue;
    if (!sites.has(c.site)) sites.set(c.site,{name:c.site,adaptive:c.adaptive,cams:[],points:0,peaks:[],others:[],hourly:Array.from({length:24},()=>[]),paired:0});
    const site=sites.get(c.site);
    site.cams.push(c.id);
    site.points+=peaks.length+others.length;
    // Keep the same camera mix in the two periods used for the ratio.
    if (peaks.length && others.length) {
      site.peaks.push(mean(peaks)); site.others.push(mean(others)); site.paired++;
    }
    hourly.forEach((v,h)=>{if(v.length)site.hourly[h].push(mean(v))});
  }
  const list=[...sites.values()].map(s=>{
    const normal=mean(s.others),peak=mean(s.peaks);
    return {...s,normal,peak,mult:normal>0?peak/normal:null,hourly:s.hourly.map(mean)};
  });
  const groups=[false,true].map(a=>{
    const valid=list.filter(s=>s.adaptive===a && s.mult!==null).sort((x,y)=>y.mult-x.mult||y.peak-x.peak);
    const ratios=valid.map(s=>s.mult);
    const q3=quantile(ratios,.75),q1=quantile(ratios,.25);
    const all=list.filter(s=>s.adaptive===a);
    return {valid,median:quantile(ratios,.5),fence:valid.length>=4?q3+1.5*(q3-q1):null,
      peak:mean(valid.map(s=>s.peak)),normal:mean(valid.map(s=>s.normal)),
      points:all.reduce((s,x)=>s+x.points,0),
      hourly:Array.from({length:24},(_,h)=>mean(all.map(s=>s.hourly[h]).filter(v=>v!==null)))};
  });
  return {list,groups,matched};
}
