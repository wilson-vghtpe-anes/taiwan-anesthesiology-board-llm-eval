#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""8_classify_html.py — 把 192 題做成一頁本機認知層次分類工具。

用法:
    python src/8_classify_html.py
    # 輸出 out/classify/classify.html，用瀏覽器開啟即可。把同一份檔寄給五位評分者。

分類維度（2026-09-12 定案，二分）:
    recall      記憶背誦題——答案是單一事實，直接從記憶提取
    non_recall  非記憶背誦題——需理解、應用、整合或臨床判斷

評分者（2026-09-13 改為五位）：各自獨立判讀，最終類別以多數決決定，
不開共識會議（理由見 9_classify_ingest.py）。評分者欄請填發給各人的代號
（R1–R5），避免五人中有人撞名或同一人寫法不一，被 ingest 當成不同人。

三個設計決定:
  1. **題目以固定亂數順序呈現**（--seed，預設 20260912），所有評分者順序相同。
     照 113→114 的原順序排會讓評分者疲勞與年度相關，而年度正是污染分析的
     比較軸；打亂後疲勞平均分攤到兩個年度。
  2. **刻意不含任何模型成績。** 分類若看過正確率，就是用結果反推類別。
     本頁不讀 scored.csv / analysis 的任何檔案。
  3. **標準答案預設隱藏、可逐題展開**，且匯出檔以 saw_answer 欄記錄該題
     有沒有被展開過。讓「有沒有看答案」成為可稽核的事實，而非假設。
     （--no-answers 可完全不嵌入答案。）

本檔只組裝 HTML，不在終端機輸出任何一題的答案內容。

