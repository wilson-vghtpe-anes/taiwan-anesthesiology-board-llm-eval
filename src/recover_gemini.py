#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""recover_gemini.py — 回復 2026-09-03 判定為錯配的 Google 批次資料。

背景
----
`out/archive/responses_gemini_MISALIGNED_20260903.jsonl` 當初是以「送出順序」
對應回應而產生，Google 的 inlined_responses 不保證依序回傳，故全部作廢。
本腳本證明該錯配不是隨機打散，而是**整批固定的環狀旋轉**，因此可完全回復。

證據（三條互相獨立）
--------------------
1. prompt token 指紋（本腳本執行時重算，是判定依據）
   同一 (條件, 題號) 的 user+system prompt 完全相同，token 數固定；
   三個 gemini 模型共用 tokenizer（576/576 格完全相同，0 例外）。
   以此比對：B/C 批次在偏移 80 時 5760/5760 = 100.00% 相符，
   偏移 0 僅 0.6–0.9%。條件 A 批次在偏移 0 時 2821/2821 = 100.00%。
   此訊號與回應文字無關，不可能由內容比對的偏誤產生。
2. 回應內容 ↔ 題幹/選項的 tf-idf 比對
   以 96 列為窗逐窗求最佳偏移，60/60 窗一致指向 80。
   殘差（pro 4.8%、flash-lite 8.6%、3.7-flash 19.9%）與比對器本身
   在「已知正確」資料上的誤差率一致，故殘差全部是比對器雜訊。
3. 回應宣告格式（條件 B 為中文「答案：」、C 為英文「Answer:」）
   旋轉邊界處整齊位移 80 列，三個模型皆然、無一例外。
   此訊號既不用內容也不用 token 數。

因此每一列的正確 (條件, 回合, 題號) 是由送出檔決定性地推得，
不是逐列猜測；比對只用於「找出並驗證那一個整數」。

用法
----
    python src/recover_gemini.py            # 產生 out/responses_gemini_recovered.jsonl
    python src/recover_gemini.py --check    # 只驗證不寫檔

本腳本不修改 out/responses.jsonl。合併與去重是另一個決定。
"""
import argparse
import collections
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "out/archive/responses_gemini_MISALIGNED_20260903.jsonl"
OUT = ROOT / "out/responses_gemini_recovered.jsonl"

# 回應自身的欄位（保留），其餘 metadata 一律改由送出檔重新指派
RESPONSE_FIELDS = ("text", "has_thinking_block", "stop_reason", "response_id",
                   "model_returned", "usage", "ok", "error", "latency_s",
                   "utc", "fetched_utc", "batch_id", "via")


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def token_reference():
    """(條件, 題號) -> prompt token 數，取自 out/responses.jsonl 中已知正確的列。"""
    ref = collections.defaultdict(collections.Counter)
    for r in load_jsonl(ROOT / "out/responses.jsonl"):
        if r.get("family") != "google" or not r.get("ok"):
            continue
        u = (r.get("usage") or {}).get("input")
        if u:
            ref[(r["condition"], r["item_id"])][u] += 1
    ambiguous = [k for k, c in ref.items() if len(c) > 1]
    if ambiguous:
        sys.exit(f"token 參考表有 {len(ambiguous)} 格不唯一，無法作為指紋，中止。")
    return {k: c.most_common(1)[0][0] for k, c in ref.items()}


def solve_offset(rows, sent, ref):
    """以 token 指紋窮舉環狀偏移。要求最佳解 100%、次佳 < 5%，否則中止。"""
    n = len(sent)
    score = collections.Counter()
    usable = 0
    for k, a in enumerate(rows):
        u = (a.get("usage") or {}).get("input")
        if not u:
            continue
        usable += 1
        for d in range(n):
            s = sent[(k + d) % n]
            if ref.get((s["condition"], s["item_id"])) == u:
                score[d] += 1
    if not usable:
        sys.exit("無任何可用的 token 指紋，中止。")
    top = score.most_common(2)
    best_d, best_h = top[0]
    runner = top[1][1] / usable if len(top) > 1 else 0.0
    if best_h != usable or runner >= 0.05:
        sys.exit(f"偏移無法唯一判定（最佳 d={best_d} {best_h}/{usable}，"
                 f"次佳 {runner:.1%}），中止，不得回復。")
    return best_d, usable


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只驗證不寫檔")
    args = ap.parse_args()

    ref = token_reference()
    taskfiles = {Path(p).stem.replace("batches_", ""): p
                 for p in glob.glob(str(ROOT / "out/batch_tasks/batches_*.jsonl"))}

    by_batch = collections.defaultdict(list)   # 保持檔案列序
    realtime = []
    for r in load_jsonl(ARCHIVE):
        bid = (r.get("batch_id") or "").rsplit("/", 1)[-1]
        (by_batch[bid] if bid else realtime).append(r)

    out_rows, report = [], []
    for bid, rows in by_batch.items():
        if bid not in taskfiles:
            sys.exit(f"找不到批次 {bid} 的送出檔，中止。")
        sent = load_jsonl(taskfiles[bid])
        # 列序假設：archive 第 k 列 = 送出檔第 k 筆的 metadata + 回傳第 k 筆的回應
        head = sent[:len(rows)]
        if any((a["item_id"], a["condition"], a["round"]) !=
               (s["item_id"], s["condition"], s["round"]) for a, s in zip(rows, head)):
            sys.exit(f"[{bid}] archive 列序與送出檔不符，前提不成立，中止。")

        d, usable = solve_offset(rows, sent, ref)
        for k, a in enumerate(rows):
            s = sent[(k + d) % len(sent)]
            rec = {kk: vv for kk, vv in s.items() if kk != "custom_id"}
            for f in RESPONSE_FIELDS:
                if f in a:
                    rec[f] = a[f]
            rec["realigned"] = {"method": "cyclic_rotation", "offset": d,
                                "source": ARCHIVE.name, "row_index": k,
                                "verified_by": "prompt_token_fingerprint_100pct"}
            out_rows.append(rec)
        report.append((rows[0]["model"], bid[-12:], len(rows), d, usable))

    for r in realtime:          # 即時 API 補跑的列，本來就對齊，原樣保留
        rec = dict(r)
        rec["realigned"] = {"method": "none_realtime_api"}
        out_rows.append(rec)

    print(f"{'模型':24s} {'批次':>14s} {'列數':>6s} {'偏移':>5s} {'指紋驗證':>12s}")
    for m, b, n, d, u in sorted(report):
        print(f"{m:24s} …{b:>13s} {n:6d} {d:5d} {u:6d}/{u} 100.00%")
    cells = collections.Counter((r["model"], r["condition"]) for r in out_rows)
    good = collections.Counter((r["model"], r["condition"]) for r in out_rows
                               if r.get("ok") and (r.get("text") or ""))
    print("\n回復後每格（模型 × 條件，應為 960）：")
    for k in sorted(cells):
        print(f"  {k[0]:24s} {k[1]}  {cells[k]:4d}  其中有內容 {good[k]}")
    keys = {(r["model"], r["condition"], r["round"], r["item_id"]) for r in out_rows}
    print(f"\n唯一鍵 {len(keys)}（設計上應為 8640）  總列數 {len(out_rows)}")

    if args.check:
        print("\n--check：未寫檔。")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n已寫出 {OUT}（未變動 out/responses.jsonl）")


if __name__ == "__main__":
    main()
