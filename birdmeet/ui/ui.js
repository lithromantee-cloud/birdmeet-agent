"use strict";
const $ = id => document.getElementById(id);
async function api(path, body = {}) {
  const res = await fetch("/" + path, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) throw Error(data.error || "请求失败，请检查启动参数。");
  return data;
}
function report(err) {
  $("error").textContent = err.message || "无法连接，请检查服务。";
}
function record(target, text) {
  const node = document.createElement("div");
  node.className = "record";
  node.textContent = text;
  $(target).append(node);
}
let current, tip = false, picked = null, seq = 0;
function render() {
  const q = current;
  $("number").textContent = tip ? "复盘提示" : "辨识练习  /  " + String(seq + 1).padStart(2, "0");
  $("question").textContent = tip ? q.tip : q.question;
  $("source").textContent = tip ? "蜂鸟自然 · 观鸟提示" : q.source;
  $("switch").textContent = tip ? "回到观察题 ↩" : "复盘提示 ↗";
  $("choices").replaceChildren();
  $("feedback").textContent = "";

  $("next").textContent = tip ? "换个提示 →" : picked === null ? "换一题 →" : "继续答题 →";
  if (tip) return;
  q.choices.forEach((v, i) => {
    const b = document.createElement("button");
    b.textContent = (i ? "B　" : "A　") + v;
    b.onclick = () => {
      picked = i;
      render();
    };
    if (picked !== null) {
      b.disabled = true;
      b.className = i === q.answer ? "right" : "wrong";
    }
    $("choices").append(b);
  });
  if (picked !== null) $("feedback").textContent =
    (picked === q.answer ? "答对了！" : "参考答案为 " + (q.answer ? "B" : "A") + "。") + q.why;
}
async function load(number) {
  $("next").disabled = true;
  try {
    current = await api("inspire", {number});
    seq = number;
    picked = null;
    render();
  } catch(e) { report(e); } finally { $("next").disabled = false; }
}
$("switch").onclick = () => { if (current) { tip = !tip; render(); } };
$("next").onclick = () => load(seq + 1);
let generated = "";
function draft(text) {
  $("notes").open = true;
  const note = $("note");
  if (!note.value.trim() || note.value === generated) {
    note.value = generated = text;
    $("error").textContent = "";
  } else {
    $("error").textContent = "已保留你编辑的草稿。请先保存或清空草稿，再整理新内容。";
  }
  note.focus();
}
let area = null;
let revision = 0;
function clearArea() {
  revision++;
  invalidate();
  area = null;
  $("activeArea").textContent = "";
  $("near").replaceChildren();
}
$("areaForm").oninput = clearArea;

