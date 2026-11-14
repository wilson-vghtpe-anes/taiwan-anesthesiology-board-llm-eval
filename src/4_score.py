#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
4_score.py — 把作答判定與標準答案併表計分

管線順序:
    3_run.py / 3_batch.py → 4_extract.py → （人工覆核）→ 4_score.py → 5_analyze.R

用法:
    python src/4_score.py                       # 主要施測
    python src/4_score.py --responses out/responses_shuffled.jsonl \\
        --extracted out/extracted_shuffled.jsonl --tag shuffled   # 擾動輪

輸出:
    out/scored.csv          每則回應一列，給 5_analyze.R 用
    out/score_by_cell.csv   模型×條件的聚合表
    終端機報表

**本程式讀取 data/answers.csv，但絕不輸出任何一題的答案內容。**
輸出檔只有 correct 0/1，沒有 gold 欄；終端機只印聚合統計。
如此協作 AI 可以看輸出、除錯、討論結果，而仍未接觸標準答案
（研究協定 §4、§9；工作紀律第 2 條）。

三個計分決定，都必須在論文的方法段交代:
  1. 雙分母。分母一＝全部作答機會（未承諾單選者計為答錯），分母二＝
     模型確實承諾了單一選項者。兩個數字回答不同的問題：分母一是
     「這個模型在這場考試會拿幾分」，分母二是「它想選的那個選項對不對」。
     只報一個都會誤導——只報分母二會把「不作答」變成免費的避險。
  2. 隨機猜對基準線是逐題的 1/選項數 取平均（本題庫 0.2453），
     不是 0.25。113 年有 18 題五選一。
  3. scoring=multi 的題目只有 113-074。使用者於 2026-09-05 確認：
     **該題是單選題，兩個選項都算對**，故以 --multi-rule any 計分
     （模型選到其中之一即算對）。此為定案。
