/* Local zoom-13 OpenMapTiles geometry is redrawn at the current screen resolution. */
(() => {
  const publicTiles = new Map();
  const tileZoom = 13, extent = 4096;
  const west = 6379, east = 6386, north = 3777, south = 3782;
  const trafficRamp = [[0,[75,166,105]],[50,[244,196,76]],[100,[175,43,54]]];
  const rainRamp = [[0,[235,246,253]],[.25,[145,202,237]],[.6,[64,143,206]],[1,[16,69,135]]];
  function metric(){return state.layer==="Rainfall"?"rain":state.layer==="High only"?"congestion":"traffic";}
  function currentRamp(){return {rain:rainRamp,traffic:trafficRamp,congestion:trafficRamp}[metric()];}
  const cameraGray = "#9e9e9e";
  let map, canvas, markerLayer, markers = [], frame = 0, state, fitKey, activePopup, observer;

  function tile(x,y) {
    const key = x+"-"+y;
    if (!publicTiles.has(key)) {
      publicTiles.set(key, fetch("/assets/streets/"+key+".json").then(r => {
        if (!r.ok) throw Error("Unavailable street tile");
        return r.json();
      }).then(data => { publicTiles.set(key,data); schedule(); }).catch(() => {
        publicTiles.delete(key);
      }));
    }
    const data = publicTiles.get(key);
    return Array.isArray(data) ? data : null;
  }

  function rgb(value, isTraffic) {
    const n = isTraffic ? value : value/state.maxRain;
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

  function drawStreets(ctx, tiles, w, h) {
    const zoom=map.getZoom(), minor=Math.max(.7, Math.min(4,1.25*2**((zoom-13)*.48)));
    const styles=[
      ["campus","#f2e9de"],["park","#d5e5ce"],["water","#c3dfeb"],
      ["waterway","#b5d9e7",minor*1.1],["rail","#bcb4aa",minor*1.1],
      ["street","#dcdcdc",minor+1],["street","#fff",minor],
      ["tertiary","#d6d6d6",minor*1.8+1],["tertiary","#fff",minor*1.8],
      ["secondary","#d6c8b1",minor*2+1],["secondary","#f8f5ec",minor*2],
      ["primary","#dbc99f",minor*2.5+1],["primary","#f5e8c6",minor*2.5],
      ["trunk","#cbbd9c",minor*2.8+1],["trunk","#f3dfb0",minor*2.8],
      ["motorway","#c6b398",minor*3+1],["motorway","#ebcd98",minor*3]
    ];
    ctx.lineJoin="round";ctx.lineCap="round";
    for(const [kind,color,width] of styles) {
      if(kind==="street" && zoom<11)continue;
      ctx.beginPath();
      for(const t of tiles) for(const path of (t.data[0][kind] || [])) {
        ctx.moveTo(t.x+path[0]*t.r,t.y+path[1]*t.r);
        for(let i=2;i<path.length;i+=2) ctx.lineTo(t.x+path[i]*t.r,t.y+path[i+1]*t.r);
        if(!width)ctx.closePath();
      }
      if(width){ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();}
      else{ctx.fillStyle=color;ctx.fill();}
    }
    const labels=tiles.flatMap(t=>t.data[1].map(([name,x,y,priority,angle])=>({name,x:t.x+x*t.r,y:t.y+y*t.r,priority,angle})))
                      .sort((a,b)=>a.priority-b.priority);
    const boxes=[], last=new Map();
    for(const l of labels) {
      const {x,y,name,priority}=l;
      if(x<10||y<12||x>w-10||y>h-12||(zoom<12&&priority>2))continue;
      const prev=last.get(name);
      if(prev && Math.hypot(prev.x-x,prev.y-y)<250)continue;
      const area=priority<3;
      ctx.font=(area?"600 ":"")+" "+(area?12:10)+"px Arial";
      const half=ctx.measureText(name).width/2+5, angle=area?0:l.angle;
      const dx=Math.abs(Math.cos(angle))*half+Math.abs(Math.sin(angle))*7,dy=Math.abs(Math.sin(angle))*half+Math.abs(Math.cos(angle))*7;
      if(boxes.some(b=>Math.abs(b.x-x)<b.dx+dx && Math.abs(b.y-y)<b.dy+dy))continue;
      boxes.push({x,y,dx,dy});last.set(name,{x,y});
      ctx.save();ctx.translate(x,y);ctx.rotate(angle);ctx.textAlign="center";ctx.textBaseline="middle";
      ctx.lineWidth=3;ctx.strokeStyle="#fcfcfc";ctx.strokeText(name,0,0);
      ctx.fillStyle=area?"#5e5e5e":"#707070";ctx.fillText(name,0,0);ctx.restore();
    }
  }

  // Weighted means preserve the measurement scale. Opacity fades with distance;
  // coincident cameras do not become a hot spot simply because there are more of them.
  function drawHeat(ctx,w,h) {
    if(!state)return;
    const prop=metric(),isTraffic=prop!=="rain";
    const stride=2,W=Math.ceil(w/stride),H=Math.ceil(h/stride);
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
    for(let i=0;i<weights.length;i++) {
      if(!weights[i])continue;
      const c=rgb(sums[i]/weights[i],isTraffic),n=i*4;
      image.data[n]=c[0];image.data[n+1]=c[1];image.data[n+2]=c[2];image.data[n+3]=Math.round(192*support[i]);
    }
    o.putImageData(image,0,0);ctx.drawImage(overlay,0,0,W*stride,H*stride);
  }

  function paint() {
    frame=0;
    const size=map.getSize(),dpr=Math.min(2,window.devicePixelRatio||1);
    if(!size.x||!size.y)return;
    canvas.width=size.x*dpr;canvas.height=size.y*dpr;
    canvas.style.width=size.x+"px";canvas.style.height=size.y+"px";
    L.DomUtil.setPosition(canvas,map.containerPointToLayerPoint([0,0]));
    const ctx=canvas.getContext("2d");ctx.scale(dpr,dpr);ctx.fillStyle="#f8f5ec";ctx.fillRect(0,0,size.x,size.y);
    const bounds=map.getBounds(),nw=map.project(bounds.getNorthWest(),tileZoom),se=map.project(bounds.getSouthEast(),tileZoom);
    const factor=map.getZoomScale(map.getZoom(),tileZoom), visible=[];
    for(let x=Math.max(west,Math.floor(nw.x/256));x<=Math.min(east,Math.floor(se.x/256));x++)
      for(let y=Math.max(north,Math.floor(nw.y/256));y<=Math.min(south,Math.floor(se.y/256));y++) {
        const data=tile(x,y);
        if(data)visible.push({data,x:(x*256-nw.x)*factor,y:(y*256-nw.y)*factor,r:256*factor/extent});
      }
    drawStreets(ctx,visible,size.x,size.y);drawHeat(ctx,size.x,size.y);
  }
  function schedule(){if(!frame)frame=requestAnimationFrame(paint);}
  function createMap() {
    map=L.map("street-map",{zoomControl:false,minZoom:10,maxZoom:18,zoomSnap:.25,zoomDelta:1,
      zoomAnimation:false,preferCanvas:true,attributionControl:true}).setView([13.76,100.52],12);
    map.setMaxBounds([map.unproject([west*256,north*256],tileZoom), map.unproject([(east+1)*256,(south+1)*256],tileZoom)]);
    map.attributionControl.setPrefix(false);
    map.attributionControl.addAttribution('<a href="https://openfreemap.org/">OpenFreeMap</a> · <a href="https://openmaptiles.org/">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>');
    L.control.zoom({position:"bottomright"}).addTo(map);
    L.control.scale({imperial:false,position:"bottomleft"}).addTo(map);
    const fit=L.control({position:"bottomright"});
    fit.onAdd=()=>{const b=L.DomUtil.create("button","map-fit");b.textContent="Zoom to cameras";L.DomEvent.disableClickPropagation(b);
      b.onclick=()=>fitPoints();return b;}; fit.addTo(map);
    canvas=L.DomUtil.create("canvas","camera-streets",map.getPane("tilePane"));
    markerLayer=L.layerGroup().addTo(map);
    observer=new ResizeObserver(()=>{map.invalidateSize();schedule();});observer.observe(map.getContainer());
    map.on("move zoom resize viewreset",schedule);
    map.on("popupclose",()=>{activePopup=null;});
  }
  function fitPoints(){
    if(!state.points.length)return;
    const bounds=L.latLngBounds(state.points.map(p=>[p.lat,p.lon]));
    map.fitBounds(bounds,{padding:[30,30],maxZoom:state.points.length===1?16:15,animate:false});
  }
  function reading(p,key){
    if(p[key]===null)return "No reading";
    const hours=p[key+"Hours"];
    const unit=key==="rain"?" mm/h":"%";
    return p[key].toFixed(2)+unit+" ("+hours+" recorded "+(hours===1?"hour":"hours")+")";
  }
  function addMarkers() {
    const prior=activePopup;markerLayer.clearLayers();markers=[];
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
      markers.push([p.id,marker]);
      if(prior===p.id)marker.openPopup();
    });
    for(const report of state.complaints){
      const tip=document.createElement("span");tip.textContent="Complaint "+report.id+" · "+report.time.slice(0,16).replace("T"," ")+" Bangkok time · Nearby camera #"+report.cam;
      L.circleMarker([report.lat,report.lon],{radius:3.5,color:"#fff",weight:1,fillColor:"#dc182e",fillOpacity:1})
        .bindTooltip(tip).addTo(markerLayer);
    }
  }
  function legend(){
    const node=document.getElementById("map-legend"), traffic=metric()!=="rain";
    node.replaceChildren();
    const scale=document.createElement("div");
    scale.className="map-key-scale";
    const title=document.createElement("strong");
    title.textContent={traffic:"Busy hours · moderate or heavy",rain:"Average hourly rain",congestion:"Heavy traffic hours"}[metric()];
    scale.appendChild(title);
    const bar=document.createElement("div");
    bar.className="map-ramp";
    bar.style.background="linear-gradient(90deg,"+currentRamp().map(([v,c])=>"rgb("+c.join(",")+") "+(traffic?v:v*100)+"%").join(",")+")";
    const ends=document.createElement("div");
    ends.className="map-key-range";
    ends.append(traffic?"0%":"0",bar,traffic?"100%":state.maxRain+" mm/h");
    if(state.points.some(p=>p[metric()]!==null)) scale.appendChild(ends);
    node.appendChild(scale);

    const symbols=document.createElement("div");
    symbols.className="map-key-symbols";
    const keys=[["★","Near adaptive signals"],["●","Other signal locations"],["•","Outside signal areas"]];
    if(state.points.some(p=>p[metric()]===null)) keys.push(["◌","No reading"]);
    if(state.complaints.length) keys.push(["●","Complaint"]);
    for(const [symbol,label] of keys){
      const item=document.createElement("span"),icon=document.createElement("b");
      icon.textContent=symbol;
      icon.setAttribute("aria-hidden","true");
      if(label==="Complaint") icon.className="complaint-key";
      item.append(icon,label);
      symbols.appendChild(item);
    }
    node.appendChild(symbols);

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
    map.invalidateSize();const key=data.focus+"|"+data.group+"|"+data.district;
    if(fitKey!==key&&data.points.length){fitPoints();fitKey=key;}
    addMarkers();legend();schedule();return String(data.points.length);
  }}});
})();