跨電腦作業：進度存在該台電腦該個瀏覽器的 localStorage，不會跟著檔案走。
換機器時把 classify.html 與匯出的 CSV 一起帶，開啟後按「匯入 CSV」接續。
匯出的 CSV 就是可攜的進度檔。
"""
import argparse
import csv
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_items(path):
    rows = [json.loads(l) for l in path.open(encoding="utf-8") if l.strip()]
    if not rows:
        sys.exit(f"讀不到題目：{path}")
    return rows


def load_gold(path):
    """只取 item_id → gold 字串，供頁面展開用。不在此處印出任何內容。"""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig") as f:
        return {r["item_id"]: (r.get("gold") or "").strip()
                for r in csv.DictReader(f)}


def build_cases(items, gold, seed):
    order = list(items)
    random.Random(seed).shuffle(order)
    cases = []
    for i, it in enumerate(order, 1):
        cases.append({
            "n": i,
            "id": it["item_id"],
            "year": it.get("exam_year"),
            "num": it.get("number"),
            "stem": it["stem"],
            "opts": [[o["label"], o["text"]] for o in it["options"]],
            "gold": gold.get(it["item_id"], ""),
        })
    return cases


TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>認知層次分類 — 麻醉專科筆試 192 題</title>
<style>
:root{
  --bg:#F3F5F6; --card:#FFFFFF; --ink:#16232B; --ink2:#48606C; --ink3:#7D939E;
  --rule:#D5DEE1; --rule2:#E8EDEF;
  --l1:#0D6E78; --l1bg:#E2EFF0;
  --l2:#8A4A16; --l2bg:#F6EBDF;
  --flag:#9B3A2F; --flagbg:#F8E8E5;
  --mono:"IBM Plex Mono",ui-monospace,Consolas,Menlo,monospace;
  --sans:system-ui,-apple-system,"Noto Sans TC","Microsoft JhengHei",sans-serif;
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#0E1518; --card:#161F23; --ink:#E8EEF0; --ink2:#A9BEC5; --ink3:#7A9099;
    --rule:#28363B; --rule2:#1D282C;
    --l1:#58BDC6; --l1bg:#122E32;
    --l2:#D8A263; --l2bg:#2A2113;
    --flag:#E08877; --flagbg:#2C1A17;
  }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
     font-size:16px;line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:960px;margin:0 auto;padding:0 18px 64px}

header{position:sticky;top:0;z-index:20;background:var(--bg);
       border-bottom:1px solid var(--rule);padding:12px 0 10px}
.hrow{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center}
h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.01em}
.who{display:flex;align-items:center;gap:7px;margin-left:auto}
label.lbl{font-family:var(--mono);font-size:11px;color:var(--ink3);
          letter-spacing:.06em;text-transform:uppercase}
input[type=text]{font-family:var(--sans);font-size:14px;padding:5px 9px;
  border:1px solid var(--rule);border-radius:3px;background:var(--card);color:var(--ink)}
input#rater{width:120px}
input#jump{width:62px;font-family:var(--mono)}
button{font-family:var(--sans);font-size:13px;padding:6px 12px;cursor:pointer;
  border:1px solid var(--rule);border-radius:3px;background:var(--card);color:var(--ink)}
button:hover{border-color:var(--ink3)}
button:focus-visible,input:focus-visible{outline:2px solid var(--l1);outline-offset:1px}

.bar{height:5px;background:var(--rule2);border-radius:3px;overflow:hidden;margin-top:10px}
.bar i{display:block;height:100%;background:var(--l1);width:0;transition:width .2s}
.counts{font-family:var(--mono);font-size:11.5px;color:var(--ink3);
        margin-top:7px;display:flex;flex-wrap:wrap;gap:6px 18px}
.counts b{color:var(--ink2);font-weight:500}

details.book{margin:18px 0 0;background:var(--card);border:1px solid var(--rule);border-radius:4px}
details.book>summary{cursor:pointer;padding:12px 16px;font-size:13.5px;font-weight:600;
  list-style:none;display:flex;align-items:center;gap:8px}
details.book>summary::-webkit-details-marker{display:none}
details.book>summary::before{content:"▸";color:var(--ink3);font-size:12px}
details.book[open]>summary::before{content:"▾"}
.bookbody{padding:0 20px 18px;font-size:14.5px;color:var(--ink2);border-top:1px solid var(--rule2);padding-top:16px}
.bookbody h3{font-size:13px;margin:16px 0 6px;color:var(--ink);letter-spacing:.02em}
.bookbody h3:first-child{margin-top:0}
.bookbody ol{margin:6px 0;padding-left:20px}
.bookbody li{margin:5px 0}
.tag{font-family:var(--mono);font-size:11px;padding:2px 7px;border-radius:3px;
     border:1px solid currentColor;white-space:nowrap}
.tag.a{color:var(--l1);background:var(--l1bg)}
.tag.b{color:var(--l2);background:var(--l2bg)}

.card{background:var(--card);border:1px solid var(--rule);border-radius:4px;
      margin-top:18px;padding:22px 26px}
.meta{font-family:var(--mono);font-size:11.5px;color:var(--ink3);
      display:flex;gap:16px;flex-wrap:wrap;margin-bottom:14px}
.meta .done{color:var(--l1)}
.stem{font-size:17.5px;line-height:1.72;white-space:pre-wrap;word-break:break-word}
ul.opts{list-style:none;margin:18px 0 0;padding:0;display:flex;flex-direction:column;gap:9px}
ul.opts li{display:grid;grid-template-columns:30px minmax(0,1fr);gap:8px;
  font-size:16px;line-height:1.6}
ul.opts .lab{font-family:var(--mono);color:var(--ink3);font-size:14px;padding-top:1px}

.ansbox{margin-top:18px;padding-top:14px;border-top:1px dashed var(--rule)}
.ansbtn{font-family:var(--mono);font-size:11.5px;color:var(--ink3);background:none;
        border:1px dashed var(--rule);padding:5px 11px}
.ansval{font-family:var(--mono);font-size:15px;color:var(--l1);font-weight:500}

.choose{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:22px}
@media (max-width:620px){.choose{grid-template-columns:1fr}}
.choose button{padding:16px 14px;font-size:15px;font-weight:600;border-radius:4px;
  text-align:left;line-height:1.45;border-width:2px}
.choose button .k{font-family:var(--mono);font-size:11px;font-weight:400;
  display:block;color:var(--ink3);margin-top:5px;letter-spacing:.04em}
#b1{border-color:var(--l1)}
#b1.on{background:var(--l1bg);color:var(--l1)}
#b2{border-color:var(--l2)}
#b2.on{background:var(--l2bg);color:var(--l2)}

.extra{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-top:16px}
#note{flex:1;min-width:200px}
#bflag{border-color:var(--rule)}
#bflag.on{background:var(--flagbg);color:var(--flag);border-color:var(--flag)}

nav.pager{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:20px}
nav.pager .sp{flex:1}
.hint{font-family:var(--mono);font-size:11px;color:var(--ink3);margin-top:16px;line-height:1.8}
.io{display:flex;flex-wrap:wrap;gap:10px;margin-top:26px;padding-top:18px;border-top:1px solid var(--rule)}
.warn{background:var(--flagbg);color:var(--flag);border:1px solid var(--flag);
  border-radius:3px;padding:10px 14px;font-size:13.5px;margin-top:14px;display:none}
.warn.show{display:block}
</style>
</head>
<body>
<div class="wrap">

<header>
  <div class="hrow">
    <h1>認知層次分類 · 麻醉專科筆試 192 題</h1>
    <div class="who">
      <label class="lbl" for="rater">評分者</label>
      <input type="text" id="rater" placeholder="代號，如 R1" autocomplete="off">
    </div>
  </div>
  <div class="bar"><i id="prog"></i></div>
  <div class="counts">
    <span>進度 <b id="cdone">0</b> / <b id="ctot">0</b></span>
    <span>記憶背誦 <b id="c1">0</b></span>
    <span>非記憶背誦 <b id="c2">0</b></span>
    <span>存疑 <b id="cf">0</b></span>
    <span>未判 <b id="cu">0</b></span>
  </div>
  <div class="warn" id="warn">請先在右上角填入發給您的評分者代號（R1–R5），進度才會分開儲存。</div>
</header>

<details class="book" id="book">
  <summary>判定準則（請先讀一次，判定不確定時回來看）</summary>
  <div class="bookbody">
    <h3>兩個類別</h3>
    <p><span class="tag a">記憶背誦題</span> 答案是<strong>單一事實</strong>，直接從記憶提取即可作答。
    典型為定義、分類、劑量、正常值、機轉名稱、藥物特性列舉。</p>
    <p><span class="tag b">非記憶背誦題</span> 需要<strong>理解、把原理套用到題目給的資料或情境、
    整合兩項以上資訊，或做臨床判斷取捨</strong>才能作答。</p>

    <h3>判定錨點（照順序套用，能提高評分者間的一致性）</h3>
    <ol>
      <li>問「作答時需要幾個<strong>推論步驟</strong>」，不是「題目難不難」。
          零步驟（直接提取記憶）＝記憶背誦題。冷僻的事實題仍然是記憶背誦題。</li>
      <li>答案若能在教科書索引條目下<strong>逐字找到</strong> → 記憶背誦題。</li>
      <li>題目給了病人資料、數值或情境，而且<strong>必須用到那些資料</strong>才選得出答案
          → 非記憶背誦題。若情境只是裝飾、拿掉也能作答 → 記憶背誦題。</li>
      <li>需要<strong>計算</strong>才能得到答案 → 非記憶背誦題。</li>
      <li><strong>否定式題幹</strong>（下列何者「不」是…）本身不改變層次。
          照樣問需要幾個推論步驟。本題庫約六成題目為否定式，請勿因此一律歸為較高層次。</li>
      <li>兩個都說得通時，以<strong>錨點 1</strong> 為準。</li>
    </ol>

    <h3>作業方式</h3>
    <ol>
      <li>本題庫由<strong>五位評分者</strong>各自判定。請<strong>獨立判定</strong>，全部判完、匯出之前不要與其他評分者討論題目。五份獨立結果用來計算一致性係數（Fleiss' κ 等），事先討論會讓這個數字失去意義。</li>
      <li>最終類別以<strong>五人多數決</strong>決定，不另開共識會議。請照您自己的判斷作答，不必猜測別人會怎麼選。</li>
      <li>評分者欄請填<strong>發給您的代號</strong>（R1–R5），換電腦接續時也要填同一個代號。</li>
      <li>不確定的題目仍請<strong>選一個</strong>，再按「存疑」標記起來。不要留空——缺一票該題就無法多數決。</li>
      <li>標準答案預設隱藏。需要時可逐題展開；系統會記錄哪幾題被展開過，這是方法學上要揭露的事實，不是對您的監看。</li>
      <li>全部判完後按<strong>「匯出 CSV」</strong>，把檔案回傳即可。</li>
    </ol>
    <h3>約需時間</h3>
    <p>192 題，每題約 20–40 秒，合計約 1–2 小時。可隨時關閉，進度會自動保留在這台電腦的這個瀏覽器。</p>
  </div>
</details>

<div class="card">
  <div class="meta">
    <span>第 <b id="mn">1</b> / <span id="mtot">192</span> 題</span>
    <span id="mid">—</span>
    <span id="mopt">—</span>
    <span id="mdone"></span>
  </div>
  <div class="stem" id="stem">載入中…</div>
  <ul class="opts" id="opts"></ul>

  <div class="ansbox" id="ansbox">
    <button class="ansbtn" id="ansbtn" type="button">顯示標準答案</button>
    <span class="ansval" id="ansval" hidden></span>
  </div>

  <div class="choose">
    <button id="b1" type="button">記憶背誦題<span class="k">按 1 — 直接從記憶提取單一事實</span></button>
    <button id="b2" type="button">非記憶背誦題<span class="k">按 2 — 需理解／應用／整合／判斷</span></button>
  </div>

  <div class="extra">
    <button id="bflag" type="button">標記存疑（F）</button>
    <input type="text" id="note" placeholder="備註（選填）" autocomplete="off">
  </div>

  <nav class="pager">
    <button id="prev" type="button">← 上一題</button>
    <button id="next" type="button">下一題 →</button>
    <span class="sp"></span>
    <label class="lbl" for="jump">跳到</label>
    <input type="text" id="jump" placeholder="第幾題" inputmode="numeric" autocomplete="off">
    <button id="bnext" type="button">跳到下一個未判 ⏎</button>
  </nav>

  <div class="hint">
    鍵盤：<b>1</b> 記憶背誦 · <b>2</b> 非記憶背誦 · <b>F</b> 存疑 · <b>←</b> <b>→</b> 前後題 ·
    <b>Enter</b> 下一個未判 · <b>A</b> 顯示答案<br>
    已判定的可以改：翻回該題再按另一個鍵即可，改判時不會自動跳走。
  </div>

  <div class="io">
    <button id="exp" type="button">匯出 CSV</button>
    <button id="imp" type="button">匯入 CSV</button>
    <input type="file" id="file" accept=".csv" hidden>
    <span class="sp"></span>
    <button id="clr" type="button">清除本機進度</button>
  </div>
</div>

<div class="hint" style="margin-top:22px">
  本頁為純本機檔案，不連任何外部服務，資料不會離開這台電腦。<br>
  本頁<strong>刻意不含任何模型作答或正確率</strong>：分類若看過成績，等於用結果反推類別。
</div>

</div>

<script>
const CASES = __DATA__;
const SEED = "__SEED__";
const KEYBASE = "cogclass_v1";

const $ = id => document.getElementById(id);
let V = {};          // { item_id: {v, flag, note, saw} }
let i = 0;           // 目前索引
let rater = "";

/* ---------- 儲存 ---------- */
const skey = () => KEYBASE + ":" + (rater || "_unnamed");
function load(){
  try{ V = JSON.parse(localStorage.getItem(skey()) || "{}"); }
  catch(e){ V = {}; }
}
function save(){
  try{ localStorage.setItem(skey(), JSON.stringify(V)); }catch(e){}
}

/* ---------- 繪製 ---------- */
function rec(){ const c = CASES[i]; return V[c.id] || (V[c.id] = {v:"",flag:false,note:"",saw:false}); }

function render(){
  const c = CASES[i], r = rec();
  $("mn").textContent = c.n;
  $("mid").textContent = c.id;
  $("mopt").textContent = c.opts.length + " 選 1";
  $("mdone").textContent = r.v ? "已判定" : "";
  $("mdone").className = r.v ? "done" : "";
  $("stem").textContent = c.stem;

  $("opts").innerHTML = "";
  for(const [lab, txt] of c.opts){
    const li = document.createElement("li");
    const s1 = document.createElement("span"); s1.className = "lab"; s1.textContent = "(" + lab + ")";
    const s2 = document.createElement("span"); s2.textContent = txt;
    li.append(s1, s2); $("opts").append(li);
  }

  // 答案
  const has = !!c.gold;
  $("ansbox").style.display = has ? "" : "none";
  if(has){
    if(r.saw){ $("ansval").hidden = false; $("ansval").textContent = "標準答案：" + c.gold;
               $("ansbtn").hidden = true; }
    else     { $("ansval").hidden = true;  $("ansbtn").hidden = false; }
  }

  $("b1").classList.toggle("on", r.v === "recall");
  $("b2").classList.toggle("on", r.v === "non_recall");
  $("bflag").classList.toggle("on", !!r.flag);
  $("note").value = r.note || "";
  counts();
}

function counts(){
  let d=0,a=0,b=0,f=0;
  for(const c of CASES){
    const r = V[c.id];
    if(r && r.v){ d++; if(r.v==="recall") a++; else b++; }
    if(r && r.flag) f++;
  }
  $("cdone").textContent=d; $("ctot").textContent=CASES.length;
  $("c1").textContent=a; $("c2").textContent=b; $("cf").textContent=f;
  $("cu").textContent=CASES.length-d;
  $("mtot").textContent=CASES.length;
  $("prog").style.width = (100*d/CASES.length).toFixed(1)+"%";
}

/* ---------- 動作 ---------- */
function setV(v){
  const r = rec();
  const wasEmpty = !r.v;
  r.v = v; save(); render();
  if(wasEmpty) nextTodo();      // 新判定才自動前進；改判時停在原地
}
function toggleFlag(){ const r=rec(); r.flag=!r.flag; save(); render(); }
function showAns(){ const r=rec(); r.saw=true; save(); render(); }
function go(n){ i = Math.max(0, Math.min(CASES.length-1, n)); render(); }
function nextTodo(){
  for(let k=1;k<=CASES.length;k++){
    const j=(i+k)%CASES.length;
    const r=V[CASES[j].id];
    if(!r || !r.v){ go(j); return; }
  }
  go(i);
}

$("b1").onclick = () => setV("recall");
$("b2").onclick = () => setV("non_recall");
$("bflag").onclick = toggleFlag;
$("ansbtn").onclick = showAns;
$("prev").onclick = () => go(i-1);
$("next").onclick = () => go(i+1);
$("bnext").onclick = nextTodo;
$("note").oninput = () => { rec().note = $("note").value; save(); };
$("jump").onchange = () => {
  const n = parseInt($("jump").value,10);
  if(n>=1 && n<=CASES.length) go(n-1);
  $("jump").value = "";
};
$("rater").oninput = () => {
  rater = $("rater").value.trim();
  try{ localStorage.setItem(KEYBASE+":last", rater); }catch(e){}
  $("warn").classList.toggle("show", !rater);
  load(); render();
};

document.onkeydown = e => {
  const t = e.target.tagName;
  if(t === "INPUT" || t === "TEXTAREA") return;
  if(e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key.toLowerCase();
  if(k === "1"){ e.preventDefault(); setV("recall"); }
  else if(k === "2"){ e.preventDefault(); setV("non_recall"); }
  else if(k === "f"){ e.preventDefault(); toggleFlag(); }
  else if(k === "a"){ e.preventDefault(); showAns(); }
  else if(e.key === "ArrowLeft"){ e.preventDefault(); go(i-1); }
  else if(e.key === "ArrowRight"){ e.preventDefault(); go(i+1); }
  else if(e.key === "Enter"){ e.preventDefault(); nextTodo(); }
};

/* ---------- 匯出／匯入 ---------- */
const HEAD = ["item_id","exam_year","number","display_order","cog_level",
              "flag","note","saw_answer","rater","seed"];
const q = s => '"' + String(s==null?"":s).replace(/"/g,'""') + '"';

$("exp").onclick = () => {
  if(!rater && !confirm("尚未填寫評分者代號，仍要匯出嗎？")) return;
  const undone = CASES.filter(c => !(V[c.id] && V[c.id].v)).length;
  if(undone && !confirm("還有 " + undone + " 題未判定。多數決需要每題都有您的一票。\n仍要匯出（當作進度檔）嗎？")) return;
  const who = (rater || "rater").replace(/[^\w一-鿿-]/g,"");
  const lines = [HEAD.join(",")];
  for(const c of CASES){
    const r = V[c.id] || {};
    lines.push([c.id, c.year, c.num, c.n, r.v||"", r.flag?"1":"0",
                r.note||"", r.saw?"1":"0", who, SEED].map(q).join(","));
  }
  const blob = new Blob(["﻿"+lines.join("\r\n")], {type:"text/csv;charset=utf-8"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "classify_" + who + ".csv";
  a.click();
};

$("imp").onclick = () => $("file").click();
$("file").onchange = ev => {
  const f = ev.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    const rows = parseCSV(rd.result.replace(/^﻿/,""));
    if(!rows.length){ alert("讀不到內容。"); return; }
    const head = rows[0].map(h=>h.trim());
    const ix = n => head.indexOf(n);
    const [ii,iv,ifl,inote,isaw] = [ix("item_id"),ix("cog_level"),ix("flag"),ix("note"),ix("saw_answer")];
    if(ii<0 || iv<0){ alert("缺少 item_id 或 cog_level 欄。"); return; }
    const known = new Set(CASES.map(c=>c.id));
    let add=0, chg=0, skip=0; const conflicts=[];
    for(const row of rows.slice(1)){
      const id = (row[ii]||"").trim(); if(!known.has(id)){ skip++; continue; }
      const v = (row[iv]||"").trim(); if(!v) continue;
      const cur = V[id];
      if(cur && cur.v && cur.v !== v){ conflicts.push(id+"："+cur.v+" → "+v); chg++; }
      else if(!cur || !cur.v){ add++; }
      V[id] = {v:v,
               flag: ifl>=0 ? (row[ifl]||"")==="1" : !!(cur&&cur.flag),
               note: inote>=0 ? (row[inote]||"") : ((cur&&cur.note)||""),
               saw:  isaw>=0 ? (row[isaw]||"")==="1" : !!(cur&&cur.saw)};
    }
    let msg = "新增 "+add+" 筆，覆蓋 "+chg+" 筆";
    if(skip) msg += "，略過 "+skip+" 筆不在本題庫的列";
    if(conflicts.length) msg += "\n\n判定衝突（將被覆蓋）：\n" + conflicts.slice(0,20).join("\n")
                              + (conflicts.length>20 ? "\n…共 "+conflicts.length+" 筆" : "");
    alert(msg);
    save(); render();
  };
  rd.readAsText(f, "utf-8");
  ev.target.value = "";
};

function parseCSV(text){
  const out=[]; let row=[], cell="", qd=false;
  for(let p=0;p<text.length;p++){
    const ch=text[p];
    if(qd){
      if(ch === '"'){ if(text[p+1] === '"'){ cell+='"'; p++; } else qd=false; }
      else cell+=ch;
    } else if(ch === '"'){ qd=true; }
    else if(ch === ","){ row.push(cell); cell=""; }
    else if(ch === "\n"){ row.push(cell); out.push(row); row=[]; cell=""; }
    else if(ch !== "\r"){ cell+=ch; }
  }
  if(cell.length || row.length){ row.push(cell); out.push(row); }
  return out.filter(r => r.length>1 || (r[0]||"").trim());
}

$("clr").onclick = () => {
  if(!confirm("清除這位評分者在這台電腦上的全部進度？此動作無法復原。\n建議先按「匯出 CSV」留底。")) return;
  V = {}; save(); go(0);
};

/* ---------- 啟動 ---------- */
try{ rater = localStorage.getItem(KEYBASE+":last") || ""; }catch(e){ rater = ""; }
$("rater").value = rater;
$("warn").classList.toggle("show", !rater);
load();
if(!Object.keys(V).length) $("book").open = true;
let first = 0;
for(let k=0;k<CASES.length;k++){ const r=V[CASES[k].id]; if(!r || !r.v){ first=k; break; } }
go(first);
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="產生認知層次分類頁面（本機單檔）")
    ap.add_argument("--corpus", default="data/corpus.jsonl")
    ap.add_argument("--answers", default="data/answers.csv")
    ap.add_argument("--out", default="out/classify/classify.html")
    ap.add_argument("--seed", type=int, default=20260912,
                    help="呈現順序的亂數種子。所有評分者必須用同一個種子")
    ap.add_argument("--no-answers", action="store_true",
                    help="完全不把標準答案嵌入頁面")
    args = ap.parse_args()

    items = load_items(ROOT / args.corpus)
    gold = {} if args.no_answers else load_gold(ROOT / args.answers)
    cases = build_cases(items, gold, args.seed)

    data = json.dumps(cases, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__DATA__", data).replace("__SEED__", str(args.seed))

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")

    # 呈現順序另存一份，方便日後核對「所有評分者看到的順序相同」
    order_path = out.parent / "display_order.csv"
    with order_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["display_order", "item_id", "exam_year", "number", "seed"])
        for c in cases:
            w.writerow([c["n"], c["id"], c["year"], c["num"], args.seed])

    n_gold = sum(1 for c in cases if c["gold"])
    print(f"題數 {len(cases)}   呈現順序種子 {args.seed}")
    print(f"嵌入標準答案 {n_gold} 題"
          + ("（--no-answers，頁面不含答案）" if args.no_answers else "，頁面預設隱藏，逐題可展開"))
    print(f"已寫出: {out}")
    print(f"已寫出: {order_path}")
    print("把同一份 classify.html 寄給五位評分者，並各發一個代號（R1–R5）；"
          "單檔、離線、不連外部服務。")


if __name__ == "__main__":
    main()
