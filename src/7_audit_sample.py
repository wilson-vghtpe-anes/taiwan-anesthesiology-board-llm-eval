#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""7_audit_sample.py — 自動萃取的盲判稽核抽樣

為什麼需要這個：
    `out/review/adjudication/*/verdicts/` 裡的人工判定，全部來自「萃取器判不出來」
    的案件。那是**有偏樣本**，拿它算出來的一致率不能當成自動萃取的正確率
    ——它只說明「萃取器放棄的那些，人可以判得出來」。
    要報告自動萃取的正確率，必須從**自動判定的案件**裡隨機抽樣重判。

用法:
    python src/7_audit_sample.py            # 抽樣並產生盲判佇列
    python src/7_audit_sample.py --score    # 判完後計算一致率與 95% CI

    # 兩條啟發式退路的普查（不是抽樣——母體只有 206 件，小到可以全判）
    python src/7_audit_sample.py --methods sole_paren,negative_declaration \\
        --all --dir out/review/audit/main_fallback
    python src/7_audit_sample.py --score --dir out/review/audit/main_fallback

為什麼要分層：預設的隨機抽樣按母體比例抽，而兩條退路只佔 206/25,134（0.82%），
200 件裡期望值 1.6 件——實際抽到 sole_paren 2 件、negative_declaration 0 件。
那個 200/200 因此幾乎只驗證了 declaration 這條主路徑（宣告詞＋字母的直接比對，
本來就最不容易錯），對靠上下文推斷的兩條退路近乎沒有證據力。
退路使用率在模型之間差 88 倍（terra 88 件、sol 0 件），若退路全錯，
條件 A 的正確率最壞會位移 −8.5 個百分點並改變模型排名——這個量不能用
「只佔 0.8%」帶過，只能靠普查把它變成已知數。

