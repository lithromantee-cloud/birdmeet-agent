"use strict";
const $ = id => document.getElementById(id);
function report(err) {
  $("error").textContent = err.message || "无法连接，请检查服务。";
}
function record(target, text) {
  const node = document.createElement("div");
  node.className = "record";
  node.textContent = text;
  $(target).append(node);
}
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
function notes() { return JSON.parse(memory.getItem("bm.notes") || "[]"); }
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
    memory.setItem("bm.notes", JSON.stringify([{date:new Date().toLocaleString(), text}, ...notes()]));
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
"use strict";
let deck = [], cursor = 0, practiceRevision = 0, catalogTurn = 0;
function resetPractice() {
  practiceRevision++;
  if ($("rows")) $("rows").hidden = false;
  $("finish").hidden = true;
  deck = [];
  $("quizPhoto").hidden = true;
  $("quizPhoto").removeAttribute("src");
  for (const id of ["number","source","question","choices","feedback"]) $(id).replaceChildren();
  $("next").hidden = true;
  $("refresh").disabled = false;
  $("sources").open = true;
}
function setupPractice() {
  $("byCatalog").disabled = !state.count;
  $("byArea").disabled = !state.locations;
  $("byPhoto").disabled = !state.pillow;
  if (!state.pillow) $("byPhoto").checked = false;
  $("sourceHelp").textContent = [
    state.pillow ? "照片需先确认鸟名。日期来自 EXIF 或手填，地点可用别名。" : "可直接输入个人观察，不用上传照片。",
    state.count ? "已接入名录 " + state.count + " 条。" : "名录题需在本地版加载 CSV。",
    state.locations ? "周边题需先查观察地或启用照片 GPS 查询。" : "周边题需本地 SQLite 记录。",
    "没有足够证据时不出题。未确认的模型候选不作答案。"
  ].join("");
  $("sources").oninput = resetPractice;
  $("byManual").onchange = () => { $("facts").disabled = !$("byManual").checked; };
  $("refresh").onclick = generate;
  $("finish").onclick = resetPractice;
  $("next").onclick = () => {
    if (++cursor >= deck.length) return generate();
    present();
  };
}
function distinct(values) { return [...new Set(values.filter(Boolean))]; }
function shuffled(items) {
  const result = items.slice();
  for (let i=result.length-1; i>0; i--) {
    const j = Math.floor(Math.random()*(i+1));
    [result[i],result[j]] = [result[j],result[i]];
  }
  return result;
}
function practiceCards(records, options, nearby, context) {
  const cards = [];
  function add(question, answer, pool, source, why, photo) {
    const others = [];
    const start = Math.floor(Math.random() * pool.length);
    for (let i=0; i<pool.length && others.length<3; i++) {
      const v = pool[(start+i)%pool.length];
      if (v && v !== answer && !others.includes(v)) others.push(v);
    }
    if (!answer || !others.length) return;
    const choices = shuffled([answer, ...shuffled(others).slice(0, 3)]);
    cards.push({question, choices, answer:choices.indexOf(answer), source, why, photo});
  }
  function occurrence(hits, source, photo) {
    if (!options.area || !hits?.length) return;
    const ordered = [...hits].sort((a,b) => b[1]-a[1]);
    const [name,n] = ordered[0];
    const other = ordered.find(x => x[1] < n && x[0] !== name);
    if (other) add("这两种鸟中，哪一种在该范围的同月记录更多？", name,[other[0]],source,
      name + " 有 " + n + " 条，" + other[0] + " 有 " + other[1] + " 条。记录数受采样影响，不能据此认定照片物种。",photo);
  }
  occurrence(nearby, context);
  const names = distinct(records.map(r => r.name));
  const months = distinct(records.map(r => r.month));
  const sites = distinct(records.map(r => r.place));
  const byMark = new Map();
  const byName = new Map();
  for (const r of records) {
    if (!byName.has(r.name)) byName.set(r.name, []);
    byName.get(r.name).push(r);
    if (r.mark && r.name) {
      if (!byMark.has(r.mark)) byMark.set(r.mark,new Set());
      byMark.get(r.mark).add(r.name);
    }
  }
  for (const r of records) {
    if (r.photo && options.photo && r.name)
      add("你给这张照片确认的鸟名是什么？", r.name, names, r.source, "人工确认标签为 " + r.name + "。",r.photo);
    if (r.mark && r.name && byMark.get(r.mark).size === 1)
      add("你的记录把「" + r.mark + "」写在哪个鸟名下？", r.name,names,r.source,
        "原记录为「" + r.name + " · " + r.mark + "」。仅核对个人笔记。");
    if (options.date) {
      const match = byName.get(r.name);
      const subject = r.photo ? "这张照片" : "这批记录中的「" + r.name + "」";
      if (r.photo || (r.name && distinct(match.map(x=>x.month)).length === 1))
        add(subject + "对应哪个月份？",r.month,months,r.source,"记录的月份是 " + r.month + "。",r.photo);
      if (r.photo || (r.name && distinct(match.map(x=>x.place)).length === 1))
        add(subject + "对应哪个地点？",r.place,sites,r.source,"记录的地点为 " + r.place + "。",r.photo);
    }
    occurrence(r.hits,r.source + " · 原拍摄月 · " + r.radius + " 公里",r.photo);
  }
  return cards;
}
async function generate() {
  resetPractice();
  const version = practiceRevision;
  const options = {photo:$("byPhoto").checked && !$("byPhoto").disabled,
    date:$("byDate").checked, area:$("byArea").checked && !$("byArea").disabled};
  const records = [];
  if (options.photo || options.date || options.area) {
    for (const [i,r] of photos.entries()) {
      if (!r.thumbnail) continue;
      records.push({name:options.photo ? r.confirmed : "", photo:r.thumbnail, source:"照片 #" + (i+1),
        month:options.date && r.date ? Number(r.date.slice(5,7))+" 月" : "",
        place:options.date ? r.place : "",hits:r.nearby,radius:r.radius});
    }
  }
  const lines = $("facts").value.split(/\r?\n/);
  if ($("byManual").checked) {
    for (const [i,line] of lines.entries()) {
      if (!line.trim()) continue;
      const fields = line.split(/[|｜]/).map(s=>s.trim());
      const [name, place, month, mark] = fields;
      const m = Number(month?.replace(/月$/,""));
      if (!name || fields.length !== 4 || (month && !(Number.isInteger(m) && m>=1 && m<=12))) {
        $("feedback").textContent = "第 " + (i+1) + " 行需写成「鸟名 | 地点 | 月份 | 特征」，可留空后三项，月份填 1–12。";
        return;
      }
      records.push({name,place,month:month ? m+" 月" : "",mark,source:"自填观察 · 第 " + (i+1) + " 行"});
    }
  }
  const context = area ? "观察库 · " + area.month + " 月 · " + area.radius + " 公里" : "";
  const cards = practiceCards(records, options, places, context);
  if ($("byCatalog").checked && state.count) {
    $("refresh").disabled = true;
    try {
      const q = await api("inspire", {number:catalogTurn++});
      if (q.choices.length) cards.push(q);
    } catch (e) { report(e); } finally { $("refresh").disabled = false; }
  }
  if (version !== practiceRevision) return;
  if (!cards.length) {
    $("feedback").textContent = "还不能交叉核对。试试确认两种不同的鸟，或填写两行带不同月份、地点或特征的个人记录。周边题需要两种记录数不同的鸟。";
    return;
  }
  deck = shuffled(cards);
  cursor = 0;
  $("sources").open = false;
  present();
}
function present() {
  const q = deck[cursor];
  $("number").textContent = (cursor+1) + " / " + deck.length;
  $("quizPhoto").hidden = !q.photo;
  if (q.photo) $("quizPhoto").src = "data:image/jpeg;base64," + q.photo;
  $("source").textContent = "依据 · " + q.source;
  $("question").textContent = q.question;
  $("choices").replaceChildren();
  $("feedback").textContent = "";
  q.choices.forEach((v,i) => {
    const b = document.createElement("button");
    b.textContent = v;
    b.onclick = () => {
      [...$("choices").children].forEach((el,k) => {
        el.disabled = true;
        if (k === q.answer) el.className = "right";
        else if (k === i) el.className = "wrong";
      });
      $("feedback").textContent = (i === q.answer ? "答对了！" : "参考答案为「"+q.choices[q.answer]+"」。") + q.why;
    };
    $("choices").append(b);
  });
  $("next").hidden = false;
  $("finish").hidden = false;
  if ($("rows")) $("rows").hidden = !!q.photo;
  $("next").textContent = cursor+1 < deck.length ? "下一题 →" : "重新组题";
}