"""
import argparse
import collections
import csv
import importlib.util
import json
import math
import re
import statistics
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("ex", ROOT / "src/4_extract.py")
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)

LETTERS = set("ABCDEF")


# --- 統計 -------------------------------------------------------------------
def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def cluster_ci(item_means, z=1.96):
    """以**題目**為叢集的區間。同一題的多個回合不是獨立觀測，
    直接對 960 則回應算 Wilson 會低估不確定性。各回合數相同時，
    題目平均數的平均等於整體正確率，點估計不變，只有區間變寬。"""
    n = len(item_means)
    if n < 2:
        return (float("nan"), float("nan"))
    m = statistics.fmean(item_means)
    se = statistics.stdev(item_means) / math.sqrt(n)
    return (m - z * se, m + z * se)


# --- 標準答案（只在程式內部使用，絕不輸出）---------------------------------
def parse_gold(raw):
    """與 validate_answers.py 同一套解析：接受 'B'、'B|C'、'BC'、'B,C'。"""
    return set(re.sub(r"[\s|,/+]", "", (raw or "").strip().upper()))


def infer_scoring(gold, n_options):
    if not gold:
        return "void"
    if n_options and len(gold) == n_options:
        return "bonus"          # 送分題：涵蓋全部選項
    return "single" if len(gold) == 1 else "multi"


def load_gold(path, n_opts_by_id):
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            iid = (r.get("item_id") or "").strip()
            if not iid:
                continue
            g = parse_gold(r.get("gold"))
            sc = (r.get("scoring") or "").strip().lower() or \
                infer_scoring(g, n_opts_by_id.get(iid))
            out[iid] = (g, sc)
    return out


# --- 作答 -------------------------------------------------------------------
# 未承諾單選時的類別。三者語意不同，不可壓成一種：
#   MULTI    模型明確給出多個選項而未二選一   ← 模型行為，是研究結果的一部分
#   NONE     模型沒給出任何選項               ← 模型行為
#   UNCLEAR  判讀者看不出模型選了哪個         ← 測量困難，不是模型行為
NONCOMMIT = ("MULTI", "NONE", "UNCLEAR")


def answered_letters(rec, resp, verdict):
    """回傳 (原始標籤集合, 來源, 未承諾類別)。擾動輪的字母一律換算回原始標籤。

    自動判定：4_extract.py 已用 label_map 換算好，直接用 letters_original。
    人工判定：判讀者看到的是模型看到的（擾動後的）選項，填的字母因此是
              擾動後的標籤，必須自己過一次 label_map。漏掉這一步，
              擾動輪的人工判定會全部對到錯的選項。"""
    # 人工判定優先於自動判定（研究協定；manuscript 的方法段也是這樣寫的）。
    # 上游已把指紋不符的判定丟掉，能走到這裡的都是對著現行回應文字下的判定。
    # 2026-09-12 以前的版本是反過來的——auto／multi 直接短路，人工判定只在
    # status=manual 時才讀。實測兩者從未衝突（280 筆重疊中 17 筆不一致全部
    # 是指紋不符者），故此次改動不動任何一個數字；改的是「人工覆核了卻不算數」
    # 這個結構性問題：沒有這一步，覆核 multi 案件會判了等於沒判。
    if verdict and verdict in LETTERS:
        lm = (resp or {}).get("label_map") or {}
        return {lm.get(verdict, verdict)}, "human", ""
    if rec["status"] in ("auto", "multi") and not verdict:
        letters = set(rec.get("letters_original") or rec["letters"])
        return letters, "auto", ("" if len(letters) == 1 else
                                 "MULTI" if len(letters) > 1 else "NONE")
    if verdict:
        # 人工判定的 MULTI／NONE／UNCLEAR 必須原樣帶出。
        # 2026-09-12 之前這裡只回傳空集合，answer 欄因此把人工判的 MULTI
        # 寫成 NONE：主施測少算 30 則、擾動輪少算 15 則「模型不肯二選一」。
        # 計分結果不受影響（未承諾單選一律計為答錯），錯的只有類別標籤。
        return set(), "human", (verdict if verdict in NONCOMMIT else "UNCLEAR")
    return set(), "none", ("NONE" if rec["status"] == "empty" else "UNREVIEWED")


def score_one(letters, gold, scoring, multi_rule):
    """回傳 (correct, scorable)。scorable=False 表示該題不計分（void）。"""
    if scoring == "void":
        return (None, False)
    if scoring == "bonus":
        return (True, True)             # 送分題：全體給分
    if len(letters) != 1:
        return (False, True)            # 未承諾單選：分母一計為答錯
    letter = next(iter(letters))
    if scoring == "single":
        return (letter in gold, True)
    if multi_rule == "exact":
        return (letters == gold, True)
    return (letter in gold, True)       # 兩個選項皆給分


# --- 主流程 -----------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="計分")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--responses", default="out/responses.jsonl")
    ap.add_argument("--extracted", default="out/extracted.jsonl")
    ap.add_argument("--verdicts", default="out/review/adjudication/main/verdicts")
    ap.add_argument("--tag", default="", help="輸出檔名後綴，例如 shuffled")
    ap.add_argument("--multi-rule", choices=["any", "exact"], default=None,
                    help="覆寫 config.yaml 的 scoring.multi_rule（預設 any）")
    ap.add_argument("--noncommit", choices=["incorrect", "exclude"], default=None,
                    help="未承諾單選者的處理；覆寫 config.yaml 的 scoring.noncommit")
    ap.add_argument("--selection", default=None,
                    help="選擇組 id（輸出檔名後綴）；覆寫 config.yaml 的 selection.id")
    ap.add_argument("--models", default=None,
                    help="逗號分隔的模型 id；覆寫 config.yaml 的 selection.models")
    ap.add_argument("--conditions", default=None,
                    help="逗號分隔的條件；覆寫 config.yaml 的 selection.conditions")
    ap.add_argument("--corpus", default=None,
                    help="題庫；覆寫 config.yaml 的 corpus（115 年用 data/y115/corpus.jsonl）")
    ap.add_argument("--answers", default=None,
                    help="標準答案；覆寫 config.yaml 的 answers（115 年用 data/y115/answers.csv）")
    ap.add_argument("--truncation-verdicts", default=None,
                    help="截斷回應人工覆核的匯出 CSV；覆寫 config.yaml 的 "
                         "scoring.truncation_verdicts。優先於自動與覆核判定。"
                         "none＝不套用（重現 AB：--selection AB --truncation-verdicts none）")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(ROOT / args.config, encoding="utf-8"))

    # --- 選擇層與計分規則（v2）-------------------------------------------
    # 這些決定在 v1 是寫死的；v2 把它們搬到 config.yaml 的 selection / scoring，
    # 讓「換一組模型／條件」或「換一種分母」變成改設定而不是改程式。
    # 完全不設定時行為與 v1 相同，v1 的輸出因此仍可逐位元重現。
    sel = dict(cfg.get("selection") or {})
    sco = dict(cfg.get("scoring") or {})

    def _csv_list(x):
        return [t.strip() for t in str(x).split(",") if t.strip()]

    sel_id = args.selection if args.selection is not None else str(sel.get("id") or "")
    sel_models = (_csv_list(args.models) if args.models
                  else [str(x) for x in (sel.get("models") or [])])
    sel_conds = (_csv_list(args.conditions) if args.conditions
                 else [str(x) for x in (sel.get("conditions") or [])])
    sel_items = sel.get("items", "all")
    multi_rule = args.multi_rule or str(sco.get("multi_rule") or "any")
    noncommit_rule = args.noncommit or str(sco.get("noncommit") or "incorrect")
    maj_include_nc = bool(sco.get("majority_include_noncommit", False))
    trunc_path = args.truncation_verdicts or sco.get("truncation_verdicts") or ""
    if trunc_path == "none":
        trunc_path = ""
    # v2 模式＝有任何一項偏離 v1 的寫死設定。只有此時才多寫 in_denom 欄，
    # 以免 v1 的輸出格式被動到。
    v2mode = (bool(sel_id) or bool(sel_models) or bool(sel_conds)
              or (sel_items not in (None, "all", "ALL"))
              or noncommit_rule != "incorrect" or maj_include_nc
              or bool(trunc_path))

    # 護欄：有子集或改了計分規則卻沒有 id，輸出會寫到 out/scored.csv，
    # 把 v1 的對照資料覆寫掉而且不會有任何警告。直接拒絕執行。
    if v2mode and not sel_id:
        raise SystemExit(
            "拒絕執行：selection/scoring 已偏離 v1（models=%s conditions=%s "
            "items=%s noncommit=%s），但沒有 selection.id。\n"
            "沒有 id 會寫到 out/scored.csv 並覆寫 v1 的對照檔。\n"
            "請在 config.yaml 設 selection.id，或加 --selection <id>。\n"
            "若真的要重現 v1，把 selection 的 models/conditions 清空、"
            "items 設 all、scoring 回到 multi_rule=any / noncommit=incorrect。"
            % (sel_models or "全部", sel_conds or "全部", sel_items,
               noncommit_rule))

    exam_dates = {str(k): str(v) for k, v in cfg["exam_dates"].items()}
    cutoff = {m["id"]: str(m.get("training_cutoff", "")) for m in cfg["models"]}

    items = {i["item_id"]: i for i in
             (json.loads(l) for l in
              open(ROOT / (args.corpus or cfg["corpus"]), encoding="utf-8")
              if l.strip())}
    def _item_ok(iid):
        """selection.items 支援 all／題號清單／{years: [...], ids: [...]}。"""
        if isinstance(sel_items, dict):
            yrs = [str(y) for y in (sel_items.get("years") or [])]
            ids = [str(x) for x in (sel_items.get("ids") or [])]
            if yrs and iid.split("-")[0] not in yrs:
                return False
            if ids and iid not in ids:
                return False
            return True
        return iid in {str(x) for x in sel_items}

    if sel_items not in (None, "all", "ALL"):
        items = {k: v for k, v in items.items() if _item_ok(k)}
        if not items:
            raise SystemExit("selection.items 篩掉了全部題目")

    n_opts = {k: v["n_options"] for k, v in items.items()}
    gold = load_gold(ROOT / (args.answers or cfg["answers"]), n_opts)

    resp_rows, _ = ex.dedupe([json.loads(l) for l in
                              open(ROOT / args.responses, encoding="utf-8") if l.strip()])
    resp = {ex.vkey(r): r for r in resp_rows if r.get("ok")}
    sha = {k: ex.sha8(r.get("text")) for k, r in resp.items()}

    # 人工判定：只採用指紋與目前回應相符者
    verdicts, stale = {}, 0
    vdir = ROOT / args.verdicts
    for path in sorted(vdir.glob("*.csv")) if vdir.exists() else []:
        if path.name.startswith("_"):
            continue
        with path.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                v = (r.get("verdict") or "").strip().upper()
                if not v:
                    continue
                k = ex.vkey(r)
                if r.get("text_sha8") and k in sha and r["text_sha8"] != sha[k]:
                    stale += 1
                    continue
                verdicts.setdefault(path.stem, {})[k] = v
    raters = sorted(verdicts)
    primary = verdicts[raters[0]] if raters else {}

    # 截斷回應人工覆核（2026-10-31 使用者定案）：被輸出上限截斷的回應一律標註
    # （truncated 欄），並由人工覆核能否讀出答案，不論原本是萃取器判定或覆核
    # 判定，因此這份判定蓋過兩者。
    # 只放進 primary 會被 answered_letters 當人工判定處理，正好是要的行為：
    # 字母照用，MULTI／NONE／UNCLEAR 即使萃取器有字母也計為未承諾。
    n_trunc = n_trunc_stale = 0
    if trunc_path:
        primary = dict(primary)
        with (ROOT / trunc_path).open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                v = (r.get("verdict") or "").strip().upper()
                k = ex.vkey(r)
                if not v or k not in sha:
                    continue        # 這份回應檔沒有這一則（重判檔涵蓋三個年度）
                if r.get("text_sha8") and r["text_sha8"] != sha[k]:
                    n_trunc_stale += 1
                    continue
                primary[k] = v
                n_trunc += 1

    ext = [json.loads(l) for l in
           open(ROOT / args.extracted, encoding="utf-8") if l.strip()]

    # --- 逐則計分 ---
    rows, unscorable = [], []
    skipped_by_selection = 0
    for rec in ext:
        if (rec["item_id"] not in items
                or (sel_models and rec["model"] not in sel_models)
                or (sel_conds and rec["condition"] not in sel_conds)):
            skipped_by_selection += 1
            continue
        k = ex.vkey(rec)
        iid = rec["item_id"]
        g, sc = gold.get(iid, (set(), "void"))
        letters, source, ncat = answered_letters(rec, resp.get(k), primary.get(k))
        correct, scorable = score_one(letters, g, sc, multi_rule)
        if not scorable:
            unscorable.append(iid)
            continue
        committed = len(letters) == 1
        rows.append({
            "model": rec["model"], "family": rec["family"], "tier": rec["tier"],
            "condition": rec["condition"], "round": rec["round"], "item_id": iid,
            "year": iid.split("-")[0], "n_options": rec["n_options"],
            "shuffle_seed": rec.get("shuffle_seed") or "",
            "scoring": sc, "source": source, "status": rec["status"],
            "committed": int(committed),
            "answer": "".join(sorted(letters)) if committed else ncat,
            "correct": int(bool(correct)),
            # 分母政策：incorrect＝未承諾單選者留在分母並計為答錯（v1 的 D1）；
            # exclude＝把它們排除在分母之外。欄位留著，讓 R 端看得到政策。
            "in_denom": int(committed or noncommit_rule == "incorrect"),
            "truncated": int(ex.is_truncated(resp.get(k))),
        })

    tag = ("_" + args.tag) if args.tag else ""
    sid = ("_" + sel_id) if sel_id else ""
    out_rows = ROOT / f"out/scored{sid}{tag}.csv"
    keys = list(rows[0].keys())
    if not v2mode:
        keys = [k for k in keys if k != "in_denom"]   # 維持 v1 的欄位格式
    if not trunc_path:
        keys = [k for k in keys if k != "truncated"]  # 維持 v1／AB 的欄位格式
    with out_rows.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    # --- 報表 ---
    chance = statistics.fmean(1 / v["n_options"] for v in items.values())
    print("=" * 74)
    print("計分結果" + (f"（{args.tag}）" if args.tag else ""))
    print("=" * 74)
    print(f"回應 {len(rows):,} 則   題目 {len(items)} 題   "
          f"評分者 {len(raters)}（{', '.join(raters) or '無'}）")
    print(f"人工判定採用 {len(primary):,} 筆"
          + (f"，因指紋不符排除 {stale} 筆" if stale else ""))
    if trunc_path:
        print(f"截斷覆核 {trunc_path}：套用 {n_trunc} 筆"
              + (f"，因指紋不符排除 {n_trunc_stale} 筆" if n_trunc_stale else ""))
        n_cut = [r for r in rows if r["truncated"]]
        print(f"標註截斷 {len(n_cut)} 則：讀出單一答案 "
              f"{sum(r['committed'] for r in n_cut)} 則、未承諾 "
              f"{sum(1 - r['committed'] for r in n_cut)} 則")
    if v2mode:
        print("選擇組 %s   模型 %s   條件 %s   題目 %s"
              % (sel_id or "（未命名）",
                 ",".join(sel_models) if sel_models else "全部",
                 ",".join(sel_conds) if sel_conds else "全部",
                 "全部" if sel_items in (None, "all", "ALL")
                 else "%d 題" % len(items)))
        print("計分規則 multi=%s  noncommit=%s  多數決納入未承諾=%s"
              % (multi_rule, noncommit_rule, maj_include_nc))
        print("因選擇而略過的回應 %d 則" % skipped_by_selection)
    sc_n = collections.Counter(sc for iid, (_g, sc) in gold.items() if iid in items)
    print(f"題目計分類型 {dict(sc_n)}   multi 規則 {multi_rule}"
          + (f"   不計分（void）{len(set(unscorable))} 題" if unscorable else ""))
    odd = sorted(iid for iid, (_g, sc) in gold.items()
                 if iid in items and sc != "single")
    if odd:
        # 只印題號不印答案。這些題的計分方式須在論文交代，且要人確認過。
        print(f"  非單一答案的題目（請確認計分假設）：{', '.join(odd)}")
    print(f"隨機猜對基準線 {chance:.4f}（逐題 1/選項數 取平均，不是 0.25）")

    def cell(rs):
        """回傳 (n, 分母一正確率, 叢集CI, n_committed, 分母二正確率, 叢集CI)

        分母一依 scoring.noncommit：incorrect 時是全部作答機會（v1 的 D1），
        exclude 時只留承諾單選者（此時兩個分母相同）。"""
        rs = [r for r in rs if r.get("in_denom", 1)]
        n = len(rs)
        k1 = sum(r["correct"] for r in rs)
        byitem = collections.defaultdict(list)
        for r in rs:
            byitem[r["item_id"]].append(r["correct"])
        ci1 = cluster_ci([statistics.fmean(v) for v in byitem.values()])
        com = [r for r in rs if r["committed"]]
        k2 = sum(r["correct"] for r in com)
        byitem2 = collections.defaultdict(list)
        for r in com:
            byitem2[r["item_id"]].append(r["correct"])
        ci2 = cluster_ci([statistics.fmean(v) for v in byitem2.values()])
        return n, k1, ci1, len(com), k2, ci2

    by = collections.defaultdict(list)
    for r in rows:
        by[(r["model"], r["condition"])].append(r)

    conds = sorted({r["condition"] for r in rows})
    for c in conds:
        print(f"\n── 條件 {c}" + ("（主要條件：無 system prompt）" if c == "A" else "")
              + " " + "─" * 52)
        print("  %-28s %7s %-18s %7s %-18s" %
              ("模型", "全題", "95% CI（題叢集）", "有作答", "95% CI（題叢集）"))
        for m in sorted({r["model"] for r in rows}):
            rs = by.get((m, c))
            if not rs:
                continue
            n, k1, ci1, nc, k2, ci2 = cell(rs)
            print("  %-28s %6.1f%% [%5.1f, %5.1f]     %6.1f%% [%5.1f, %5.1f]  n=%d/%d"
                  % (m, k1 / n * 100, ci1[0] * 100, ci1[1] * 100,
                     k2 / nc * 100 if nc else float("nan"),
                     ci2[0] * 100, ci2[1] * 100, nc, n))

    # --- 未承諾率（次要結果指標）---
    print("\n── 未承諾單選率（次要結果指標，原研究未報告此量）" + "─" * 22)
    print("  %-28s %s" % ("模型", " ".join("%8s" % ("條件 " + c) for c in conds)))
    for m in sorted({r["model"] for r in rows}):
        cells = []
        for c in conds:
            rs = by.get((m, c), [])
            cells.append("%6.2f%%" % (100 * sum(1 - r["committed"] for r in rs) / len(rs))
                         if rs else "     —")
        print("  %-28s %s" % (m, " ".join("%8s" % x for x in cells)))

    nc_rows = [r for r in rows if not r["committed"]]
    tally = collections.Counter(r["answer"] for r in nc_rows)
    print("\n  未承諾的 %d 則分為三類（語意不同，論文不可併報）:" % len(nc_rows))
    for label, desc in (("MULTI", "模型給出多個選項而未二選一（模型行為）"),
                        ("NONE", "模型沒給出任何選項（模型行為）"),
                        ("UNCLEAR", "判讀者看不出模型選了哪個（測量困難）"),
                        ("UNREVIEWED", "尚未人工判讀")):
        if tally.get(label):
            print("    %-10s %4d 則 (%.2f%%)  %s"
                  % (label, tally[label], 100 * tally[label] / len(rows), desc))

    # --- 多數決與一致性（config §隨機性 預先登錄）---
    print("\n── 多數決正確率與回合一致性（每題 %s 回合）"
          % sorted({len({r['round'] for r in rows})})[0] + "─" * 20)
    print("  多數決＝5 回合的眾數答案是否正確（平手不給分）；"
          "全體一致＝5 回合都作答且都選同一個選項的題目比例（不論對錯）")
    print("  %-28s %-4s %10s %10s %10s"
          % ("模型", "條件", "多數決正確", "全體一致", "單次平均"))
    for m in sorted({r["model"] for r in rows}):
        for c in conds:
            rs = by.get((m, c), [])
            if not rs:
                continue
            byitem = collections.defaultdict(list)
            for r in rs:
                byitem[r["item_id"]].append(r)
            maj = unan = 0
            for iid, xs in byitem.items():
                ans = [x["answer"] for x in xs
                       if x["committed"] or maj_include_nc]
                if len(ans) == len(xs) and len(set(ans)) == 1:
                    unan += 1        # 每一回合都作答，且都是同一個選項
                if not ans:
                    continue
                cnt = collections.Counter(ans).most_common()
                if len(cnt) > 1 and cnt[0][1] == cnt[1][1]:
                    continue                      # 平手：不給分
                win = cnt[0][0]
                maj += any(x["correct"] for x in xs if x["answer"] == win)
            ni = len(byitem)
            print("  %-28s %-4s %9.1f%% %9.1f%% %9.1f%%"
                  % (m, c, maj / ni * 100, unan / ni * 100,
                     statistics.fmean(r["correct"] for r in rs) * 100))

    # --- 污染分析用的格子平均（檢定留給 5_analyze.R）---
    print("\n── 污染分析的格子平均（差異中的差異，檢定在 5_analyze.R）" + "─" * 12)
    print("  跨界＝訓練截止日在 113 年筆試之後、114 年筆試之前")
    print("  差＝113 − 114。若存在污染優勢，跨界組的差應**高於**對照組的差")
    print("  %-28s %-6s %8s %8s %9s" % ("模型", "組別", "113 年", "114 年", "差"))
    for m in sorted({r["model"] for r in rows}):
        cu = cutoff.get(m, "")
        grp = "跨界" if exam_dates["113"] < cu < exam_dates["114"] else "對照"
        rs = [r for r in rows if r["model"] == m and r["condition"] == "A"]
        if not rs:
            continue
        a = [r["correct"] for r in rs if r["year"] == "113"]
        b = [r["correct"] for r in rs if r["year"] == "114"]
        if not a or not b:
            continue
        ma, mb = statistics.fmean(a) * 100, statistics.fmean(b) * 100
        print("  %-28s %-6s %7.1f%% %7.1f%% %+8.1f" % (m, grp, ma, mb, ma - mb))

    # --- 聚合表 ---
    out_cell = ROOT / f"out/score_by_cell{sid}{tag}.csv"
    with out_cell.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "family", "tier", "condition", "n", "n_correct",
                    "acc_all", "acc_all_lo", "acc_all_hi", "n_committed",
                    "n_correct_committed", "acc_committed", "acc_comm_lo",
                    "acc_comm_hi", "noncommit_rate"])
        for (m, c), rs in sorted(by.items()):
            n, k1, ci1, nc, k2, ci2 = cell(rs)
            w.writerow([m, rs[0]["family"], rs[0]["tier"], c, n, k1,
                        f"{k1/n:.6f}", f"{ci1[0]:.6f}", f"{ci1[1]:.6f}", nc, k2,
                        f"{k2/nc:.6f}" if nc else "",
                        f"{ci2[0]:.6f}", f"{ci2[1]:.6f}",
                        f"{1 - nc/n:.6f}"])

    print(f"\n已寫出 {out_rows}")
    print(f"已寫出 {out_cell}")


if __name__ == "__main__":
    main()