$("clearArea").onclick = () => {
  clearArea();
  for (const id of ["lat","lon","city","month"]) $(id).value = "";
  $("cities").replaceChildren();
};
$("findCity").onsubmit = async e => {
  e.preventDefault();
  clearArea();
  $("cities").textContent = "正在查询…";
  const request = revision;
  try {
    const places = await api("geocode", {text:$("city").value});
    if (revision !== request) return;
    $("cities").textContent = places.length ? "" : "没有结果，请换个地名。";
    for (const p of places) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = p.label + " (" + p.lat + ", " + p.lon + ")";
      button.onclick = () => {
        clearArea();
        $("lat").value = p.lat;
        $("lon").value = p.lon;
        $("cities").textContent = "已选 " + p.label;
      };
      $("cities").append(button);
    }
  } catch(err) { $("cities").textContent = err.message; }
};
$("areaForm").onsubmit = async e => {
  e.preventDefault();
  clearArea();
  const request = revision;
  const query = Object.fromEntries(["lat","lon","radius","month"].map(k => [k, Number($(k).value)]));
  try {
    const result = await api("nearby", {area:query});
    if (revision !== request) return;
    area = query;
    $("activeArea").textContent = query.month + " 月 · " + query.radius + " 公里内 · 名录中有记录的鸟种 " + result.total + " 种";
    record("near", result.total ? result.hits.map(([name,n]) => name + " · " + n + " 条").join("\n") :
      "未匹配到观察记录。可扩大半径或更换月份，仍可继续识鸟。");
  } catch(err) { report(err); }
};
let requestId = 0;
function invalidate() {
  requestId++;
  $("thread").replaceChildren();
}
$("clue").oninput = invalidate;
$("reset").onclick = () => {
  $("clearArea").click();
  $("clue").value = "";
  $("clue").focus();
};
$("search").onsubmit = async e => {
  e.preventDefault();
  const text = $("clue").value.trim();
  if (!text || !state.count) return;
  const id = ++requestId;
  const button = $("search").querySelector(".primary");
  button.disabled = true;
  try {
    const result = await api("identify", {area, text});
    if (id !== requestId) return;
    $("thread").replaceChildren();
    record("thread", [result.lines.length ? "候选 · 待核实" : "", ...result.lines, result.question].filter(Boolean).join("\n"));
    $("error").textContent = "";
  } catch(e) { report(e); } finally { button.disabled = false; }
};
$("draft").onclick = () => {
  const text = $("clue").value.trim();
  draft([text && "观察原文\n" + text, $("activeArea").textContent, $("thread").textContent].filter(Boolean).join("\n\n"));
};
$("lookup").onsubmit = async e => {
  e.preventDefault();
  const button = $("lookup").querySelector("button");
  button.disabled = true;
  $("results").textContent = "查找中…";
  try {
    const result = await api("reference", {text:$("topic").value, summarize:$("summarize").checked});
    $("results").textContent = result.docs.length ? "" : "没有匹配的资料，请输入完整文件名（不含 .md）。";
    if (result.summary) record("results", "模型整理 · 请核实\n" + result.summary);
    result.docs.forEach(d => record("results", d.source + "\n" + d.excerpt));
  } catch(e) { $("results").textContent = ""; report(e); } finally { button.disabled = false; }
};
function notes() { return JSON.parse(localStorage.getItem("bm.notes") || "[]"); }
function list() {
  $("records").replaceChildren();
  notes().forEach(n => record("records", "保存于 " + n.date + "\n" + n.text));
  $("download").disabled = !notes().length;
}
$("save").onsubmit = e => {
  e.preventDefault();
  const text = $("note").value.trim();
  if (!text) return;
  try {
    localStorage.setItem("bm.notes", JSON.stringify([{date:new Date().toLocaleString(), text}, ...notes()]));
    $("note").value = "";
    generated = "";
    $("error").textContent = "";
    list();
  } catch(e) { report(e); }
};
$("download").onclick = () => {
  const md = notes().map(n => "## 保存于 " + n.date + "\n\n" + n.text).join("\n\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([md], {type:"text/markdown"}));
  a.download = "birdmeet-notes.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
};
let state = {};
async function init() {
  state = await api("state");
  $("status").textContent = state.count ? "本地名录 · " + state.count + " 条" : "未加载名录";
  $("guide").textContent = state.count ? "对照照片或笔记，随时修改线索并重新核对。" :
    "可先整理文字笔记。启动时加 --data 名录路径 即可核对候选。";
  $("search").querySelector(".primary").disabled = !state.count;
  $("libHelp").textContent = "输入完整主题，例如「湿地」可匹配「湿地.md」。";
  $("place").hidden = !state.locations && !state.geocode;
  $("library").hidden = !state.library;
  $("search").querySelector(".primary").hidden = !state.count;
  $("findCity").hidden = !state.geocode;
  $("areaForm").hidden = !state.locations;
  $("locationHelp").textContent = state.locations ?
    "按 WGS84 坐标汇总历年同月记录，最多展示 30 种。记录数不代表出现概率。" :
    "启动时用 --observations 指定 SQLite 观察库，配合 --data 名录可查看附近鸟种。加 --geocode 可查询城市坐标。";
  $("modelOption").hidden = !state.model;
  if (state.provider) $("provider").textContent = "将本次问题和命中资料的文件名与摘录发送至 " + state.provider + " 整理";

  try { list(); } catch(e) { report(e); }
  await load(0);
}
init().catch(report);
