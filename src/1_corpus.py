#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
1_corpus.py — 合併各年度題庫、套用納入排除條件，產出本研究的分析題庫

管線順序:
    0_extract.py / 0_extract_pdf.py  →  1_corpus.py  →  2_prompt.py  →  3_run.py …

用法:
    python src/1_corpus.py \
        --items data/items_113.jsonl data/items_114.jsonl \
        --answers data/answers_113.csv data/answers_114.csv \
        --out data

輸出:
    data/corpus.jsonl        納入分析的題目（不含 gold，維持題目與答案分離）
    data/answers.csv         合併後的標準答案（涵蓋全部題目，含被排除者）
    data/excluded.csv        被排除的題目與排除理由
    data/corpus_report.txt   納入排除流程與題庫特徵

納入排除條件（本研究）:
    排除任何「題幹含圖」或「選項為圖片」的題目。
    理由：本研究比較的模型不全具備視覺能力，且含圖題數過少
    （兩年合計 8 題）不足以支撐推論；納入反而會讓純文字模型
    在這些題目上被系統性低估，混淆模型間的比較。

    此為預先設定的排除條件，於任何模型作答產生之前決定。

刻意不輸出任何一題的答案內容，只輸出聚合統計，
以保留協作 AI 在爭議題判定與錯誤分析中的中立性（研究協定 §4、§9）。
"""

import argparse
import csv
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path


def load_items(paths):
    items = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    items.append(json.loads(line))
    return items


def load_answers(paths):
    rows = []
    for p in paths:
        with open(p, encoding="utf-8-sig", newline="") as f:
            rows.extend(list(csv.DictReader(f)))
    return rows


def parse_gold(raw):
    return set(re.sub(r"[\s|,/+]", "", (raw or "").strip().upper()))


def exclusion_reason(item):
    """回傳排除理由；None 表示納入。"""
    if item.get("option_images"):
        return "選項為圖片"
    if item.get("has_image") or item.get("image_paths"):
        return "題幹含圖"
    return None


def main():
    ap = argparse.ArgumentParser(description="合併年度題庫並套用納入排除條件")
    ap.add_argument("--items", nargs="+", required=True)
    ap.add_argument("--answers", nargs="*", default=[],
                    help="可省略：省略時只產出題庫，不寫 answers.csv（v3 先建 115 年題庫供施測）")
    ap.add_argument("--out", default="data")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    items = load_items(args.items)
    ans_rows = load_answers(args.answers)

    # --- 正規化欄位：兩個擷取器產出的欄位需一致 ---
    for it in items:
        it.setdefault("option_images", False)
        it.setdefault("image_paths", [])
        for o in it["options"]:
            o.setdefault("image_path", None)

    ids = [it["item_id"] for it in items]
    dup = [i for i, c in Counter(ids).items() if c > 1]
    if dup:
        raise SystemExit(f"item_id 重複: {dup}")

    gold_by_id = {r["item_id"].strip(): parse_gold(r.get("gold"))
                  for r in ans_rows if r.get("item_id")}
    no_answer = [i for i in ids if i not in gold_by_id or not gold_by_id[i]]

    included, excluded = [], []
    for it in items:
        reason = exclusion_reason(it)
        if reason:
            excluded.append((it, reason))
        else:
            included.append(it)

    # --- 寫出 ---
    corpus_path = out_dir / "corpus.jsonl"
    with corpus_path.open("w", encoding="utf-8") as f:
        for it in included:
            it.pop("gold", None)          # 題目與答案分離
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    answers_path = out_dir / "answers.csv"
    with (answers_path.open("w", encoding="utf-8", newline="") if args.answers
          else open(os.devnull, "w", encoding="utf-8", newline="")) as f:
        w = csv.writer(f)
        w.writerow(["item_id", "gold", "scoring", "note", "in_corpus"])
        inc_ids = {it["item_id"] for it in included}
        for r in sorted(ans_rows, key=lambda r: r.get("item_id", "")):
            iid = r["item_id"].strip()
            g = parse_gold(r.get("gold"))
            n_opt = next((it["n_options"] for it in items
                          if it["item_id"] == iid), None)
            scoring = (r.get("scoring") or "").strip().lower()
            if not scoring:
                scoring = ("void" if not g else
                           "bonus" if n_opt and len(g) == n_opt else
                           "single" if len(g) == 1 else "multi")
            w.writerow([iid, "".join(sorted(g)), scoring,
                        r.get("note", ""), int(iid in inc_ids)])

    excluded_path = out_dir / "excluded.csv"
    with excluded_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "exam_year", "reason", "n_images"])
        for it, reason in excluded:
            n_img = len(it["image_paths"]) or sum(
                1 for o in it["options"] if o.get("image_path"))
            w.writerow([it["item_id"], it["exam_year"], reason, n_img])

    # --- 報告（僅聚合統計，不含任何答案內容）---
    by_year = defaultdict(list)
    for it in items:
        by_year[it["exam_year"]].append(it)
    inc_by_year = defaultdict(list)
    for it in included:
        inc_by_year[it["exam_year"]].append(it)

    L = []
    L.append("=== 納入排除流程 ===")
    for y in sorted(by_year):
        exc = [e for e in excluded if e[0]["exam_year"] == y]
        L.append(f"{y} 年: 擷取 {len(by_year[y])} 題 "
                 f"- 排除 {len(exc)} 題 = 納入 {len(inc_by_year[y])} 題")
    L.append(f"合計  : 擷取 {len(items)} 題 - 排除 {len(excluded)} 題 "
             f"= 納入 {len(included)} 題")
    L.append("")
    L.append("排除明細:")
    for it, reason in excluded:
        L.append(f"    {it['item_id']}  {reason}")
    L.append("")
    L.append(f"納入題目缺標準答案 : {[i for i in no_answer if i in inc_ids] or '無'}")
    L.append("")
    L.append("=== 納入題庫特徵 ===")
    for y in sorted(inc_by_year):
        g = inc_by_year[y]
        sizes = Counter(it["n_options"] for it in g)
        L.append(f"{y} 年 (n={len(g)})")
        L.append(f"    選項數分布      : {dict(sorted(sizes.items()))}")
        L.append(f"    否定式題幹      : {sum(it['auto_negative'] for it in g)}")
        L.append(f"    情境題          : {sum(it['auto_vignette'] for it in g)}")
        L.append(f"    含數值單位      : {sum(it['auto_numeric'] for it in g)}")
        L.append(f"    題幹 >= 80 字   : {sum(it['auto_stem_len'] >= 80 for it in g)}")
    sizes_all = Counter(it["n_options"] for it in included)
    L.append(f"全題庫選項數分布    : {dict(sorted(sizes_all.items()))}")

    # 隨機猜對率：四選一 25%、五選一 20%
    chance = sum(1.0 / it["n_options"] for it in included) / len(included)
    L.append(f"平均隨機猜對率      : {chance:.4f}")

    scoring_counts = Counter()
    for it in included:
        g = gold_by_id.get(it["item_id"], set())
        scoring_counts["multi" if len(g) > 1 else "single" if g else "missing"] += 1
    L.append(f"計分類型（納入題）  : {dict(scoring_counts)}")

    txt = "\n".join(L)
    (out_dir / "corpus_report.txt").write_text(txt, encoding="utf-8")
    print(txt)
    print(f"\n已寫出: {corpus_path}")
    print(f"已寫出: {answers_path}" if args.answers else "未提供答案檔，未寫 answers.csv")
    print(f"已寫出: {excluded_path}")


if __name__ == "__main__":
    main()
