#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate_answers.py — 驗證標準答案 CSV 的完整性與格式

刻意不輸出任何單一題目的答案內容，只輸出：
  - 結構檢查（欄位、題數、item_id 是否與題庫一致）
  - 格式違規的「題號」與違規類型（不含該題答案）
  - 聚合統計（A/B/C/D 分布、各 scoring 類型的題數）

如此可在不讓協作 AI 看到答案的前提下確認資料可用，
保留其在爭議題判定與錯誤分析中的中立性（研究協定 §4、§9）。

用法:
    python src/validate_answers.py --answers data/answers_113.csv --items data/items_113.jsonl
    python src/validate_answers.py --answers data/answers_114.csv --items data/items.jsonl
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

VALID_SCORING = {"single", "multi", "bonus", "void"}
RE_LETTERS = re.compile(r"^[A-F]+$")


def describe_chars(raw):
    """
    描述 gold 欄裡出現的字元「種類」，供除錯之用。

    刻意只回報類別而非字元本身：若使用者誤填了全形的Ａ－Ｄ，
    把字元印出來就等於洩漏該題答案，違反本腳本的設計原則。
    """
    kinds = []
    if any("一" <= c <= "鿿" for c in raw):
        kinds.append("中文字")
    if any("Ａ" <= c <= "Ｆ" or "ａ" <= c <= "ｆ" for c in raw):
        kinds.append("全形英文字母")
    if any(c.isdigit() for c in raw):
        kinds.append("數字")
    if any(c in "()（）[]【】" for c in raw):
        kinds.append("括號")
    if any(c.isascii() and c.isalpha() and c.upper() not in "ABCDEF" for c in raw):
        kinds.append("A-F 以外的半形字母")
    return "、".join(kinds) if kinds else f"其他符號（長度 {len(raw)}）"


def parse_gold(raw):
    """把 gold 欄位轉成集合。接受 'B'、'B|C'、'BC'、'B,C' 等寫法。"""
    if raw is None:
        return set()
    cleaned = re.sub(r"[\s|,/+]", "", raw.strip().upper())
    return set(cleaned)


def infer_scoring(gold_set, n_options=None):
    """
    CSV 若未提供 scoring 欄，依 gold 內容推斷。
    bonus 的判準是「涵蓋該題全部選項」，不能寫死為 4——
    113 年有 18 題是五選一。
    """
    if not gold_set:
        return "void"
    if n_options and len(gold_set) == n_options:
        return "bonus"
    if len(gold_set) == 1:
        return "single"
    return "multi"


def load_items(path):
    """回傳 [(item_id, 該題合法的選項標籤集合), ...]，順序即題庫順序。"""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                it = json.loads(line)
                labels = {o["label"] for o in it["options"]}
                out.append((it["item_id"], labels))
    return out


