#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge_gemini.py — 把回復後的 Google 批次資料併入 responses.jsonl（決策 a）

背景見 HANDOFF 第 10 節。三個 gemini 模型在 2026-09-03 發現批次回應與題目
錯配，同日以 prompt token 指紋回復完成（`out/responses_gemini_recovered.jsonl`，
8,640 筆全有內容）。在回復完成之前，另外重跑了一份，那份就是目前
`responses.jsonl` 裡的 gemini 資料（7,331 筆成功，`gemini-3.1-pro-preview`
只有 1,571/2,880）。

決策 a：**以回復資料為準**。
  * 每個 cell 只有一個來源、一個時點，pro 立刻補滿 2,880/2,880；
  * 重跑那份不是丟掉，而是移到 archive 並**當成獨立的重測資料**——
    兩次獨立施測在 7,331 個相同鍵上的一致率，就是一個重測信度數據，
    寫進論文（`out/gemini_retest.csv`）。

用法:
    python src/merge_gemini.py --check     # 只報告，不動任何檔案
    python src/merge_gemini.py             # 實際併檔（會先備份）

安全措施：併檔前先把整份 responses.jsonl 原樣複製到 archive；
回復檔的完整性（8,640 唯一鍵、全部 ok、全部有文字）不符即中止。
"""
import argparse
import collections
import csv
import importlib.util
import json
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEM = {"gemini-3.1-pro-preview", "gemini-3.7-flash", "gemini-3.1-flash-lite"}

_spec = importlib.util.spec_from_file_location("ex", ROOT / "src/4_extract.py")
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)


def key(r):
    return (r["model"], r["condition"], r["round"], r["item_id"],
            r.get("shuffle_seed"), r.get("arm", "default"))


def read(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def main():
    ap = argparse.ArgumentParser(description="併入回復後的 gemini 資料")
    ap.add_argument("--check", action="store_true", help="只報告，不寫任何檔案")
    ap.add_argument("--responses", default="out/responses.jsonl")
    ap.add_argument("--recovered", default="out/responses_gemini_recovered.jsonl")
    args = ap.parse_args()

    resp_path = ROOT / args.responses
    rec_rows = read(ROOT / args.recovered)

    # --- 回復檔的完整性 ---
    # 回復檔有 59 個鍵各含一列失敗與一列成功（回復時把失敗紀錄也一併寫出了），
    # 取成功且有內容的那一列。
    rec = {}
    for r in rec_rows:
        if r["model"] not in GEM:
            raise SystemExit("回復檔含非 gemini 模型：%s" % r["model"])
        k = key(r)
        usable = r.get("ok") and (r.get("text") or "").strip()
        cur = rec.get(k)
        if cur is None or (usable and not (cur.get("ok")
                                           and (cur.get("text") or "").strip())):
            rec[k] = r
    bad = [k for k, r in rec.items()
           if not r.get("ok") or not (r.get("text") or "").strip()]
    print("回復檔：%d 列、%d 個唯一鍵，缺內容 %d" % (len(rec_rows), len(rec), len(bad)))
    if len(rec) != 8640 or bad:
        raise SystemExit("回復檔不完整，中止。預期 8,640 個唯一鍵且全部有內容。")

    # --- 主檔 ---
    raw = read(resp_path)
    keep = [r for r in raw if r["model"] not in GEM]
    old_gem = [r for r in raw if r["model"] in GEM]
    old_ok, _ = ex.dedupe([r for r in old_gem if r.get("ok")])
    old_ok = {key(r): r for r in old_ok}
    print("主檔：%d 列，非 gemini %d 列，gemini %d 列（成功且去重後 %d 個鍵）"
          % (len(raw), len(keep), len(old_gem), len(old_ok)))

    # --- 重測一致率：兩次獨立施測，同一個鍵 ---
    rows, agree = [], collections.Counter()
    for k, o in sorted(old_ok.items()):
        n = o.get("n_options") or rec[k].get("n_options")
        a, ma = ex.extract(o.get("text"), n)
        b, mb = ex.extract(rec[k].get("text"), n)
        sa, sb = "".join(a), "".join(b)
        both = bool(a) and bool(b) and len(a) == 1 and len(b) == 1
        if both:
            agree[(k[0], k[1], sa == sb)] += 1
        rows.append({"model": k[0], "condition": k[1], "round": k[2],
                     "item_id": k[3], "rerun": sa or "-", "recovered": sb or "-",
                     "rerun_method": ma, "recovered_method": mb,
                     "comparable": int(both), "same": int(sa == sb)})

    print("\n重測一致率（兩次獨立施測，僅計兩邊都自動判出單一選項者）")
    print("  %-26s %-3s %7s %7s %8s" % ("模型", "條件", "可比", "一致", "一致率"))
    tot_n = tot_y = 0
    for m in sorted(GEM):
        for c in ("A", "B", "C"):
            y, n = agree[(m, c, True)], agree[(m, c, False)]
            if y + n == 0:
                continue
            tot_n += y + n
            tot_y += y
            print("  %-26s %-3s %7d %7d %7.1f%%" % (m, c, y + n, y, y / (y + n) * 100))
    if tot_n:
        print("  %-26s %-3s %7d %7d %7.1f%%" % ("合計", "", tot_n, tot_y,
                                                tot_y / tot_n * 100))

    if args.check:
        print("\n--check：未寫入任何檔案。")
        return

    stamp = datetime.now().strftime("%Y%m%d")
    arch = ROOT / "out/archive"
    arch.mkdir(parents=True, exist_ok=True)

    # 1. 整份主檔原樣備份（可完整還原）
    backup = arch / ("responses_premerge_%s.jsonl" % stamp)
    shutil.copy2(resp_path, backup)
    # 2. 被換掉的重跑資料另存，論文的重測分析用它
    rerun_path = arch / ("responses_gemini_rerun_%s.jsonl" % stamp)
    with rerun_path.open("w", encoding="utf-8") as f:
        for r in old_gem:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # 3. 重測比對表
    retest = ROOT / "out/gemini_retest.csv"
    with retest.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    # 4. 新主檔
    with resp_path.open("w", encoding="utf-8") as f:
        for r in keep:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        for k in sorted(rec):
            f.write(json.dumps(rec[k], ensure_ascii=False) + "\n")

    print("\n已寫出：")
    print("  %s   （併檔前的完整備份）" % backup)
    print("  %s   （被換下的重跑資料）" % rerun_path)
    print("  %s   （重測逐筆比對）" % retest)
    print("  %s   （新主檔：非 gemini %d 列 ＋ 回復 %d 列）"
          % (resp_path, len(keep), len(rec)))
    print("\n接著跑：python src/4_extract.py"
          "（gemini 的舊人工判定會因文字指紋不符自動退回待判）")


if __name__ == "__main__":
    main()
