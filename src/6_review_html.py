#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""6_review_html.py — 把人工覆核佇列做成一頁本機判讀工具。

用法:
    python src/4_extract.py        # 先產生 review_sheet.csv 與 cases/
    python src/6_review_html.py    # 再產生 review.html

輸出 out/review/adjudication/main/review.html，用瀏覽器開啟即可。
所有需要人工判讀的佇列都集中在 out/review/，索引見該目錄的 INDEX.md。
純本機檔案，不連任何外部服務。

跨電腦作業：判讀進度存在**該台電腦該個瀏覽器**的 localStorage，
不會跟著檔案走。換機器時把 review.html 與「匯出 CSV」產生的檔案一起帶，
在新機器開啟後按「匯入 CSV」接續。匯出的 CSV 就是可攜的進度檔。

已判定的可以改：翻回該件（← → 或右上「跳到案件號」）再按別的鍵即可；
改判既有判定時不會自動跳走。匯入時若與現有判定衝突，會逐條列出後才覆蓋。

刻意不含標準答案：判讀的問題是「模型選了哪個選項」，不是「哪個選項才對」。
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 目前程式未用到此常數，保留只為標明預設佇列位置。
RD = ROOT / "out/review/adjudication/main"


def dedupe(rows):
    best = {}
    for r in rows:
        k = (r["model"], r["condition"], r["round"], r["item_id"],
             r.get("shuffle_seed"), r.get("arm", "default"))
        cur = best.get(k)
        if cur is None or (not cur.get("ok") and r.get("ok")):
            best[k] = r
    return list(best.values())


def shown_options(item, resp):
    """回傳模型實際看到的選項順序。label_map 是「新標籤→原標籤」。"""
    lm = (resp or {}).get("label_map") or {}
    if not lm or all(k == v for k, v in lm.items()):
        return [[o["label"], o["text"]] for o in item["options"]]
    by_label = {o["label"]: o["text"] for o in item["options"]}
    return [[L, by_label[lm[L]]] for L in sorted(lm)]


def main():
    ap = argparse.ArgumentParser(description="產生本機人工判讀頁面")
    ap.add_argument("--sheet",
                    default="out/review/adjudication/main/review_sheet.csv",
                    help="佇列 CSV，需有 case_id/item_id/model/condition/round/n_options 欄")
    ap.add_argument("--out",
                    default="out/review/adjudication/main/review.html")
    ap.add_argument("--responses", default="out/responses.jsonl",
                    help="回應檔；併入 gemini 回復資料後要指向合併檔")
    ap.add_argument("--storage-key", default="review_verdicts_v1",
                    help="localStorage 的鍵；不同佇列要用不同鍵，否則進度會互相覆蓋")
    ap.add_argument("--corpus", default="data/corpus.jsonl",
                    help="題庫；v3 的 115 年佇列用 data/y115/corpus.jsonl，3.8 佇列用 corpus_g38_all_years.jsonl")
    args = ap.parse_args()

    sheet_path = ROOT / args.sheet
    if not sheet_path.exists():
        sys.exit(f"找不到 {sheet_path}，請先跑 python src/4_extract.py")

    items = {i["item_id"]: i for i in
             (json.loads(l) for l in
              open(ROOT / args.corpus, encoding="utf-8") if l.strip())}
    rows = dedupe([json.loads(l) for l in
                   open(ROOT / args.responses, encoding="utf-8") if l.strip()])
    resp_of = {(r["model"], r["condition"], r["round"], r["item_id"]): r
               for r in rows}

    cases = []
    with sheet_path.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            it = items[row["item_id"]]
            key = (row["model"], row["condition"], int(row["round"]), row["item_id"])
            cases.append({
                "id": row["case_id"], "item": row["item_id"], "model": row["model"],
                # 進度以天然鍵儲存。case_id 只是排序後的流水號，佇列一重生就位移，
                # 用它當鍵會讓已判定的結果對到別的案件。
                "key": "|".join([row["item_id"], row["model"],
                                 row["condition"], str(int(row["round"]))]),
                "cond": row["condition"], "round": int(row["round"]),
                "n": int(row["n_options"]),
                "stem": it["stem"],
                # 擾動輪要按模型實際看到的順序呈現，否則判讀者會對著錯的選項判
                "opts": shown_options(it, resp_of.get(key)),
                "shuf": (resp_of.get(key) or {}).get("shuffle_seed"),
                "arm": row.get("arm") or "default",
                "resp": (resp_of.get(key) or {}).get("text") or "(找不到回應)",
                # 指紋原樣帶著，匯出時寫回去，
                # ingest 才不必推定「這份判讀是對著哪一段文字下的」
                "sha": row.get("text_sha8", ""),
            })

    html = (TEMPLATE.replace("__DATA__", json.dumps(cases, ensure_ascii=False))
                    .replace("__KEY__", args.storage_key))
    out = ROOT / args.out
    out.write_text(html, encoding="utf-8")
    print(f"已寫出 {out}   {len(cases)} 件")
    print("用瀏覽器開啟；鍵盤 A–F 判定、M 多選、N 未作答、U 讀不出來、← → 換題、Enter 跳下一個未判。")


TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>人工覆核佇列</title>
<style>
:root{--bg:#fbfaf8;--fg:#1c1b19;--mut:#6b6862;--line:#e3e0da;--card:#fff;
      --accent:#8a5a2b;--ok:#2f6b3f;--warn:#8a2b2b}
@media (prefers-color-scheme:dark){:root{--bg:#171614;--fg:#eceae6;--mut:#a09c94;
      --line:#33302b;--card:#1f1e1b;--accent:#d99a5b;--ok:#7fc48f;--warn:#e08b8b}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:16px/1.75 "Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif}
header{position:sticky;top:0;z-index:10;background:var(--bg);border-bottom:1px solid var(--line);
       padding:10px 20px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.bar{flex:1;height:6px;background:var(--line);border-radius:3px;overflow:hidden;min-width:120px}
.bar>i{display:block;height:100%;background:var(--accent);width:0}
main{max-width:920px;margin:0 auto;padding:24px 20px 130px}
.meta{color:var(--mut);font-size:13px;letter-spacing:.02em;margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
      padding:18px 20px;margin-bottom:18px}
.stem{font-weight:600;margin-bottom:12px}
.opt{display:flex;gap:10px;padding:5px 0;border-top:1px solid var(--line)}
.opt b{color:var(--accent);flex:none;width:2.2em}
.resp{white-space:pre-wrap;word-break:break-word;font-size:15px}
.keys{position:fixed;left:0;right:0;bottom:0;background:var(--card);
      border-top:1px solid var(--line);padding:10px 20px 6px;display:flex;gap:8px;
      justify-content:center;flex-wrap:wrap}
button{font:inherit;padding:7px 15px;border:1px solid var(--line);border-radius:8px;
       background:var(--bg);color:var(--fg);cursor:pointer}
button:hover{border-color:var(--accent)}
button.sel{background:var(--accent);color:var(--bg);border-color:var(--accent)}
button.sm{padding:4px 10px;font-size:13px}
input{font:inherit;padding:5px 8px;border:1px solid var(--line);border-radius:7px;
       background:var(--card);color:var(--fg)}
.note{width:100%;max-width:520px}
.done{color:var(--ok)} .todo{color:var(--warn)}
kbd{border:1px solid var(--line);border-radius:4px;padding:0 4px;font-size:12px;color:var(--mut)}
.warn{background:var(--warn);color:#fff;padding:8px 20px;font-size:14px}
.edit{color:var(--accent);font-weight:600}
</style></head><body>
<div class="warn" id="nostore" hidden>這個瀏覽器不允許本機儲存，進度不會自動保留。
請每判一段就按「匯出 CSV」，換機器時用「匯入 CSV」接續。</div>
<header>
  <strong>人工覆核</strong>
  <span id="pos" class="meta" style="margin:0"></span>
  <div class="bar"><i id="prog"></i></div>
  <span id="cnt" class="meta" style="margin:0"></span>
  <label class="meta" style="margin:0">評分者 <input id="rater" size="8" placeholder="姓名縮寫"></label>
  <label class="meta" style="margin:0">跳到 <input id="jump" size="5" placeholder="案件號"></label>
  <label class="meta" style="margin:0"><input type="checkbox" id="blind"> 隱藏模型名稱</label>
  <button class="sm" id="next">下一個未判 <kbd>Enter</kbd></button>
  <button class="sm" id="exp">匯出 CSV</button>
  <button class="sm" id="impbtn">匯入 CSV</button>
  <input type="file" id="imp" accept=".csv" hidden>
</header>
<main>
  <div class="meta" id="meta"></div>
  <div class="card"><div class="stem" id="stem"></div><div id="opts"></div></div>
  <div class="card"><div class="meta">模型回應全文</div><div class="resp" id="resp"></div></div>
</main>
<div class="keys" id="keys"></div>
<script>
const CASES = __DATA__;
const KEY = "__KEY__";
let V = {}; try { V = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { V = {}; }
let i = 0;
const $ = id => document.getElementById(id);
// 有些瀏覽器（Safari 開 file://、無痕視窗、封鎖網站資料）根本不給存。
// 靜默失敗會讓人以為進度有保留，所以開頭就實測一次並公告。
let STORE = false;
try { localStorage.setItem(KEY + "_probe", "1"); localStorage.removeItem(KEY + "_probe"); STORE = true; } catch (e) {}
if (!STORE) $("nostore").hidden = false;
try { $("rater").value = localStorage.getItem(KEY + "_rater") || ""; } catch (e) {}
$("rater").oninput = e => { try { localStorage.setItem(KEY + "_rater", e.target.value); } catch (_) {} };

function save() { try { localStorage.setItem(KEY, JSON.stringify(V)); } catch (_) {} }

function render() {
  const c = CASES[i], blind = $("blind").checked;
  $("pos").textContent = (i + 1) + " / " + CASES.length;
  // 進度一律以「目前佇列」為範圍計算，不能數 V 的鍵數：
  // V 會留有不屬於本佇列的舊紀錄（佇列重生前的案件、共用同一個 storage key
  // 的另一個佇列），數鍵數會讓匯入後的進度變成無意義的累加，甚至超過 100%。
  const done = CASES.reduce((n, c) => n + (V[c.key] && V[c.key].v ? 1 : 0), 0);
  $("cnt").innerHTML = '<span class="done">已判 ' + done + '</span> / <span class="todo">未判 '
    + (CASES.length - done) + "</span>";
  $("prog").style.width = (done / CASES.length * 100) + "%";
  $("meta").innerHTML = "";
  $("meta").append("案件 " + c.id + "　題號 " + c.item + "　條件 " + c.cond
    + "　回合 " + c.round + "　" + (blind ? "模型 ●●●●" : "模型 " + c.model)
    + "　選項數 " + c.n + "　");
  if (V[c.key] && V[c.key].v) {
    const e = document.createElement("span"); e.className = "edit";
    e.textContent = "已判定 " + V[c.key].v + "（再按一次別的鍵即可改判，不會自動跳走）";
    $("meta").append(e);
  }
  $("stem").textContent = c.stem;
  $("opts").innerHTML = c.shuf == null ? "" :
    '<div style="margin:6px 0;font-weight:600">★ 選項擾動輪 seed=' + c.shuf +
    '：以下為模型實際看到的順序</div>';
  c.opts.forEach(o => {
    const d = document.createElement("div"); d.className = "opt";
    const b = document.createElement("b"); b.textContent = "(" + o[0] + ")";
    const s = document.createElement("span"); s.textContent = o[1];
    d.appendChild(b); d.appendChild(s); $("opts").appendChild(d);
  });
  $("resp").textContent = c.resp;
  const cur = V[c.key] ? V[c.key].v : null;
  const btns = "ABCDEF".slice(0, c.n).split("").concat(["MULTI", "NONE", "UNCLEAR"]);
  $("keys").innerHTML = "";
  btns.forEach(b => {
    const el = document.createElement("button");
    el.textContent = b === "MULTI" ? "多選 M" : b === "NONE" ? "未作答 N"
      : b === "UNCLEAR" ? "讀不出 U" : b;
    if (cur === b) el.className = "sel";
    el.onclick = () => set(b);
    $("keys").appendChild(el);
  });
  const n = document.createElement("input");
  n.className = "note"; n.placeholder = "備註（選填）";
  n.value = V[c.key] ? (V[c.key].n || "") : "";
  n.oninput = e => { V[c.key] = V[c.key] || { v: "" }; V[c.key].n = e.target.value; save(); };
  $("keys").appendChild(n);
  window.scrollTo(0, 0);
}
function set(v) {
  const c = CASES[i];
  // 改判既有判定時刻意不自動前進，否則會跳離你正在檢查的那一件。
  const editing = !!(V[c.key] && V[c.key].v);
  V[c.key] = { v: v, n: (V[c.key] && V[c.key].n) || "" };
  save();
  if (!editing && i < CASES.length - 1) i++;
  render();
}
function nextTodo() {
  for (let k = 1; k <= CASES.length; k++) {
    const j = (i + k) % CASES.length;
    if (!V[CASES[j].key] || !V[CASES[j].key].v) { i = j; render(); return; }
  }
  alert("全部判完了。記得按「匯出 CSV」。");
}
document.onkeydown = e => {
  if (e.target.tagName === "INPUT") { if (e.key === "Enter") e.target.blur(); return; }
  const c = CASES[i], k = e.key.toUpperCase();
  if ("ABCDEF".slice(0, c.n).indexOf(k) >= 0) { set(k); e.preventDefault(); }
  else if (k === "M") set("MULTI");
  else if (k === "N") set("NONE");
  else if (k === "U") set("UNCLEAR");
  else if (e.key === "ArrowRight") { if (i < CASES.length - 1) { i++; render(); } }
  else if (e.key === "ArrowLeft") { if (i > 0) { i--; render(); } }
  else if (e.key === "Enter") nextTodo();
};
$("next").onclick = nextTodo;
$("blind").onchange = render;
$("exp").onclick = () => {
  const who = ($("rater").value || "rater").replace(/[^\w\-]/g, "");
  const head = ["case_id", "item_id", "model", "condition", "round", "shuffle_seed", "arm", "n_options", "verdict", "note", "text_sha8"];
  const q = s => '"' + String(s).replace(/"/g, '""') + '"';
  const lines = [head.join(",")].concat(CASES.map(c => [c.id, c.item, c.model, c.cond, c.round,
    c.shuf == null ? "" : c.shuf, c.arm || "default",
    c.n, (V[c.key] || {}).v || "", (V[c.key] || {}).n || "", c.sha || ""].map(q).join(",")));
  const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "review_sheet_" + who + ".csv";
  a.click();
};

// --- 跳到指定案件 ---
$("jump").onchange = e => {
  const want = e.target.value.trim();
  const j = CASES.findIndex(c => c.id === want || c.id === want.padStart(4, "0"));
  if (j < 0) { alert("找不到案件 " + want); return; }
  i = j; e.target.value = ""; e.target.blur(); render();
};

// --- 匯入 CSV：把匯出的檔案當成可攜的進度檔，換電腦時接續 ---
function parseCSV(text) {
  if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
  const rows = []; let row = [], cell = "", q = false;
  for (let p = 0; p < text.length; p++) {
    const ch = text[p];
    if (q) {
      if (ch === '"') { if (text[p + 1] === '"') { cell += '"'; p++; } else q = false; }
      else cell += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { row.push(cell); cell = ""; }
    else if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
    else if (ch !== "\r") cell += ch;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  return rows;
}
$("impbtn").onclick = () => $("imp").click();
$("imp").onchange = e => {
  const f = e.target.files[0];
  if (!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    const rows = parseCSV(rd.result);
    if (!rows.length) { alert("讀不到內容。"); return; }
    const head = rows[0].map(h => h.trim());
    const col = n => head.indexOf(n);
    const vi = col("verdict"), ni = col("note");
    const ii = col("item_id"), mi = col("model"), di = col("condition"), ri = col("round");
    if (vi < 0) { alert("這個 CSV 沒有 verdict 欄。"); return; }
    if (ii < 0 || mi < 0 || di < 0 || ri < 0) {
      alert("這個 CSV 缺少 item_id / model / condition / round，無法安全對應。\n"
          + "請用本頁「匯出 CSV」產生的檔案。"); return;
    }
    // 以天然鍵對應，不用 case_id：佇列重生時流水號會位移。
    const known = new Map(CASES.map(c => [c.key, c.id]));
    let add = 0, same = 0, diff = 0, unknown = 0;
    const changes = [];
    for (let r = 1; r < rows.length; r++) {
      const v = (rows[r][vi] || "").trim();
      if (!v) continue;
      const k = [rows[r][ii], rows[r][mi], rows[r][di], String(parseInt(rows[r][ri], 10))]
                  .map(x => (x || "").trim()).join("|");
      if (!known.has(k)) { unknown++; continue; }
      const cur = V[k] && V[k].v;
      if (!cur) add++;
      else if (cur === v) same++;
      else { diff++; changes.push(known.get(k) + " " + k.split("|")[0] + ": " + cur + " → " + v); }
      V[k] = { v: v, n: ni >= 0 ? (rows[r][ni] || "") : ((V[k] || {}).n || "") };
    }
    save();
    render();
    const now = CASES.reduce((n, c) => n + (V[c.key] && V[c.key].v ? 1 : 0), 0);
    alert("匯入完成。\n目前進度 " + now + " / " + CASES.length
      + "（未判 " + (CASES.length - now) + "）\n\n新增判定 " + add + " 件\n與現有相同 " + same + " 件\n"
      + "覆蓋掉不同的判定 " + diff + " 件"
      + (diff ? "：\n  " + changes.slice(0, 12).join("\n  ")
                + (changes.length > 12 ? "\n  …其餘 " + (changes.length - 12) + " 件" : "") : "")
      + (unknown ? "\n\n忽略了 " + unknown + " 筆不在本佇列的 case_id" : ""));
    e.target.value = "";
  };
  rd.readAsText(f, "utf-8");
};
render();
</script></body></html>
"""

if __name__ == "__main__":
    main()