def validate(answers_path, items_path):
    with open(answers_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        sys.exit(f"{answers_path} 沒有任何資料列")

    cols = list(rows[0].keys())
    has_scoring = "scoring" in cols

    # 先載入題庫：推斷 scoring 時需要知道該題有幾個選項
    # （bonus 的判準是「涵蓋該題全部選項」，四選一與五選一的門檻不同）
    item_info = load_items(items_path)
    labels_by_id = dict(item_info)
    item_ids = [i for i, _ in item_info]

    problems = []          # (item_id, 問題描述) —— 不含答案內容
    gold_by_id = {}
    scoring_by_id = {}

    for i, r in enumerate(rows, start=2):  # 第 2 列起為資料
        iid = (r.get("item_id") or "").strip()
        if not iid:
            problems.append((f"第{i}列", "item_id 空白"))
            continue

        raw_gold = (r.get("gold") or "").strip()
        gold = parse_gold(raw_gold)

        if raw_gold and not RE_LETTERS.match(re.sub(r"[\s|,/+]", "", raw_gold.upper())):
            problems.append((iid, "gold 含 A-F 以外的字元：" + describe_chars(raw_gold)))
            continue
        if len(re.sub(r"[\s|,/+]", "", raw_gold.upper())) != len(gold):
            problems.append((iid, "gold 有重複字母"))

        scoring = (r.get("scoring") or "").strip().lower() if has_scoring else ""
        if has_scoring and scoring and scoring not in VALID_SCORING:
            problems.append((iid, f"scoring 值不合法（{scoring}）"))
            scoring = ""
        n_opts = len(labels_by_id.get(iid, ()))
        if not scoring:
            scoring = infer_scoring(gold, n_opts)

        # 一致性：scoring 與 gold 的字母數必須相符
        n = len(gold)
        if scoring == "single" and n != 1:
            problems.append((iid, f"scoring=single 但 gold 有 {n} 個答案"))
        elif scoring == "multi" and not (2 <= n < max(n_opts, 3)):
            problems.append((iid, f"scoring=multi 但 gold 有 {n} 個答案"
                                  f"（該題 {n_opts} 個選項）"))
        elif scoring == "bonus" and n_opts and n != n_opts:
            problems.append((iid, f"scoring=bonus 但 gold 不是全部 {n_opts} 個選項"))
        elif scoring == "void" and n != 0:
            problems.append((iid, "scoring=void 但 gold 非空白"))

        gold_by_id[iid] = gold
        scoring_by_id[iid] = scoring

    # 交叉檢查：答案字母必須存在於該題的選項中。
    # 113 年混有四選一與五選一，四選一題目若填了 E 就是明確錯誤。
    for iid, gold in gold_by_id.items():
        labels = labels_by_id.get(iid)
        if labels is None:
            continue
        bad_letters = gold - labels
        if bad_letters:
            problems.append((iid, f"答案落在該題選項範圍外"
                                  f"（該題只有 {len(labels)} 個選項）"))
        if scoring_by_id.get(iid) == "bonus" and gold != labels:
            problems.append((iid, "scoring=bonus 但 gold 未涵蓋該題全部選項"))

    missing = [i for i in item_ids if i not in gold_by_id]
    extra = [i for i in gold_by_id if i not in item_ids]
    blank = [i for i in item_ids
             if i in gold_by_id and not gold_by_id[i]
             and scoring_by_id.get(i) != "void"]

    # --- 聚合統計（不揭露個別題目） ---
    single_ids = [i for i, s in scoring_by_id.items() if s == "single"]
    dist = Counter()
    for i in single_ids:
        dist.update(gold_by_id[i])
    scoring_counts = Counter(scoring_by_id.values())

    print(f"檔案                : {answers_path}")
    print(f"欄位                : {cols}")
    print(f"資料列數            : {len(rows)}")
    print(f"題庫題數            : {len(item_ids)}")
    print(f"item_id 缺漏        : {missing if missing else '無'}")
    print(f"item_id 多餘        : {extra if extra else '無'}")
    print(f"gold 空白但非 void  : {blank if blank else '無'}")
    print()
    print(f"計分類型分布        : "
          f"single={scoring_counts.get('single', 0)} "
          f"multi={scoring_counts.get('multi', 0)} "
          f"bonus={scoring_counts.get('bonus', 0)} "
          f"void={scoring_counts.get('void', 0)}")
    print(f"單答案題的 A/B/C/D/E: {[dist.get(k, 0) for k in 'ABCDE']}"
          f"   總和 {sum(dist.values())}")
    sizes = Counter(len(l) for _, l in item_info)
    print(f"題庫選項數分布      : {dict(sorted(sizes.items()))}")
    if scoring_counts.get("multi") or scoring_counts.get("bonus") or scoring_counts.get("void"):
        special = sorted(i for i, s in scoring_by_id.items() if s != "single")
        print(f"非單答案題的題號    : {special}")
    print()
    if problems:
        print(f"格式問題 {len(problems)} 筆：")
        for iid, msg in problems:
            print(f"    {iid}  {msg}")
    else:
        print("格式檢查：全部通過")

    ok = not (missing or extra or blank or problems)
    print(f"\n結論: {'可用於分析' if ok else '需修正後才可使用'}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--answers", required=True)
    ap.add_argument("--items", required=True)
    args = ap.parse_args()
    for p in (args.answers, args.items):
        if not Path(p).exists():
            sys.exit(f"找不到檔案: {p}")
    validate(args.answers, args.items)


if __name__ == "__main__":
    main()
