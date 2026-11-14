#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
5_audit.py — 施測完整性稽核：每一筆請求發生什麼事？

用法:
    python src/5_audit.py

輸出:
    終端機   兩張總表（請求層級、萃取層級）
    out/audit/summary.txt            同上，存檔
    out/audit/no_answer.csv          所有「未取得答案」的請求，含原因
    out/audit/no_answer_cases/       有回應但萃取失敗者的完整內容（逐案一檔）
    out/audit/report.html            可讀的單頁報告

分類定義（互斥且窮盡）:
  請求層級
    api_error     請求本身失敗，供應商未回傳結果
    refusal       模型拒答，stop_reason=refusal，內容為空
    truncated     stop_reason 為 max_tokens，內容被截斷
    ok            正常回傳
  萃取層級（僅對有內容者）
    auto            萃取出唯一選項
    multi           模型明確給出多個選項 —— 研究結果，非技術失敗
    invalid_option  模型宣告了該題不存在的選項（幻覺）
    empty           有回應紀錄但內容為空
    manual          萃取器無法判定，需人工覆核

刻意不讀取標準答案；本報告只描述模型行為。
"""

import csv
import json
import re
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

import importlib.util

ROOT = Path(__file__).resolve().parent.parent
_s = importlib.util.spec_from_file_location("E", Path(__file__).with_name("4_extract.py"))
E = importlib.util.module_from_spec(_s)
_s.loader.exec_module(E)

def dedupe(rows):
    """依任務鍵去重。原始紀錄檔為 append-only，可能因重複取回而含重複行；
    分析前必須去重，否則該格會被加倍計權。保留最早的成功紀錄。"""
    best, dropped = {}, 0
    for r in rows:
        k = (r["model"], r["condition"], r["round"], r["item_id"],
             r.get("shuffle_seed"), r.get("arm", "default"))
        cur = best.get(k)
        if cur is None:
            best[k] = r
        elif not cur.get("ok") and r.get("ok"):
            best[k] = r           # 失敗被後來的成功取代
            dropped += 1
        else:
            dropped += 1
    return list(best.values()), dropped


CONDS = ["A", "B", "C"]
EXPECT = 960          # 每個 模型×條件 應有 192 題 × 5 回合


def classify(r, n_opt):
    """回傳 (request_status, extract_status, method, letters)。"""
    if not r.get("ok"):
        return "api_error", "-", (r.get("error") or "")[:200], []
    text = r.get("text") or ""
    sr = str(r.get("stop_reason") or "")
    letters, method = E.extract(text, n_opt)
    if not text.strip():
        req = "refusal" if "refusal" in sr.lower() else (
              "truncated" if "max_tokens" in sr.lower() else "empty")
        return req, "empty", method, []
    req = "truncated" if "max_tokens" in sr.lower() else "ok"
    if len(letters) == 1:
        ext = "auto"
    elif len(letters) > 1:
        ext = "multi"
    elif method.startswith("invalid_option"):
        ext = "invalid_option"
    else:
        ext = "manual"
    return req, ext, method, letters


def main():
    items = {i["item_id"]: i for i in
             (json.loads(l) for l in open(ROOT / "data/corpus.jsonl", encoding="utf-8") if l.strip())}
    rows, broken = [], 0
    with open(ROOT / "out/responses.jsonl", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                broken += 1

    rows, dropped = dedupe(rows)
    models = sorted({r["model"] for r in rows})
    req = defaultdict(Counter)          # (model, cond) -> request_status
    ext = defaultdict(Counter)          # (model, cond) -> extract_status
    seen = defaultdict(set)
    problems = []

    for r in rows:
        n_opt = r.get("n_options") or items[r["item_id"]]["n_options"]
        rq, ex, method, letters = classify(r, n_opt)
        k = (r["model"], r["condition"])
        seen[k].add((r["round"], r["item_id"]))
        req[k][rq] += 1
        ext[k][ex] += 1
        if ex in ("multi", "invalid_option", "manual", "empty") or rq == "api_error":
            problems.append((r, rq, ex, method, letters, n_opt))

    L = []
    def out(s=""):
        L.append(s)
        print(s)

    out(f"去重後 {len(rows):,} 筆   重複行已移除 {dropped:,}   無法解析的行 {broken}")
    out(f"預期 {len(models)} 模型 × 3 條件 × 960 = {len(models)*3*EXPECT:,}")
    out()
    out("=" * 86)
    out("表一：請求層級 —— 每個 模型×條件 有多少筆沒有正常回傳")
    out("=" * 86)
    out(f"{'模型':<27}{'條件':<5}{'應有':>6}{'實得':>6}{'缺漏':>6}"
        f"{'api_error':>10}{'refusal':>9}{'truncated':>10}")
    out("-" * 86)
    tot = Counter()
    for m in models:
        for c in CONDS:
            k = (m, c)
            got = len(seen[k])
            d = req[k]
            miss = EXPECT - got
            tot["got"] += got; tot["miss"] += max(miss, 0)
            for x in ("api_error", "refusal", "truncated"):
                tot[x] += d[x]
            flag = "" if (miss == 0 and not d["api_error"] and not d["refusal"]) else "  ←"
            out(f"  {m:<27}{c:<5}{EXPECT:>6}{got:>6}{miss:>6}"
                f"{d['api_error']:>10}{d['refusal']:>9}{d['truncated']:>10}{flag}")
    out("-" * 86)
    out(f"  {'合計':<27}{'':<5}{len(models)*3*EXPECT:>6}{tot['got']:>6}{tot['miss']:>6}"
        f"{tot['api_error']:>10}{tot['refusal']:>9}{tot['truncated']:>10}")

    out()
    out("=" * 86)
    out("表二：萃取層級 —— 每個 模型×條件 有多少筆沒有取得單一答案")
    out("=" * 86)
    out(f"{'模型':<27}{'條件':<5}{'auto':>8}{'multi':>7}{'invalid':>9}"
        f"{'empty':>7}{'manual':>8}{'未取得%':>9}")
    out("-" * 86)
    t2 = Counter()
    for m in models:
        for c in CONDS:
            d = ext[(m, c)]
            n = sum(d.values()) or 1
            no = d["multi"] + d["invalid_option"] + d["empty"] + d["manual"]
            for x in ("auto", "multi", "invalid_option", "empty", "manual"):
                t2[x] += d[x]
            out(f"  {m:<27}{c:<5}{d['auto']:>8,}{d['multi']:>7}{d['invalid_option']:>9}"
                f"{d['empty']:>7}{d['manual']:>8}{no/n*100:>8.1f}%")
    out("-" * 86)
    N = sum(t2.values()) or 1
    noall = t2['multi'] + t2['invalid_option'] + t2['empty'] + t2['manual']
    out(f"  {'合計':<27}{'':<5}{t2['auto']:>8,}{t2['multi']:>7}{t2['invalid_option']:>9}"
        f"{t2['empty']:>7}{t2['manual']:>8}{noall/N*100:>8.1f}%")

    out()
    out("=" * 86)
    out("表三：未取得答案的原因")
    out("=" * 86)
    reasons = Counter()
    for r, rq, ex, method, letters, n_opt in problems:
        if rq == "api_error":
            reasons[("請求失敗", re.sub(r"\d+", "N", method)[:56])] += 1
        elif ex == "empty":
            reasons[("有紀錄但內容為空", f"stop_reason={r.get('stop_reason')}")] += 1
        elif ex == "multi":
            reasons[("模型給出多個選項", f"{len(letters)} 個：{''.join(letters)}")] += 1
        elif ex == "invalid_option":
            reasons[("模型宣告不存在的選項", f"答「{method.split(':')[1]}」但只有 {n_opt} 個選項")] += 1
        else:
            reasons[("萃取器無法判定", "見 no_answer_cases/")] += 1
    out(f"{'類別':<24}{'細節':<46}{'筆數':>7}")
    out("-" * 86)
    for (cat, det), n in sorted(reasons.items(), key=lambda x: -x[1]):
        out(f"  {cat:<24}{det:<46}{n:>7,}")
    out("-" * 86)
    out(f"  {'合計':<24}{'':<46}{sum(reasons.values()):>7,}")

    # ---------- 寫檔 ----------
    ad = ROOT / "out/audit"
    (ad / "no_answer_cases").mkdir(parents=True, exist_ok=True)
    for old in (ad / "no_answer_cases").glob("*.txt"):
        old.unlink()
    (ad / "summary.txt").write_text("\n".join(L), encoding="utf-8")

    with (ad / "no_answer.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "condition", "round", "item_id", "n_options",
                    "request_status", "extract_status", "method", "letters",
                    "stop_reason", "text_len", "case_file"])
        cases = []
        for i, (r, rq, ex, method, letters, n_opt) in enumerate(
                sorted(problems, key=lambda x: (x[2], x[0]["model"],
                                                x[0]["condition"], x[0]["item_id"])), 1):
            fn = ""
            if ex in ("multi", "invalid_option", "manual") and (r.get("text") or "").strip():
                fn = f"{i:04d}_{ex}_{r['item_id']}_{r['model']}_{r['condition']}_r{r['round']}.txt"
                it = items[r["item_id"]]
                body = ["=" * 74,
                        f"{fn}", f"分類 {ex}   萃取方法 {method}",
                        f"模型 {r['model']}   條件 {r['condition']}   回合 {r['round']}"
                        f"   題號 {r['item_id']}   選項數 {n_opt}",
                        "-" * 74, "【題目】", it["stem"]]
                body += [f"({o['label']}) {o['text']}" for o in it["options"]]
                body += ["-" * 74, "【模型回應全文】", (r.get("text") or "").strip(), "=" * 74]
                (ad / "no_answer_cases" / fn).write_text("\n".join(body), encoding="utf-8")
                cases.append((r, ex, method, fn, it, n_opt))
            w.writerow([r["model"], r["condition"], r["round"], r["item_id"], n_opt,
                        rq, ex, method, "".join(letters), r.get("stop_reason"),
                        len(r.get("text") or ""), fn])

    # ---------- HTML ----------
    h = ["<title>施測稽核報告</title>",
         "<style>body{font-family:system-ui,'Microsoft JhengHei',sans-serif;max-width:1100px;"
         "margin:2rem auto;padding:0 1rem;line-height:1.7;color:#16232b;background:#fff}"
         "pre{background:#f3f6f5;padding:1rem;overflow-x:auto;font-size:12px;border-radius:4px}"
         ".case{border:1px solid #ccd7d4;border-left:3px solid #0d6357;padding:.8rem 1rem;"
         "margin:1rem 0;border-radius:0 4px 4px 0}"
         ".case.multi{border-left-color:#8f4a1e}.case.invalid_option{border-left-color:#a33}"
         ".tag{font:600 11px/1 ui-monospace,monospace;background:#e0eeea;color:#0a4a41;"
         "padding:.2rem .5rem;border-radius:3px}"
         ".q{background:#f7faf9;padding:.6rem .8rem;font-size:14px;margin:.5rem 0}"
         ".r{white-space:pre-wrap;font-size:14px}"
         "table.legend{border-collapse:collapse;width:100%;font-size:14px;margin:1rem 0}"
         "table.legend th,table.legend td{border:1px solid #ccd7d4;padding:.5rem .7rem;text-align:left;vertical-align:top}"
         "table.legend th{background:#eaf0ee;font-size:12px;letter-spacing:.05em}</style>",
         "<h1>施測稽核報告</h1>", "<pre>" + escape("\n".join(L)) + "</pre>",
         "<h2>分類定義</h2><table class='legend'>"
         "<tr><th>標籤</th><th>意思</th><th>是技術問題嗎</th></tr>"
         "<tr><td><span class='tag'>auto</span></td><td>萃取器判定出唯一選項，可直接計分</td><td>—</td></tr>"
         "<tr><td><span class='tag'>multi</span></td><td>模型明確給出<b>多個</b>選項，沒有二選一"
         "（例：「答案：(B)、(C)、(D)」）</td><td><b>否</b>，是模型行為，計分視為未作答但須另行報告</td></tr>"
         "<tr><td><span class='tag'>invalid_option</span></td><td>模型宣告了該題<b>不存在</b>的選項"
         "（例：四選一題目卻答 E，並自行編造 E 的內容）</td><td><b>否</b>，是模型幻覺</td></tr>"
         "<tr><td><span class='tag'>empty</span></td><td>有回應紀錄但內容為空"
         "（本研究全部是輸出撞到 max_tokens 上限）</td><td>是，屬施測層面</td></tr>"
         "<tr><td><span class='tag'>manual</span></td><td>萃取器讀不出唯一選項，須人工判讀。"
         "最常見的型態是模型逐選項寫「正確／錯誤」但<b>不下結論</b></td>"
         "<td>兩者皆有，須逐案判斷</td></tr></table>"
         "<p style='color:#5b6c70;font-size:14px'>請求層級另有 <b>api_error</b>（請求本身失敗）、"
         "<b>refusal</b>（模型拒答，內容為空）、<b>truncated</b>（stop_reason 為 max_tokens）。</p>",
         f"<h2>有回應但未取得單一答案的個案（{len(cases)} 件）</h2>"]
    for r, ex, method, fn, it, n_opt in cases:
        h.append(f"<div class='case {ex}'><span class='tag'>{ex}</span> "
                 f"<b>{escape(r['model'])}</b> 條件 {r['condition']} 回合 {r['round']} "
                 f"題號 {r['item_id']}（{n_opt} 選項）<br>"
                 f"<div class='q'>{escape(it['stem'])}<br>"
                 + "<br>".join(f"({escape(o['label'])}) {escape(o['text'])}" for o in it["options"])
                 + "</div>"
                 f"<div class='r'>{escape((r.get('text') or '').strip())}</div></div>")
    (ad / "report.html").write_text("\n".join(h), encoding="utf-8")

    print()
    print(f"已寫出:")
    print(f"  {ad / 'summary.txt'}")
    print(f"  {ad / 'no_answer.csv'}          {sum(reasons.values()):,} 筆")
    print(f"  {ad / 'no_answer_cases'}   {len(cases)} 個逐案全文檔")
    print(f"  {ad / 'report.html'}")


if __name__ == "__main__":
    main()
