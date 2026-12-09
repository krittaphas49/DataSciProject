/* Leaflet moves the basemap and the last heat image together during navigation. */
(() => {
  const trafficRamp = [[0,[75,166,105]],[50,[244,196,76]],[100,[175,43,54]]];
  const rainRamp = [[0,[235,246,253]],[.25,[145,202,237]],[.6,[64,143,206]],[1,[16,69,135]]];
  function metric(){return state.layer==="Rainfall"?"rain":"traffic";}
  function currentRamp(){return metric()==="rain"?rainRamp:trafficRamp;}
  let map, canvas, markerLayer, frame = 0, state, fitKey, activePopup, observer;

  function rgb(value, isTraffic) {
    const n = isTraffic ? value : value/(state.maxRain || 1);
    const ramp = currentRamp();
    for(let i=1; i<ramp.length; i++) {
      if(n<=ramp[i][0]) {
        const [a,lo]=ramp[i-1], [b,hi]=ramp[i];
        const t=Math.max(0,(n-a)/(b-a));
        return lo.map((c,k)=>Math.round(c+(hi[k]-c)*t));
      }
    }
    return ramp[ramp.length-1][1];
  }

  // Weighted means preserve the measurement scale. Opacity fades with distance;
  // coincident cameras do not become a hot spot simply because there are more of them.
  function drawHeat(ctx,w,h) {
    if(!state)return;
    const prop=metric(),isTraffic=prop!=="rain";
    const stride=4,W=Math.ceil(w/stride),H=Math.ceil(h/stride);
    const weights=new Float32Array(W*H), sums=new Float32Array(W*H), support=new Float32Array(W*H);
    const sigma=Math.max(10,Math.min(38,18*2**((map.getZoom()-12)*.26)))/stride;
    const radius=3*sigma, maxD=radius*radius;
    let any=false;
    for(const p of state.points) {
      if(p[prop]===null)continue;
      const pos=map.latLngToContainerPoint([p.lat,p.lon]), x=pos.x/stride,y=pos.y/stride;
      if(x+radius<0||y+radius<0||x-radius>W||y-radius>H)continue;
      any=true;
      for(let j=Math.max(0,Math.floor(y-radius)); j<=Math.min(H-1,Math.ceil(y+radius));j++) {
        for(let i=Math.max(0,Math.floor(x-radius));i<=Math.min(W-1,Math.ceil(x+radius));i++) {
          const d=(x-i)**2+(y-j)**2;
          if(d>maxD)continue;
          const k=Math.exp(-d/(2*sigma*sigma)),idx=j*W+i;
          weights[idx]+=k;sums[idx]+=k*p[prop];support[idx]=Math.max(support[idx],k);
        }
      }
    }
    if(!any)return;
    const overlay=document.createElement("canvas");overlay.width=W;overlay.height=H;
    const o=overlay.getContext("2d"),image=o.createImageData(W,H);
    const limit=isTraffic?100:(state.maxRain || 1);
    const palette=Array.from({length:256},(_,i)=>rgb(limit*i/255,isTraffic));
    for(let i=0;i<weights.length;i++) {
      if(!weights[i])continue;
      const c=palette[Math.min(255,Math.round(255*sums[i]/weights[i]/limit))],n=i*4;
      image.data[n]=c[0];image.data[n+1]=c[1];image.data[n+2]=c[2];image.data[n+3]=Math.round(192*support[i]);
    }
    o.putImageData(image,0,0);ctx.drawImage(overlay,0,0,W*stride,H*stride);
  }

  function paint() {
    frame=0;
    const size=map.getSize();
    if(!size.x||!size.y||!map.getContainer().clientWidth)return;
    canvas.width=size.x;canvas.height=size.y;
    L.DomUtil.setPosition(canvas,map.containerPointToLayerPoint([0,0]));
    drawHeat(canvas.getContext("2d"),size.x,size.y);
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(paint);}
  function createMap() {
    map=L.map("street-map",{zoomControl:false,minZoom:2,maxZoom:19,
      zoomAnimation:false,preferCanvas:true}).setView([13.76,100.52],12);
    map.attributionControl.setPrefix(false);
    // A local district map stays visible beneath missing or slow street tiles.
    const context=map.createPane("districtContext");
    context.style.zIndex=150;context.style.pointerEvents="none";
    L.imageOverlay("/assets/bangkok-map-context.svg",[[13.493800000000002, 100.3279], [13.9546, 100.9385]],{pane:"districtContext",interactive:false}).addTo(map);
    const streets=L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{
      maxZoom:19,updateWhenIdle:true,keepBuffer:2,
      attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
    }).addTo(map);
    const failed=new Set();
    const note=L.control({position:"bottomleft"});
    note.onAdd=()=>{const label=L.DomUtil.create("div","map-tile-note");
      label.textContent="Some streets could not load";label.hidden=true;return label;};
    note.addTo(map);
    function tileStatus(event){
      if(event.type==="tileerror")failed.add(event.tile);else failed.delete(event.tile);
      note.getContainer().hidden=!failed.size;
    }
    streets.on("tileerror tileload tileunload",tileStatus);
    L.control.zoom({position:"bottomright"}).addTo(map);
    L.control.scale({imperial:false,position:"bottomleft"}).addTo(map);
    const fit=L.control({position:"bottomright"});
    fit.onAdd=()=>{const b=L.DomUtil.create("button","map-fit");b.textContent="Fit map";L.DomEvent.disableClickPropagation(b);
      b.onclick=()=>fitPoints();return b;}; fit.addTo(map);
    const heatPane=map.createPane("cameraHeat");
    heatPane.style.zIndex=350;heatPane.style.pointerEvents="none";
    canvas=L.DomUtil.create("canvas","camera-streets",heatPane);
    markerLayer=L.layerGroup().addTo(map);
    observer=new ResizeObserver(()=>{
      if(!map.getContainer().clientWidth)return;
      map.invalidateSize({pan:false});fitSelection();schedule();
    });observer.observe(map.getContainer());
    map.on("moveend zoomend resize",schedule);
    map.on("popupclose",()=>{activePopup=null;});
  }
  function fitSelection(){
    const key=JSON.stringify([state.focus,state.group,state.district,Boolean(state.showReports)]);
    if(fitKey!==key && (state.points.length || state.complaints.length) && map.getContainer().clientWidth){
      fitKey=key;fitPoints();
    }
  }
  function fitPoints(){
    const points=(state.focus==="All locations" && state.group==="All") || !state.points.length
      ? state.points.concat(state.complaints) : state.points;
    if(!points.length)return;
    const bounds=L.latLngBounds(points.map(p=>[p.lat,p.lon]));
    map.fitBounds(bounds,{padding:[30,30],maxZoom:points.length===1?16:15,animate:false});
  }
  function reading(p,key){
    if(p[key]===null)return "No reading";
    const hours=p[key+"Hours"];
    const unit=key==="rain"?" mm/h":"%";
    return p[key].toFixed(2)+unit+" ("+hours+" recorded "+(hours===1?"hour":"hours")+")";
  }
  function addMarkers() {
    const prior=activePopup;markerLayer.clearLayers();
    addReports();
    const isTraffic=metric()!=="rain";
    state.points.forEach(p=>{
      const v=p[metric()], fill=v===null?"#fff":"rgb("+rgb(v,isTraffic).join(",")+")";
      const point=[p.lat,p.lon];
      const style={color:"#313b38",weight:1.3,fillOpacity:1,fillColor:fill,dashArray:v===null?"2 2":null};
      const marker=p.group==="Near adaptive" ? L.marker(point,{icon:L.divIcon({
        className:"adaptive-star",html:'<span style="color:'+fill+'">★</span>',iconSize:[22,22],iconAnchor:[11,11]})})
        : L.circleMarker(point,{...style,radius:p.group==="Outside signal areas"?3.5:5.5});
      marker.addTo(markerLayer);
      const popup=document.createElement("div");
      for(const [tag,txt] of [["strong",p.name],["div","Camera #"+p.id+" · "+p.groupLabel],["div","Busy hours: "+reading(p,"traffic")],["div","Average hourly rain: "+reading(p,"rain")],["div","Hours with heavy traffic: "+reading(p,"congestion")],["div","District: "+p.district]]){
        const el=document.createElement(tag);el.textContent=txt;popup.appendChild(el);
      }
      const hint=document.createElement("span");hint.textContent="Camera #"+p.id+" · "+p.name;
      marker.bindTooltip(hint).bindPopup(popup).on("popupopen",()=>{activePopup=p.id;});
      if(prior===p.id)marker.openPopup();
    });
  }

  function addReports() {
    const byPlace=new Map();
    for(const report of state.complaints){
      const key=report.lat+","+report.lon;
      if(!byPlace.has(key)) byPlace.set(key,[]);
      byPlace.get(key).push(report);
    }
    for(const reports of byPlace.values()){
      const first=reports[0], n=reports.length;
      const counts=new Map();
      for(const report of reports) counts.set(report.group,1+(counts.get(report.group)||0));
      const leading=[...counts.keys()].sort((a,b)=>counts.get(b)-counts.get(a)||a.localeCompare(b))[0];
      const label=n===1 ? "1 report" : n+" reports";
      const popup=()=>{
        const box=document.createElement("div");
        const head=document.createElement("strong");
        head.textContent=label+" · "+first.district;box.appendChild(head);
        const list=document.createElement("ul");list.className="map-report-records";
        for(const report of reports){
          const item=document.createElement("li");
          const title=document.createElement("b");title.textContent=report.category.replace(/^\d+[.\s]+/,"");
          const date=document.createElement("div");date.textContent=report.time.slice(0,16).replace("T"," ")+" · Bangkok";
          const camera=document.createElement("small");
          camera.textContent=report.cam?"Near camera #"+report.cam:"No study camera within 500 m";
          item.append(title,date,camera);list.appendChild(item);
        }
        box.appendChild(list);return box;
      };
      const hint=document.createElement("span");hint.textContent=label+" · "+leading;
      L.circleMarker([first.lat,first.lon],{radius:Math.min(10,4+Math.sqrt(n)),weight:1.2,color:"white",
        fillColor:state.topicColors[leading]||"#758394",fillOpacity:.92})
        .bindTooltip(hint).bindPopup(popup).addTo(markerLayer);
    }
  }
  function legend(){
    const node=document.getElementById("map-legend"), traffic=metric()!=="rain";
    node.replaceChildren();
    const scale=document.createElement("div");
    scale.className="map-key-scale";
    const title=document.createElement("strong");
    title.textContent=traffic?"Busy hours · moderate or heavy":"Average hourly rain";
    scale.appendChild(title);
    const bar=document.createElement("div");
    bar.className="map-ramp";
    bar.style.background="linear-gradient(90deg,"+currentRamp().map(([v,c])=>"rgb("+c.join(",")+") "+(traffic?v:v*100)+"%").join(",")+")";
    const ends=document.createElement("div");
    ends.className="map-key-range";
    if(!traffic && state.maxRain===0) {
      ends.textContent="Dry at all measured cameras";
    } else {
      const upper=traffic?"100%":state.maxRain.toLocaleString("en",{maximumSignificantDigits:3})+" mm/h";
      ends.append(traffic?"0%":"0",bar,upper);
    }
    if(state.points.some(p=>p[metric()]!==null)) scale.appendChild(ends);
    node.appendChild(scale);

    const symbols=document.createElement("div");
    symbols.className="map-key-symbols";
    const keys=[["★","Near adaptive signals"],["●","Other signal locations"],["•","Outside signal areas"]];
    if(state.points.some(p=>p[metric()]===null)) keys.push(["◌","No reading"]);

    for(const [symbol,label] of keys){
      const item=document.createElement("span"),icon=document.createElement("b");
      icon.textContent=symbol;
      icon.setAttribute("aria-hidden","true");

      item.append(icon,label);
      symbols.appendChild(item);
    }
    node.appendChild(symbols);
    if(state.showReports && state.complaints.length){
      const topics=document.createElement("div");topics.className="map-report-key";
      const name=document.createElement("strong");name.textContent="Report topics";topics.append(name);
      const present=new Set(state.complaints.map(r=>r.group));
      for(const [group,color] of Object.entries(state.topicColors)){
        if(!present.has(group))continue;
        const item=document.createElement("span"), dot=document.createElement("i");
        dot.style.backgroundColor=color;item.append(dot,group);topics.append(item);
      }
      node.appendChild(topics);
    }

    const location=document.getElementById("map-selection");
    const active=[];
    if(state.district!=="All districts") active.push(state.district);
    if(state.group!=="All") active.push(state.points[0]?.groupLabel || state.group);
    if(state.focus!=="All locations") {
      active.push(state.focus.startsWith("site/") ? state.focus.slice(5) : "Camera #"+state.focus);
    }
    location.textContent=active.length?active.join(" · "):"All Bangkok cameras";
  }
  window.dash_clientside=Object.assign({},window.dash_clientside,{cameraMap:{draw(data){
    if(!data)return "";
    state=data;
    if(!map)createMap();
    map.invalidateSize({pan:false});fitSelection();
    addMarkers();legend();schedule();return String(data.points.length);
  }}});
})();