盲判：案件檔不含標準答案，**也不含萃取器判出來的字母**。
判讀的問題與人工覆核完全相同：「模型選了哪個選項」。
"""
import argparse
import collections
import csv
import hashlib
import importlib.util
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AD = ROOT / "out/review/audit/main_sample"   # 預設；main() 依 --dir 覆寫

_spec = importlib.util.spec_from_file_location("ex", ROOT / "src/4_extract.py")
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def load_responses(path):
    rows, _ = ex.dedupe([json.loads(l) for l in
                         open(path, encoding="utf-8") if l.strip()])
    return {ex.vkey(r): r for r in rows if r.get("ok")}


def draw(args):
    items = {i["item_id"]: i for i in
             (json.loads(l) for l in
              open(ROOT / args.corpus, encoding="utf-8") if l.strip())}
    ext = [json.loads(l) for l in
           open(ROOT / args.extracted, encoding="utf-8") if l.strip()]
    auto = [r for r in ext if r["status"] == "auto"]
    population = len(auto)
    if args.methods:
        want = {m.strip() for m in args.methods.split(",") if m.strip()}
        bad = want - {r["method"] for r in auto}
        if bad:
            raise SystemExit("這些 method 在母體中不存在：%s\n可用的有：%s"
                             % (sorted(bad),
                                sorted({r["method"] for r in auto})))
        auto = [r for r in auto if r["method"] in want]
        print("依 method 篩選：%s → 母體 %d 件（全體 %d 件的 %.2f%%）"
              % (sorted(want), len(auto), population,
                 100 * len(auto) / population))
    resp = load_responses(ROOT / args.responses)

    # 已完成的稽核不可被覆寫：draw() 會清掉 cases/ 並重寫 sheet 與
    # extractor_hidden，跑錯目錄就等於把先前的判讀結果連同對照答案一起銷毀。
    done = [p for p in AD.glob("*_*.csv")
            if p.name not in ("extractor_hidden.csv", "sheet.csv")]
    if done and not args.force:
        raise SystemExit(
            "%s 內已有判讀結果（%s），重抽會覆寫掉。\n"
            "要另做一份稽核請用 --dir 指到新目錄；確定要重抽才加 --force。"
            % (AD, "、".join(p.name for p in done)))

    if args.all:
        pick = list(auto)              # 普查：母體小到不必抽樣，也就沒有抽樣誤差
    else:
        rng = random.Random(args.seed)
        pick = rng.sample(auto, min(args.n, len(auto)))
    pick.sort(key=lambda r: (r["item_id"], r["model"], r["condition"], r["round"]))

    (AD / "cases").mkdir(parents=True, exist_ok=True)
    for old in (AD / "cases").glob("*.txt"):
        old.unlink()

    sheet, hidden = [], []
    for i, r in enumerate(pick, 1):
        k = ex.vkey(r)
        src = resp.get(k)
        if src is None:
            raise SystemExit("找不到回應：%s" % (k,))
        it = items[r["item_id"]]
        cid = "%04d" % i
        fn = "%s_%s_%s_%s_r%s.txt" % (cid, r["item_id"], r["model"],
                                      r["condition"], r["round"])
        # 擾動輪：必須依模型實際看到的順序呈現選項（同 4_extract.py 的佇列）。
        # 照原始順序印，判讀者會對著錯的選項文字填字母，產生看似合理但錯誤的
        # 判定，而且下游沒有任何檢查抓得到。萃取器的 auto 存的也是模型看到的
        # 標籤（letters 而非 letters_original），兩邊才對得起來。
        lm = (src.get("label_map") or {}) if src else {}
        by_label = {o["label"]: o["text"] for o in it["options"]}
        shown = ([{"label": L, "text": by_label[lm[L]]} for L in sorted(lm)]
                 if lm and any(k2 != v for k2, v in lm.items()) else it["options"])
        lines = ["=" * 72,
                 "稽核案件 %s   本檔不含標準答案，也不含萃取器的判定" % cid,
                 "模型 %s   條件 %s   回合 %s   題號 %s   選項數 %d"
                 % (r["model"], r["condition"], r["round"], r["item_id"],
                    it["n_options"])
                 + ("   ★選項擾動輪 seed=%s：以下選項為模型實際看到的順序"
                    % r.get("shuffle_seed")
                    if r.get("shuffle_seed") is not None else ""),
                 "-" * 72, "【題目】", it["stem"]]
        for o in shown:
            lines.append("(%s) %s" % (o["label"], o["text"]))
        lines += ["-" * 72, "【模型回應】", (src.get("text") or "(空白)").strip(),
                  "=" * 72,
                  "判定：A-F 明確選了該選項／MULTI 多個未二選一／"
                  "NONE 未作答／UNCLEAR 讀不出來"]
        (AD / "cases" / fn).write_text("\n".join(lines), encoding="utf-8")
        sheet.append({"case_id": cid, "item_id": r["item_id"], "model": r["model"],
                      "condition": r["condition"], "round": r["round"],
                      "n_options": r["n_options"], "file": fn,
                      "verdict": "", "note": ""})
        # shuffle_seed 與 arm 是天然鍵的一部分。少了它們，--score 的過期檢查
        # 會拿空種子去查擾動輪的回應，查不到就把整份稽核誤報成「已過期」。
        hidden.append({"case_id": cid, "item_id": r["item_id"], "model": r["model"],
                       "condition": r["condition"], "round": r["round"],
                       "shuffle_seed": r.get("shuffle_seed"),
                       "arm": r.get("arm", "default"),
                       "auto": "".join(r["letters"]), "method": r["method"],
                       "text_sha8": ex.sha8(src.get("text"))})

    with (AD / "sheet.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(sheet[0].keys()))
        w.writeheader()
        w.writerows(sheet)
    # 萃取器的答案另存，判讀時不會看到
    with (AD / "extractor_hidden.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, list(hidden[0].keys()))
        w.writeheader()
        w.writerows(hidden)
    (AD / "sample_spec.json").write_text(json.dumps({
        "seed": None if args.all else args.seed,
        "mode": "census" if args.all else "random_sample",
        "methods": sorted(m.strip() for m in args.methods.split(",")
                          if m.strip()) if args.methods else None,
        "n": len(sheet), "population": len(auto),
        "population_all_auto": population,
        "source": args.extracted, "responses": args.responses,
        "population_sha8": hashlib.sha256(
            "".join(sorted("|".join(map(str, ex.vkey(r))) for r in auto))
            .encode()).hexdigest()[:8],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    rel = AD.relative_to(ROOT).as_posix()
    key = "audit_" + AD.name.replace("audit_", "").replace("_sample", "") + "_v1"
    how = ("普查：母體 %d 件全部納入，無抽樣誤差。\n" % len(auto) if args.all
           else "從 %d 件中以固定種子 %d 隨機抽出 %d 件。\n"
                % (len(auto), args.seed, len(sheet)))
    scope = ("母體限定 method ∈ %s（全體自動判定 %d 件中的 %d 件）。\n"
             % (sorted(m.strip() for m in args.methods.split(",") if m.strip()),
                population, len(auto)) if args.methods else
             "母體為全部 %d 件自動判定。\n" % len(auto))
    (AD / "README.txt").write_text(
        "自動萃取盲判稽核\n" + "=" * 40 + "\n\n"
        + scope + how + "\n"
        "目的：估計自動萃取的正確率。人工覆核佇列的判定不能用來估這個數字，\n"
        "因為那些案件全部是萃取器失敗的案件（有偏樣本）。\n\n"
        "判讀方式與人工覆核完全相同，且刻意不讓你看到萃取器的答案：\n"
        "看到萃取器的判定再判讀，就不是獨立判讀了。\n\n"
        "  python src/6_review_html.py --sheet %s/sheet.csv \\\n"
        "      --out %s/audit.html --storage-key %s\n\n"
        "判完匯出 CSV，放回 %s/，再跑：\n"
        "  python src/7_audit_sample.py --score%s\n\n"
        "本目錄的判定**不進計分**，只用來估萃取正確率。絕不可傳給\n"
        "4_score.py --verdicts——那會讓稽核變成自我實現。\n"
        "進度總表見 out/review/INDEX.md。\n"
        % (rel, rel, key, rel,
           "" if rel == "out/review/audit/main_sample" else " --dir " + rel),
        encoding="utf-8")

    print("%s母體 %d 件，納入 %d 件%s"
          % (("普查 " if args.all else "抽樣 "), len(auto), len(sheet),
             "" if args.all else "（種子 %d）" % args.seed))
    print("  %s" % (AD / "sheet.csv"))
    print("  %s（判讀時不要打開）" % (AD / "extractor_hidden.csv"))
    print("\n產生判讀頁：")
    print("  python src/6_review_html.py --sheet %s/sheet.csv"
          " --out %s/audit.html --storage-key %s" % (rel, rel, key))


def score(args):
    hid = {r["case_id"]: r for r in csv.DictReader(
        (AD / "extractor_hidden.csv").open(encoding="utf-8-sig"))}
    verdicts = {}
    for path in sorted(AD.glob("*_*.csv")):
        if path.name in ("extractor_hidden.csv", "sheet.csv"):
            continue
        for r in csv.DictReader(path.open(encoding="utf-8-sig")):
            v = (r.get("verdict") or "").strip().upper()
            if v:
                verdicts[r["case_id"]] = v
    if not verdicts:
        raise SystemExit("在 %s 找不到任何已填的判定 CSV。" % AD)

    # 抽樣之後回應檔若被換過，這份稽核就不是對著現在的資料做的，必須知道。
    resp = load_responses(ROOT / args.responses)
    # 用 ex.vkey 組鍵，與抽樣當時完全一致。舊版在這裡寫死空種子與 default 臂，
    # 主施測剛好對得上，擾動輪則會整份誤報過期。舊的 hidden 檔沒有這兩欄，
    # ex.vkey 會補成空種子／default，與當時的行為相同，故向下相容。
    stale = [cid for cid, h in hid.items()
             if ex.sha8((resp.get(ex.vkey(h)) or {}).get("text")) != h["text_sha8"]]
    if stale:
        print("警告：%d 件的回應內容已與抽樣當時不同，這份稽核已過期，"
              "請重抽。" % len(stale))

    n = agree = 0
    disagree = []
    by_cond = collections.Counter()
    for cid, v in sorted(verdicts.items()):
        h = hid.get(cid)
        if h is None:
            continue
        n += 1
        ok = v == h["auto"]
        agree += ok
        by_cond[(h["condition"], ok)] += 1
        if not ok:
            disagree.append((cid, h["item_id"], h["model"], h["condition"],
                             h["round"], h["auto"], v, h["method"]))
    lo, hi = wilson(agree, n)
    print("盲判稽核：%d 件，自動與人工一致 %d 件" % (n, agree))
    print("自動萃取正確率 %.2f%%（95%% CI %.2f–%.2f%%，Wilson）"
          % (agree / n * 100, lo * 100, hi * 100))
    print("\n依條件（條件 A 是自由格式，風險最高，單獨看它的區間）")
    for c in ("A", "B", "C"):
        y, x = by_cond[(c, True)], by_cond[(c, False)]
        if y + x:
            l2, h2 = wilson(y, y + x)
            print("  %s  %3d/%3d  %.1f%%（95%% CI %.1f–%.1f%%）"
                  % (c, y, y + x, y / (y + x) * 100, l2 * 100, h2 * 100))
    if disagree:
        print("\n不一致 %d 件：" % len(disagree))
        print("  %-6s %-9s %-26s %-3s %-3s %-6s %-7s %s"
              % ("案件", "題號", "模型", "條件", "回合", "自動", "人工", "method"))
        for d in disagree:
            print("  %-6s %-9s %-26s %-3s %-3s %-6s %-7s %s"
                  % (d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7]))


def main():
    ap = argparse.ArgumentParser(description="自動萃取的盲判稽核抽樣")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20260904)
    ap.add_argument("--extracted", default="out/extracted.jsonl")
    ap.add_argument("--responses", default="out/responses.jsonl")
    ap.add_argument("--corpus", default="data/corpus.jsonl",
                    help="題庫；v3 的 115 年用 data/y115/corpus.jsonl，3.8 用 corpus_g38_all_years.jsonl")
    ap.add_argument("--score", action="store_true", help="判完後計算一致率")
    ap.add_argument("--dir", default="out/review/audit/main_sample",
                    help="稽核目錄。做第二份稽核時務必指到新目錄，"
                         "否則會覆寫掉既有的判讀結果")
    ap.add_argument("--methods", default="",
                    help="只抽指定的萃取 method，逗號分隔，例如 "
                         "sole_paren,negative_declaration")
    ap.add_argument("--all", action="store_true",
                    help="普查：納入母體全部案件，不抽樣（搭配 --methods 用）")
    ap.add_argument("--force", action="store_true",
                    help="即使目錄內已有判讀結果也重抽（會覆寫，慎用）")
    args = ap.parse_args()
    global AD
    AD = ROOT / args.dir
    AD.mkdir(parents=True, exist_ok=True)
    (score if args.score else draw)(args)


if __name__ == "__main__":
    main()
