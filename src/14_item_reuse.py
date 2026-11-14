#!/usr/bin/env python3
"""115 年試題重用舊題文字的比對（輸出 out/analysis_ABT_v115/V0_item_reuse.csv）。

原始比對在 2026-10-31 以互動方式完成，程式當時沒有存檔；本檔於 2026-11-14 依結果重建，
輸出與原檔逐位元相同（見 PROVENANCE.md）。

規則
  正規化：NFKC、轉小寫、刪除所有非文字字元（標點、空白、底線）。
  選項：115 年每題的每個選項（正規化後 >= MIN_OPT_LEN 字）與 113／114 年全部公布試題
        的全部選項（同樣 >= MIN_OPT_LEN 字）比對；題幹與 113／114 年全部題幹比對。
  相似度：difflib.SequenceMatcher.ratio()。為了加速，只計算 real_quick_ratio() 與
        quick_ratio() 都 >= PREFILTER 的配對，其餘視為 0（所以表中 0 代表「未達預篩」，
        不是相似度剛好為 0）。
  判定：任一選項 ratio >= OPT_THR，或題幹 ratio >= STEM_THR，即 reused = 1。

欄位
  opt_ratio／opt_match   全部選項中最高的 ratio 與其所在的舊題題號（未達預篩則 0／空白）
  n_opts_reused          ratio >= OPT_THR 的選項數
  stem_ratio／stem_match 題幹最高的 ratio 與其舊題題號
  reused                 1＝判定為重用

注意：只抓文字重複，抓不到改寫後的概念重複（例如 115-076 與 114-045 情境相近但未達門檻）。
MIN_OPT_LEN 設 12–20 之間任一值，輸出都相同；本檔取 15。

用法：python src/14_item_reuse.py [--check]
  --check  只比對、不覆寫：與現有 V0_item_reuse.csv 逐位元比較。
"""
import argparse
import csv
import io
import json
import re
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD = [ROOT / "data/items_113.jsonl", ROOT / "data/items_114.jsonl"]  # 113／114 年全部公布試題
NEW = ROOT / "data/y115/corpus.jsonl"                                  # 115 年納入分析的 99 題
OUT = ROOT / "out/analysis_ABT_v115/V0_item_reuse.csv"

PREFILTER = 0.8
OPT_THR = 0.8
STEM_THR = 0.9
MIN_OPT_LEN = 15


def norm(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").lower())


def load(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def best_match(text, pool):
    """回傳 (最高 ratio, 舊題題號)；只計算通過預篩的配對。"""
    best = (0, "")
    for item_id, other in pool:
        m = SequenceMatcher(None, text, other)
        if m.real_quick_ratio() >= PREFILTER and m.quick_ratio() >= PREFILTER:
            best = max(best, (m.ratio(), item_id))
    return best


def fmt(x):
    return 0 if x == 0 else round(x, 3)


def build():
    old = [it for p in OLD for it in load(p)]
    opt_pool = [(it["item_id"], norm(o["text"])) for it in old for o in it["options"]]
    opt_pool = [x for x in opt_pool if len(x[1]) >= MIN_OPT_LEN]
    stem_pool = [(it["item_id"], norm(it["stem"])) for it in old]

    rows = []
    for it in load(NEW):
        best_opt, n_reused = (0, ""), 0
        for o in it["options"]:
            t = norm(o["text"])
            if len(t) < MIN_OPT_LEN:
                continue
            b = best_match(t, opt_pool)
            if b[0] >= OPT_THR:
                n_reused += 1
            best_opt = max(best_opt, b)
        best_stem = best_match(norm(it["stem"]), stem_pool)
        reused = int(best_opt[0] >= OPT_THR or best_stem[0] >= STEM_THR)
        rows.append([it["item_id"], fmt(best_opt[0]), best_opt[1], n_reused,
                     fmt(best_stem[0]), best_stem[1], reused])

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")  # 與原檔相同（csv 模組預設）
    w.writerow(["item_id", "opt_ratio", "opt_match", "n_opts_reused",
                "stem_ratio", "stem_match", "reused"])
    w.writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8"), rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    data, rows = build()
    n = sum(r[-1] for r in rows)
    print(f"{len(rows)} 題，判定重用 {n} 題：" + "、".join(r[0] for r in rows if r[-1]))
    if args.check:
        same = OUT.exists() and OUT.read_bytes() == data
        print("與現有檔案逐位元相同" if same else "與現有檔案不同")
        sys.exit(0 if same else 1)
    OUT.write_bytes(data)
    print(f"寫出 {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
