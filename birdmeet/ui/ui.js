"use strict";
const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("nav button")];
function show(page) {
  tabs.forEach(b => {
    const active = b.dataset.page === page;
    b.classList.toggle("active", active);
    $(b.dataset.page).hidden = !active;
  });
  $("error").textContent = "";
}
tabs.forEach(b => b.onclick = () => show(b.dataset.page));
show("inspire");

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
  $("number").textContent = tip ? "野外练习" : "观察题  /  " + String(seq + 1).padStart(2, "0");
  $("question").textContent = tip ? q.tip : q.question;
  $("source").textContent = tip ? "蜂鸟自然 · 观鸟提示" : q.source;
  $("switch").textContent = tip ? "回到观察题 ↩" : "观鸟提示 ↗";
  $("choices").replaceChildren();
  $("feedback").textContent = "";
  $("later").hidden = tip || picked !== null;
  $("next").textContent = tip ? "换个提示 →" : picked === null ? "换一题 →" : "继续答题 →";
  if (tip) return;
  q.choices.forEach((v, i) => {
    const b = document.createElement("button");
    b.textContent = (i ? "B　" : "A　") + v;
    b.onclick = () => {
      picked = i;
      try {
        if (localStorage.getItem("bm.later") === String(seq)) localStorage.removeItem("bm.later");
      } catch(e) { report(e); }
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
$("later").onclick = () => {
  try {
    localStorage.setItem("bm.later", String(seq));
    show("observe");
    $("error").textContent = "已保留本题，回到灵感即可继续。";
  } catch(e) { report(e); }
};
$("start").onclick = () => { show("observe"); $("clue").focus(); };
let historyLines = [];
$("reset").onclick = () => {
  historyLines = [];
  $("thread").replaceChildren();
  $("clue").value = "";
};
$("search").onsubmit = async e => {
  e.preventDefault();
  const text = $("clue").value.trim();
  if (!text || !state.count) return;
  const previous = historyLines;
  const button = $("search").querySelector(".primary");
  button.disabled = true;
  try {
    const result = await api("identify", {text:[...previous, text].join("，")});
    if (previous !== historyLines) return;
    historyLines.push(text);
    record("thread", ["观察 · " + text, ...result.lines, result.question].filter(Boolean).join("\n"));
    if ($("clue").value.trim() === text) $("clue").value = "";
    $("error").textContent = "";
  } catch(e) { report(e); } finally { button.disabled = false; }
};
$("draft").onclick = () => {
  const lines = [...historyLines, $("clue").value.trim()].filter(Boolean);
  if (lines.length) $("note").value = [$("note").value, lines.join("，")].filter(Boolean).join("\n");
  show("notes");
  $("note").focus();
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
  notes().forEach(n => record("records", n.date + "\n" + n.text));
  $("download").disabled = !notes().length;
}
$("save").onsubmit = e => {
  e.preventDefault();
  const text = $("note").value.trim();
  if (!text) return;
  try {
    localStorage.setItem("bm.notes", JSON.stringify([{date:new Date().toLocaleString(), text}, ...notes()]));
    $("note").value = "";
    list();
  } catch(e) { report(e); }
};
$("download").onclick = () => {
  const md = notes().map(n => "## " + n.date + "\n\n" + n.text).join("\n\n");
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
  $("guide").textContent = state.count ? "一次描述一只鸟，继续输入可补充线索。候选仅供核实。" :
    "启动时加上 --data 名录路径 即可识鸟。现在可以记录观察并整理成手记。";
  $("search").querySelector(".primary").disabled = !state.count;
  $("libHelp").textContent = state.library ? "输入完整主题，例如「湿地」可匹配「湿地.md」。" :
    "把个人资料存为主题名.md，启动时用 --library 指定文件夹。";
  $("lookup").hidden = !state.library;
  $("modelOption").hidden = !state.model;
  let number = 0;
  try { list(); number = Number(localStorage.getItem("bm.later")) || 0; } catch(e) { report(e); }
  await load(number);
}
init().catch(report);
