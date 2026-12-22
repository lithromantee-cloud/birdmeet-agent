"use strict";
const photos = [], restored = new Map(), metrics = new Map();
let busy = false, paused = false, page = 0, copying = false;
function setupPhotos() {
  $("visionStatus").textContent = state.vision ? "BirdMeet DINOv2 · 本机" : "手动标注";
  $("visionHelp").textContent = !state.pillow ? "请先安装 requirements-photo.txt，然后重启服务。" :
    state.vision ? "单张或批量识别，确认鸟名后可整理副本和生成个人练习。" :
    "可手动确认照片。自动识别请下载模型包，启动时添加 --vision 指定目录。";
  const country=$("photoCountry"), sub=$("photoSub");
  $("rankSettings").hidden = !state.yolo && !state.regions.length;
  $("detectorSetting").hidden = !state.yolo;
  $("yolo").checked = state.yolo;
  $("regionSetting").hidden = !state.regions.length;
  country.add(new Option("全球", ""));
  for (const [c,s,n,total] of state.regions) {
    if (!s) country.add(new Option(c+" · "+n+"/"+total, c, false, c===state.country));
  }
  function coverage() {
    const group=state.regions.find(([c,s])=>c===country.value && s===sub.value);
    $("coverage").textContent=group ? "匹配 "+group[2]+" / "+group[3]+" 种 · 排除目录外鸟种" : "全球候选";
  }
  function populate(selected) {
    sub.replaceChildren(new Option("全部分区", ""));
    for (const [c,s,n,total] of state.regions) {
      if (c!==country.value || !s) continue;
      const option=new Option(s+" · "+n+"/"+total,s,false,s===selected);
      option.disabled=!n;
      sub.add(option);
    }
    sub.hidden=sub.length===1;
    coverage();
  }
  country.onchange=()=>populate("");
  sub.onchange=coverage;
  populate(state.subregion);
  $("gpsSetting").hidden = !state.locations;
  for (const id of ["files","folder"]) {
    $(id).disabled = !state.pillow;
    $(id).onchange = e => {
      const files = Array.from(e.target.files).filter(f => /\.(jpg|jpeg|png|webp)$/i.test(f.name));
      e.target.value = "";
      if (!files.length) return message("没有可处理的 JPEG、PNG 或 WebP。");
      if ($("gps").checked && !$("distance").checkValidity()) return message("请输入有效半径。");
      if (country.value && !state.regions.some(([c,s,n])=>c===country.value && s===sub.value && n))
        return message("所选区域没有匹配的模型学名，请换区。");
      resetPractice();
      for (const file of files) photos.push({file, status:"queued", confirmed:"", place:"",
        country:country.value, sub:sub.value, yolo:$("yolo").checked,
        gps:$("gps").checked && state.locations, radius:Number($("distance").value)||10});
      $("batch").hidden = false;
      $("filter").value = "all";
      page = 0;
      renderPhotos();
      processQueue();
    };
  }
  $("stop").onclick = () => {
    paused = !paused;
    $("stop").textContent = paused ? "继续" : "暂停";
    if (!paused) processQueue();
  };
  $("retry").onclick = () => {
    resetPractice();
    for (const r of photos) if (r.status==="error") r.status="queued";
    processQueue();
  };
  $("filter").onchange = () => { page=0; renderPhotos(); };
  $("prev").onclick = () => { page--; renderPhotos(); };
  $("more").onclick = () => { page++; renderPhotos(); };
  $("clearPhotos").onclick = () => {
    if (busy || copying || !confirm("清空本页照片与标注？未导出的标注将丢失。不会更改原文件。")) return;
    photos.length=0; restored.clear(); metrics.clear(); paused=false;
    $("stop").hidden = $("batch").hidden = true;
    message(""); $("rows").replaceChildren(); resetPractice();
  };
  $("restore").onchange = restore;
  $("manifest").onclick = () => downloadJSON("birdmeet-review.json", {
    version:1, photos:photos.filter(r=>r.id).map(r=>({id:r.id, file:r.file.name, confirmed:r.confirmed,
      date:r.date, place:r.place, region:r.region, detection:r.detection, worldwide:r.worldwide, candidates:r.candidates, crop:state.crop}))});
  $("archive").onclick = archive;
  $("metrics").onchange = () => { if (!$("metrics").checked) metrics.clear(); };
  $("metricsExport").onclick = () => {
    const values=[...metrics.values()];
    if (!values.length) return message("开启后，确认模型候选或手动更正鸟名，才会生成统计。");
    downloadJSON("birdmeet-feedback.json",{model:"birdmeet-dino-v7",crop:state.crop,
      reviewed:values.length,first:values.filter(i=>i===0).length,
      inFive:values.filter(i=>i>=0).length,other:values.filter(i=>i<0).length});
  };
}
function message(text) { $("progress").textContent = text; }
function progress() {
  const count = status => photos.filter(r=>r.status===status).length;
  message((paused?"已暂停 · ":"") + "完成 " + count("ok") + " / " + photos.length +
    "　待处理 " + count("queued") + "　失败 " + count("error") + "　已确认 " + photos.filter(r=>r.confirmed).length);
  $("retry").disabled = paused || busy || !count("error");
  $("clearPhotos").disabled = busy || copying;
  $("archive").disabled = busy || copying || !count("ok");
  $("manifest").disabled = !count("ok");
  $("refresh").disabled = busy;
}
async function processQueue() {
  if (busy || paused) return;
  busy = true;
  $("stop").hidden = false;
  $("stop").textContent = "暂停";
  try {
    for (const r of photos) {
      if (paused) break;
      if (r.status!=="queued") continue;
      progress();
      try {
        if (r.file.size > 48*1024*1024) throw Error("超过 48 MiB");
        const resp = await fetch("/photo",{method:"POST",body:r.file,headers:{
          "X-Country":encodeURIComponent(r.country),"X-Subregion":encodeURIComponent(r.sub),
          "X-Yolo":r.yolo?"yes":"no","Content-Type":"application/octet-stream","X-Use-GPS":r.gps?"yes":"no","X-Radius":String(r.radius)}});
        const data = await resp.json();
        if (!resp.ok) throw Error(data.error);
        Object.assign(r,data,{status:"ok",originalDate:data.date});
        if (restored.has(r.id)) Object.assign(r,restored.get(r.id));
      } catch(e) { r.status="error"; r.error=e.message; }
      const row = $("row"+photos.indexOf(r));
      if (row) row.replaceWith(photoRow(r));
      progress();
    }
  } finally {
    busy = false;
    $("stop").hidden = !photos.some(r=>r.status==="queued");
    if ($("stop").hidden) paused=false;
    if ($("filter").value!=="all" && !$("rows").contains(document.activeElement)) renderPhotos();
    progress();
  }
}
function element(tag,text) {
  const el=document.createElement(tag); el.textContent=text; return el;
}
function renderPhotos() {
  const filter=$("filter").value;
  const items=photos.filter(r=>filter==="all" || (filter==="pending" && !r.confirmed && r.status==="ok") ||
    (filter==="done" && r.confirmed) || (filter==="error" && r.status==="error"));
  const pages=Math.max(1,Math.ceil(items.length/8));
  page=Math.max(0,Math.min(pages-1,page));
  $("page").textContent=(page+1)+" / "+pages+" · "+items.length+" 张";
  $("prev").disabled=!page;
  $("more").disabled=page===pages-1;
  $("rows").replaceChildren(...items.slice(page*8,page*8+8).map(photoRow));
  progress();
}
function photoRow(r) {
  const i=photos.indexOf(r);
  const el=element("div",""); el.className="record photo"; el.id="row"+i;
  const pane=element("div","");
  pane.append(element("strong","#"+(i+1)+"　"+r.file.name));
  if (r.status!=="ok") {
    pane.append(element("p",r.status==="queued"?"等待处理":r.error));
    el.append(pane); return el;
  }
  const img=element("img",""); img.src="data:image/jpeg;base64,"+r.thumbnail; img.alt="照片 "+(i+1);
  if (r.detection.box) {
    const canvas=element("canvas","");
    canvas.setAttribute("aria-label","照片 "+(i+1)+" 的自动裁切范围");
    img.onload=()=>{
      const [w,h]=r.detection.size, [x,y,right,bottom]=r.detection.box;
      canvas.width=img.naturalWidth; canvas.height=img.naturalHeight;
      const ctx=canvas.getContext("2d");
      ctx.drawImage(img,0,0);
      ctx.scale(canvas.width/w,canvas.height/h);
      ctx.lineWidth=3*w/canvas.width; ctx.strokeStyle="#ffe778";
      ctx.strokeRect(x,y,right-x,bottom-y);
    };
    if (img.complete && img.naturalWidth) img.onload();
    el.append(canvas);
    pane.append(element("small","黄框为 YOLO 裁切范围 · 检测置信度 "+Math.round(r.detection.confidence*100)+"%"));
  } else {
    el.append(img);
    if (r.detection.mode==="small") pane.append(element("small","长边 ≤ 640 像素 · 直接分类"));
    if (r.detection.mode==="no_bird") pane.append(element("small","未检出鸟 · 请手动确认，或关闭自动选框后重新导入"));
  }
  el.append(pane);
  if (r.region) {
    pane.append(element("small",[r.region.country,r.region.subregion].filter(Boolean).join(" / ")+" · 限定 "+r.region.matched+" 种"));
    if (r.worldwide.length) {
      if (!r.candidates.some(n=>r.worldwide.includes(n)))
        pane.append(element("small","区域候选与全球前五没有重合，请核对区域名录或改用全球识别。"));
      const compare=element("details","");
      compare.append(element("summary","对照全球前五"), element("p",r.worldwide.join(" · ")));
      pane.append(compare);
    }
  }
  function input(label,key,type="text") {
    const field=element("input","");
    field.value=r[key]||""; field.type=type; field.placeholder=label;
    field.setAttribute("aria-label",label+" "+(i+1));
    field.maxLength=100;
    return field;
  }
  const answer=input("输入鸟名并确认","confirmed");
  const save=element("button","确认鸟名");
  const status=element("small",r.confirmed?"已确认 · "+r.confirmed:"待核对");
  if (r.names.length) {
    pane.append(element("small","视觉候选 · 点选后仍需确认"));
    for (const [j,name] of r.names.entries()) {
      const choice=element("button",(j+1)+" "+name);
      choice.title=r.candidates[j];
      choice.onclick=()=>{answer.value=name;answer.focus();};
      pane.append(choice);
    }
  }
  save.onclick=()=>{
    r.confirmed=answer.value.trim();
    status.textContent=r.confirmed?"已确认 · "+r.confirmed:"待核对";
    metrics.delete(r.id);
    if ($("metrics").checked && r.confirmed && r.names.length)
      metrics.set(r.id,r.names.findIndex((v,j)=>v===r.confirmed || r.candidates[j]===r.confirmed));
    resetPractice(); progress();
    if ($("filter").value!=="all") renderPhotos();
  };
  const cancel=element("button","撤销确认");
  cancel.onclick=()=>{answer.value="";save.click();};
  const date=input("拍摄日期","date","date"), place=input("地点别名（可选）","place");
  date.onchange=()=>{r.date=date.value; resetPractice();};
  place.oninput=()=>{r.place=place.value; resetPractice();};
  pane.append(answer,save,cancel,status,date,place);
  if (r.warning) pane.append(element("small",r.warning));
  if (r.gps) pane.append(element("small",r.nearby.length ?
    "原拍摄月 · "+r.radius+" 公里内记录："+r.nearby.map(([n,c])=>n+" "+c+"条").join("、") :
    "未匹配周边记录，请检查原拍摄日期、GPS 和观察库。"));
  return el;
}
function downloadJSON(name,data) {
  const a=element("a",""); a.download=name;
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
async function restore(e) {
  try {
    const file=e.target.files[0];
    if (!file || file.size>16000000) throw Error();
    const data=JSON.parse(await file.text());
    if (data.version!==1 || !Array.isArray(data.photos)) throw Error();
    const valid=new Map();
    for (const r of data.photos) {
      if (!/^[0-9a-f]{64}$/.test(r.id) || ![r.confirmed,r.place,r.date].every(v=>typeof v==="string" && v.length<=100) ||
          (r.date && !/^\d{4}-\d{2}-\d{2}$/.test(r.date))) throw Error();
      valid.set(r.id,{confirmed:r.confirmed,place:r.place,date:r.date});
    }
    for (const [id,r] of valid) restored.set(id,r);
    for (const r of photos) if (!r.confirmed && restored.has(r.id)) {
      const prior=restored.get(r.id);
      r.confirmed=prior.confirmed;
      r.date=r.date||prior.date;
      r.place=r.place||prior.place;
    }
    renderPhotos(); resetPractice(); message("已载入 "+valid.size+" 条标注。选择对应原图后按内容匹配。");
  } catch { message("无法读取，请使用本工具导出的 JSON 清单。"); }
  e.target.value="";
}
function safePart(text) {
  return text.replace(/[^\p{L}\p{N} _()-]/gu,"_").trim().slice(0,60)||"未填写";
}
async function archive() {
  if (!window.showDirectoryPicker) return message("请使用桌面 Chrome 或 Edge 整理副本。仍可导出 JSON 清单。");
  const items=photos.filter(r=>r.status==="ok").map((r,i)=>{
    const bird=safePart(r.confirmed||"待核对"), date=safePart(r.date||"日期未知");
    const groups={species:[bird,date],date:[date,bird],place:[safePart(r.place||"地点未知"),bird]};
    const ext=r.file.name.split(".").pop().toLowerCase();
    return {file:r.file,dirs:groups[$("order").value],name:(i+1)+"-"+safePart(r.file.name.split(".").slice(0,-1).join("."))+"."+ext};
  });
  let copied=0;
  copying=true; progress();
  try {
    const root=await window.showDirectoryPicker({mode:"readwrite"});
    const dir=await root.getDirectoryHandle("BirdMeet-"+crypto.randomUUID(),{create:true});
    for (const item of items) {
      let sub=dir;
      for (const name of item.dirs) sub=await sub.getDirectoryHandle(name,{create:true});
      const dest=await sub.getFileHandle(item.name,{create:true});
      await item.file.stream().pipeTo(await dest.createWritable());
      copied++; message("复制中 "+copied+" / "+items.length);
    }
    message("已复制 "+copied+" 张到新建的 "+dir.name+"。失败或待处理项未复制。");
  } catch(e) { message("已停止，成功复制 "+copied+" 张。原图未修改。"+e.name); }
  finally { copying=false; $("archive").disabled=false; $("clearPhotos").disabled=busy; }
}
