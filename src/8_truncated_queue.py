#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""8_truncated_queue.py — 截斷回應人工覆核佇列（2026-10-31 使用者定案）。

    被輸出上限截斷的回應一律標註，並由人工覆核能否讀出答案：截斷前已有確定性描述
    （如「最不正確」「為本題答案」）或已判完全部選項者判該選項，
    否則判 UNCLEAR；判定碼與一般人工覆核相同。

規則套用到三個年度所有截斷回應，不論原本是萃取器自動判定或人工判定，
以免截斷回應因走的路徑不同而適用不同標準。空回應不列入覆核（沒有文字可讀），
但計分檔同樣標註為截斷。擾動輪不在本佇列（使用者決定不做）。

    python src/8_truncated_queue.py

輸出 out/review/truncation/：sheet.csv、responses_subset.jsonl、review.html、
README.txt。頁面不含標準答案、萃取器判定與先前的人工判定。
"""
import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out/review/truncation"
CORPUS = "data/y115/corpus_g38_all_years.jsonl"
STORAGE_KEY = "truncation_rule_v1"

_spec = importlib.util.spec_from_file_location("ex", ROOT / "src/4_extract.py")
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)

# (回應檔, 納入的條件)。v1 檔含條件 C 與擾動輪以外的全部主施測；本輪只分析 A/B。
SOURCES = [
    ("out/responses.jsonl", {"A", "B"}),
    ("out/responses_115.jsonl", {"A", "B"}),
    ("out/responses_g38.jsonl", {"A", "B"}),
]

# 規則沿革見 PROVENANCE。未判完全部選項時要求確定性描述，因為無法保證被截斷的
# 選項中沒有模型也會選的答案（否則可能形成複選）。
RULE = ("被輸出上限截斷的回應一律標註，並由人工覆核能否讀出答案：截斷前已有確定性描述"
        "（如「最不正確」「為本題答案」），或已判完全部選項者，判該選項；"
        "否則判 UNCLEAR，因為無法保證被截斷的選項中沒有模型也會選的答案。"
        "判定碼與一般人工覆核相同。")


def main():
    picked, empty = [], []
    for path, conds in SOURCES:
        rows, _ = ex.dedupe([json.loads(l) for l in
                             open(ROOT / path, encoding="utf-8") if l.strip()])
        for r in rows:
            if r["condition"] not in conds or r.get("shuffle_seed") not in (None, ""):
                continue
            if not ex.is_truncated(r):
                continue
            (picked if (r.get("text") or "").strip() else empty).append((path, r))

    picked.sort(key=lambda x: (x[1]["item_id"], x[1]["model"],
                               x[1]["condition"], int(x[1]["round"])))
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "responses_subset.jsonl").open("w", encoding="utf-8") as f:
        for _, r in picked:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (OUT / "sheet.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "item_id", "model", "condition", "round",
                    "shuffle_seed", "arm", "n_options", "verdict", "note",
                    "text_sha8", "source"])
        for i, (path, r) in enumerate(picked, 1):
            w.writerow(["%04d" % i, r["item_id"], r["model"], r["condition"],
                        r["round"], "", r.get("arm") or "default", r["n_options"],
                        "", "", ex.sha8(r["text"]), path])

    subprocess.run([sys.executable, str(ROOT / "src/6_review_html.py"),
                    "--sheet", str((OUT / "sheet.csv").relative_to(ROOT)),
                    "--out", str((OUT / "review.html").relative_to(ROOT)),
                    "--responses", str((OUT / "responses_subset.jsonl").relative_to(ROOT)),
                    "--corpus", CORPUS, "--storage-key", STORAGE_KEY], check=True)
    # 判讀頁沿用 6_review_html.py 的模板，只把規則放在頁首，判讀時隨時看得到
    html = (OUT / "review.html").read_text(encoding="utf-8")
    html = html.replace("<title>人工覆核佇列</title>", "<title>截斷回應重判</title>", 1)
    html = html.replace("<main>", "<main>\n<div class=\"card\" style=\"margin-bottom:18px\">"
                        "<b>截斷回應覆核規則</b><br>" + RULE +
                        "<br><span style=\"color:var(--mut);font-size:13px\">"
                        "本頁每件都是被輸出上限截斷的回應；回應末端即截斷處。</span></div>", 1)
    (OUT / "review.html").write_text(html, encoding="utf-8")

    by_src = {}
    for path, _ in picked:
        by_src[path] = by_src.get(path, 0) + 1
    (OUT / "README.txt").write_text(
        "截斷回應人工覆核（2026-10-31 使用者定案，事後規則）\n"
        "========================================\n\n"
        "規則：" + RULE + "\n\n"
        "納入：三個回應檔中條件 A/B、stop_reason 為輸出上限的回應，共 %d 件\n" % len(picked)
        + "".join("  %s  %d 件\n" % kv for kv in by_src.items())
        + "排除：空回應 %d 件（沒有文字可讀，計分檔仍標註截斷）；擾動輪（使用者決定不做）。\n\n" % len(empty)
        + "判讀頁 review.html 不含標準答案、萃取器判定與先前的人工判定。\n"
        "判定檔 review_sheet_rater.csv 留在本目錄：計分由 config.yaml 的\n"
        "scoring.truncation_verdicts 直接讀它，蓋過自動與覆核判定。\n"
        "它是 70 件的判定總表，只改這份，不要再放第二份匯出檔。\n",
        encoding="utf-8")
    print("截斷回應 %d 件（另有空回應 %d 件不列入）" % (len(picked), len(empty)))
    for kv in by_src.items():
        print("  %s  %d" % kv)


if __name__ == "__main__":
    main()