const examples = {"results": {"没看清": {"lines": ["1. 示例乙  支持「麻雀大小、白色」", "2. 示例甲  支持「麻雀大小、白色」"], "question": "能看清局部斑纹或颜色吗？更接近“红嘴”还是“黄嘴”？看不清也可以。"}, "黄嘴": {"lines": ["1. 示例甲  支持「麻雀大小、白色、黄嘴」", "2. 示例乙  支持「麻雀大小、白色」"], "question": ""}, "红嘴": {"lines": ["1. 示例乙  支持「麻雀大小、白色、红嘴」", "2. 示例甲  支持「麻雀大小、白色」"], "question": ""}}};
const memory = {
  values: new Map(),
  getItem(key) { return this.values.get(key) ?? null; },
  setItem(key, value) { this.values.set(key, value); },
};
const photos = [], places = [], state = {}, area = null;
function preview() {
  const counts = [[6, 1], [0, 4], [2, 5], [3, 0]][$("spot").selectedIndex * 2 + $("season").selectedIndex];
  const result = examples.results[$("mark").value];
  $("trialResult").replaceChildren();
  record("trialResult", "附近同月记录（模拟）\n示例甲 · " + counts[0] + " 条　示例乙 · " + counts[1] + " 条");
  record("trialResult", ["识鸟候选 · 待核实", ...result.lines, result.question].filter(Boolean).join("\n"));
}
for (const id of ["spot", "season", "mark"]) $(id).onchange = preview;
$("draft").onclick = () => {
  const text = ["演示观察", $("spot").value, $("season").value, "麻雀大小，白色，嘴色：" + $("mark").value].join(" · ");
  draft(text + "\n\n" + $("trialResult").lastElementChild.textContent);
};
$("status").textContent = "网页试用";
preview();
list();
setupPractice();
