# -*- coding: utf-8 -*-
"""協定 §10.2 的穩健性檢查：選項順序打亂後，正確率是否改變？

以**題目**配對比較（每題在兩輪各有一個平均正確率），
因為同一題的多個回合不是獨立觀測。

2026-09-12：擾動輪 426 件人工覆核完成，主要比較改用**分母一**（D1：
未承諾單選計為答錯），與主研究的主要指標一致。分母二保留為描述性上下界。
等價性檢定（TOST，等價界 ±5 個百分點）在 5_analyze.R。
"""
import csv, io, collections, statistics, math, json


def load(path):
    return list(csv.DictReader(io.open(path, encoding="utf-8-sig")))


main = [r for r in load("out/scored.csv") if r["condition"] == "A"]
shuf = load("out/scored_shuffled.csv")


def item_acc(rows, committed_only):
    """{(model, item): 正確率}。committed_only=True 為分母二。"""
    d = collections.defaultdict(list)
    for r in rows:
        if committed_only and r["committed"] != "1":
            continue
        d[(r["model"], r["item_id"])].append(int(r["correct"]))
    return {k: statistics.fmean(v) for k, v in d.items()}


def table(committed_only, title):
    ma, sa = item_acc(main, committed_only), item_acc(shuf, committed_only)
    print(title)
    print("  %-28s %9s %9s %8s %-18s %6s" %
          ("模型", "原始順序", "擾動後", "差", "95% CI（配對）", "配對題數"))
    tot = []
    for m in sorted({r["model"] for r in main}):
        pairs = [(ma[(m, i)], sa[(m, i)]) for (mm, i) in ma
                 if mm == m and (m, i) in sa]
        if not pairs:
            continue
        d = [b - a for a, b in pairs]
        md_ = statistics.fmean(d)
        se = statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else float("nan")
        print("  %-28s %8.1f%% %8.1f%% %+7.1f  [%+5.1f, %+5.1f]      %4d"
              % (m, statistics.fmean(a for a, _ in pairs) * 100,
                 statistics.fmean(b for _, b in pairs) * 100,
                 md_ * 100, (md_ - 1.96 * se) * 100, (md_ + 1.96 * se) * 100,
                 len(pairs)))
        tot.extend(d)
    md_ = statistics.fmean(tot)
    se = statistics.stdev(tot) / math.sqrt(len(tot))
    print("  %-28s %8s %8s %+8.1f  [%+5.1f, %+5.1f]      %4d"
          % ("九模型合計", "", "", md_ * 100,
             (md_ - 1.96 * se) * 100, (md_ + 1.96 * se) * 100, len(tot)))
    print("  差＝擾動後 − 原始順序。CI 涵蓋 0 表示未偵測到選項位置效應。\n")


table(False, "【主要】選項擾動的影響（分母一：全題，未承諾計為答錯；以題目配對）")
table(True, "【次要】同上，分母二（僅計有承諾單一選項者；描述性上下界）")

# 兩輪都已完成人工覆核，未承諾率此時才可比。
# （覆核前不可比：未覆核者一律算成未承諾，會假裝成「擾動害模型不敢作答」。）
print("未承諾單選率（兩輪皆為人工覆核後）")
print("  %-28s %10s %10s %8s" % ("模型", "原始順序", "擾動後", "差"))
for m in sorted({r["model"] for r in main}):
    a = [r for r in main if r["model"] == m]
    b = [r for r in shuf if r["model"] == m]
    ra = 1 - sum(int(r["committed"]) for r in a) / len(a)
    rb = 1 - sum(int(r["committed"]) for r in b) / len(b)
    print("  %-28s %9.2f%% %9.2f%% %+7.2f" % (m, ra * 100, rb * 100, (rb - ra) * 100))


def status_rate(path, cond=None):
    d = collections.Counter()
    for l in open(path, encoding="utf-8"):
        r = json.loads(l)
        if cond and r["condition"] != cond:
            continue
        d[(r["model"], r["status"])] += 1
    return d


a = status_rate("out/extracted.jsonl", "A")
b = status_rate("out/extracted_shuffled.jsonl")
print("\n萃取狀態比較（擾動有沒有改變模型的書寫格式）")
print("  %-28s %20s %20s" % ("模型", "原始：需覆核／多選", "擾動：需覆核／多選"))
for m in sorted({k[0] for k in a}):
    na = sum(v for (mm, _), v in a.items() if mm == m)
    nb = sum(v for (mm, _), v in b.items() if mm == m)
    print("  %-28s %9.1f%% %6.2f%%   %9.1f%% %6.2f%%"
          % (m, a[(m, "manual")] / na * 100, a[(m, "multi")] / na * 100,
             b[(m, "manual")] / nb * 100, b[(m, "multi")] / nb * 100))
