#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""9_classify_ingest.py — 認知層次分類的併檔、分歧比對與寫回（五位評分者）。

管線順序:
    8_classify_html.py  →（五位評分者各自用瀏覽器判讀、匯出）
      → 9_classify_ingest.py ingest      併入存放區
      → 5_analyze.R 第 7d 節             Fleiss' κ、Gwet AC1、Krippendorff α、兩兩 κ
      → 9_classify_ingest.py diff        列出非全體一致的題目（含票數）
      → 9_classify_ingest.py consensus   多數決產生分析用資料集
      → 9_classify_ingest.py apply       寫回 data/corpus.jsonl 的 cog_type

用法:
    python src/9_classify_ingest.py status
    python src/9_classify_ingest.py ingest
    python src/9_classify_ingest.py diff
    python src/9_classify_ingest.py consensus
    python src/9_classify_ingest.py apply
    # 評分者人數預設 5，可用 --raters N 覆寫（放在子指令之前）

存放區與 4_extract.py 的 verdicts/ **不同層級**，兩者不可混用：
那邊以「回應」為鍵（題×模型×條件×回合×種子），共 25,920 列；
這邊以「題目」為鍵，192 列。故本檔自帶一套 store，不 import 4_extract.py。

    out/classify/verdicts/<評分者>.csv   每位評分者一檔，欄位同匯出格式
    out/classify/verdicts/imported/      已併入的原始匯出檔（帶時戳歸檔）
    out/classify/splits.csv              非全體一致的題目與各人判定（補充表用）
    out/classify/consensus.csv           多數決後的分析用資料集

**裁決規則（2026-09-13 改為五位評分者時定案）**：五人獨立判讀、**多數決**，
不開共識會議。理由：
  1. 二分類 × 奇數評分者，多數決不會平手，規則可以在看資料前完全寫死。
  2. 五人的會議容易被資深者或最堅持的人主導，結果反映的是討論動態而非題目本身；
     多數決讓每位評分者的權重相同，且可完全重現。
  3. 3:2 的題目不靠會議硬壓成一致，而是在 consensus.csv 標為 weak，
     由 5_analyze.R §9e 做「剔除 3:2 題」的敏感度分析，把不確定性留在明處。

apply 在 consensus.csv 不存在時一律拒絕執行；consensus 在任何一題判讀人數
不足時也拒絕執行——缺一人會讓該題可能平手，且各題分母不一。
"""
import argparse
import csv
import json
import shutil
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CDIR = ROOT / "out" / "classify"
LEVELS = ("recall", "non_recall")
EXPECTED_RATERS = 5

# 匯出格式，與 8_classify_html.py 的 HEAD 逐字相同。改動要兩邊一起改。
FIELDS = ["item_id", "exam_year", "number", "display_order", "cog_level",
          "flag", "note", "saw_answer", "rater", "seed"]


def read_csv(path):
    """匯出檔是 UTF-8-BOM + CRLF（見 8_classify_html.py 的 Blob），一律 utf-8-sig。"""
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in fields})


def load_order():
    """呈現順序存證。ingest 用它驗證評分者用的是同一份頁面。"""
    path = CDIR / "display_order.csv"
    if not path.exists():
        sys.exit(f"找不到 {path.relative_to(ROOT)}，請先跑 python src/8_classify_html.py")
    return {r["item_id"]: r for r in read_csv(path)}


def load_corpus():
    path = ROOT / "data" / "corpus.jsonl"
    return [json.loads(l) for l in path.open(encoding="utf-8") if l.strip()]


def load_store():
    """回傳 {評分者: {item_id: 列}}。底線開頭的檔案是存底，不參與。"""
    (CDIR / "verdicts").mkdir(parents=True, exist_ok=True)
    store = {}
    for path in sorted((CDIR / "verdicts").glob("*.csv")):
        if path.name.startswith("_"):
            continue
        store[path.stem] = {r["item_id"]: r for r in read_csv(path)
                            if (r.get("cog_level") or "").strip()}
    return store


def write_store(rater, rows):
    """依 display_order 排序寫出，讓各評分者的檔案逐列對齊、好目視比對。"""
    ordered = sorted(rows.values(),
                     key=lambda r: int(r.get("display_order") or 0))
    write_csv(CDIR / "verdicts" / f"{rater}.csv", FIELDS, ordered)


def need_all(store, n, what):
    """diff / consensus 需要全部評分者到齊。

    人數不足不是錯誤，是還沒輪到（exit 0）。人數**超過**預定則是錯誤：
    最常見的原因是同一人換了名字寫法（「R1」與「r1」、「王」與「王醫師」），
    被當成兩位評分者，多數決的票數會因此失真。
    """
    if len(store) > n:
        print(f"存放區有 {len(store)} 位評分者，超過預定的 {n} 位：{sorted(store)}")
        print("常見原因是同一人用了兩種名字寫法。請確認後把多餘的檔案改成底線開頭"
              "（例如 _dup_R1.csv）使其不參與，或以 --raters 指定實際人數。")
        sys.exit(1)
    if len(store) < n:
        print(f"目前只有 {len(store)}/{n} 位評分者的判讀，{what} 需要全員到齊。")
        print("協定：五位獨立判讀 → 多數決（HANDOFF §17）。")
        print("其餘評分者判完後把 classify_<代號>.csv 放進 out/classify/ 再跑 ingest。")
        sys.exit(0)
    return sorted(store)


def tally(store, raters, item_id):
    """回傳 (各人判定 dict, Counter)。未判者不列入。"""
    got = {r: store[r][item_id]["cog_level"] for r in raters if item_id in store[r]}
    return got, Counter(got.values())


def strength(n_major, n_raters):
    """全體一致 unanimous／多數差距最小 weak（五人時為 3:2）／其餘 strong（4:1）。"""
    if n_major == n_raters:
        return "unanimous"
    if n_major == n_raters // 2 + 1:
        return "weak"
    return "strong"


# --- ingest -----------------------------------------------------------------
def cmd_ingest(args):
    order = load_order()
    store = load_store()
    exports = sorted(CDIR.glob("classify_*.csv"))
    if not exports:
        print(f"{CDIR.relative_to(ROOT)} 下沒有 classify_*.csv，無事可做。")
        print("評分者判完後按頁面上的「匯出 CSV」，把檔案放進該目錄。")
        return

    touched, consumed, problems = set(), [], []
    for path in exports:
        rows = read_csv(path)
        # 評分者名字以檔內 rater 欄為準；該欄為空才退回檔名。
        named = {(r.get("rater") or "").strip() for r in rows} - {""}
        if len(named) > 1:
            problems.append(f"{path.name}：檔內有多個 rater 值 {sorted(named)}")
            continue
        rater = (named.pop() if named else path.stem[len("classify_"):]).strip()
        if not rater:
            problems.append(f"{path.name}：沒有評分者名字（rater 欄空白且檔名無法判斷）")
            continue

        # 種子與呈現順序必須與 display_order.csv 相符。不符代表這位評分者
        # 拿到的是另一份頁面，順序不同會破壞「疲勞平均分攤」的設計。
        bad = []
        for r in rows:
            ref = order.get(r["item_id"])
            if ref is None:
                bad.append(f"{r['item_id']}：不在 display_order.csv 內")
            elif (r.get("seed") or "").strip() != ref["seed"]:
                bad.append(f"{r['item_id']}：seed {r.get('seed')!r} ≠ {ref['seed']!r}")
            elif (r.get("display_order") or "").strip() != ref["display_order"]:
                bad.append(f"{r['item_id']}：display_order {r.get('display_order')!r}"
                           f" ≠ {ref['display_order']!r}")
        if bad:
            problems.append(f"{path.name}：呈現順序與存證不符（{len(bad)} 題）\n      "
                            + "\n      ".join(bad[:5])
                            + (f"\n      …另外 {len(bad) - 5} 題" if len(bad) > 5 else ""))
            continue

        cur = store.get(rater, {})
        valid, changes = [], []
        n_new = n_same = n_blank = 0
        for r in rows:
            lvl = (r.get("cog_level") or "").strip()
            if not lvl:
                n_blank += 1
                continue
            if lvl not in LEVELS:
                problems.append(f"{path.name} {r['item_id']}："
                                f"cog_level {lvl!r} 不在 {LEVELS}")
                continue
            old = cur.get(r["item_id"])
            if old is None:
                n_new += 1
            elif (old.get("cog_level") or "").strip() != lvl:
                changes.append((r["item_id"], old["cog_level"], lvl))
            else:
                n_same += 1
            valid.append(r)

        # 五個人裡兩人撞名（或兩人都填了同一個代號）時，第二份會悄悄蓋掉第一份，
        # 只留下「判定變更」的訊息。同一人回頭改判通常是零星幾題；大量變更幾乎
        # 一定是撞名，寧可擋下來讓人確認。
        overlap = len(changes) + n_same
        if (overlap and len(changes) > max(10, 0.2 * overlap)
                and not args.allow_overwrite):
            problems.append(
                f"{path.name}：評分者「{rater}」已在存放區，這份檔案改判了 "
                f"{len(changes)}/{overlap} 題。\n      大量改判通常代表兩位評分者用了"
                "同一個名字／代號。確認是同一人改判後，加 --allow-overwrite 重跑。")
            continue

        for item_id, old_lvl, new_lvl in changes:
            print(f"    判定變更 {rater} {item_id}：{old_lvl} → {new_lvl}")
        for r in valid:
            new_row = {c: (r.get(c) or "").strip() for c in FIELDS}
            new_row["rater"] = rater
            cur[r["item_id"]] = new_row
        if valid:
            store[rater] = cur
            touched.add(rater)
        print(f"  併入 {path.name}（評分者 {rater}）："
              f"新增 {n_new}、變更 {len(changes)}、重判但結果相同 {n_same}、未判 {n_blank}")
        # 一題都沒判的匯出檔是「進度檔」，評分者可能還在用同一份接續。
        # 歸檔它等於把人家的檔案搬走，而且併入了零筆資料——不值得。
        if valid:
            consumed.append(path)
        else:
            print(f"    （未判任何題，保留原檔不歸檔）")

    if problems:
        print("\n以下問題未處理，相關檔案一律不併入：")
        for p in problems:
            print("  ✗ " + p)
        sys.exit("中止。修正後重跑。")

    for rater in touched:
        write_store(rater, store[rater])
    # 一份匯出只消費一次。留在目錄裡下次會被重複併入，看不出哪一次是人眼判的。
    if consumed:
        box = CDIR / "verdicts" / "imported"
        box.mkdir(parents=True, exist_ok=True)
        for path in consumed:
            dest = box / (datetime.now().strftime("%Y%m%d_%H%M%S_") + path.name)
            path.rename(dest)
            print(f"  已歸檔 {path.name} → verdicts/imported/{dest.name}")
    cmd_status(args)


# --- status -----------------------------------------------------------------
def cmd_status(args):
    order = load_order()
    store = load_store()
    total = len(order)
    print(f"\n題庫 {total} 題，預定評分者 {args.raters} 位，"
          f"存放區 {CDIR.relative_to(ROOT)}/verdicts/")
    if not store:
        print("  尚無任何評分者的判讀。")
        return
    for rater in sorted(store):
        rows = store[rater]
        n_recall = sum(1 for r in rows.values() if r["cog_level"] == "recall")
        n_non = sum(1 for r in rows.values() if r["cog_level"] == "non_recall")
        saw = sum(1 for r in rows.values()
                  if r.get("saw_answer", "").strip().lower() in ("1", "true", "yes"))
        flag = sum(1 for r in rows.values()
                   if r.get("flag", "").strip() not in ("", "0"))
        print(f"  {rater:12s} 已判 {len(rows):3d}/{total}"
              f"   recall {n_recall:3d}  non_recall {n_non:3d}"
              f"   看過答案 {saw:3d}  存疑 {flag:3d}")
    print(f"\n  評分者 {len(store)}/{args.raters} 位"
          + ("（超過預定人數，請檢查是否有人用了兩種名字寫法）"
             if len(store) > args.raters else ""))

    raters = sorted(store)
    if len(raters) < 2:
        return
    complete = [i for i in order if all(i in store[r] for r in raters)]
    print(f"  {len(raters)} 位皆已判 {len(complete)} 題")
    if not complete:
        return
    dist = Counter()
    for i in complete:
        _, c = tally(store, raters, i)
        dist[(c["recall"], c["non_recall"])] += 1
    print("  票數分佈（recall:non_recall）：")
    for (a, b), k in sorted(dist.items(), reverse=True):
        print(f"    {a}:{b}  {k:3d} 題（{100 * k / len(complete):.1f}%）")
    if len(raters) % 2 == 0:
        print("  注意：目前評分者人數為偶數，多數決可能平手；到齊後才可跑 consensus。")
    print("  一致性係數（Fleiss' κ、Gwet AC1、Krippendorff α、兩兩 Cohen κ）"
          "由 5_analyze.R 第 7d 節計算。")


# --- diff -------------------------------------------------------------------
def cmd_diff(args):
    """列出非全體一致的題目。只是呈現，不改變多數決的結果。"""
    order = load_order()
    store = load_store()
    raters = need_all(store, args.raters, "diff")
    complete = sorted((i for i in order if all(i in store[r] for r in raters)),
                      key=lambda i: int(order[i]["display_order"]))
    lacking = len(order) - len(complete)
    if lacking:
        print(f"注意：有 {lacking} 題尚未 {len(raters)} 位都判完，本表只列共同判讀的題目。\n")
    if not complete:
        sys.exit("全體評分者沒有共同判讀的題目。")

    fields = (["item_id", "exam_year", "number", "display_order",
               "n_recall", "n_non_recall", "majority", "strength"]
              + [f"level_{r}" for r in raters] + ["notes"])
    rows = []
    for i in complete:
        got, c = tally(store, raters, i)
        if len(c) == 1:
            continue
        major, n_major = c.most_common(1)[0]
        notes = " | ".join(f"{r}: {store[r][i].get('note', '').strip()}"
                           for r in raters if store[r][i].get("note", "").strip())
        row = {"item_id": i, "exam_year": order[i].get("exam_year", ""),
               "number": order[i].get("number", ""),
               "display_order": order[i]["display_order"],
               "n_recall": c["recall"], "n_non_recall": c["non_recall"],
               "majority": major, "strength": strength(n_major, len(raters)),
               "notes": notes}
        row.update({f"level_{r}": got[r] for r in raters})
        rows.append(row)

    path = CDIR / "splits.csv"
    write_csv(path, fields, rows)
    n_weak = sum(1 for r in rows if r["strength"] == "weak")
    print(f"共同判讀 {len(complete)} 題，非全體一致 {len(rows)} 題"
          f"（{100 * len(rows) / len(complete):.1f}%），其中最小多數（weak）{n_weak} 題")
    for r in rows:
        print(f"  {r['item_id']}  recall {r['n_recall']} : non_recall {r['n_non_recall']}"
              f"  → {r['majority']}（{r['strength']}）")
    print(f"\n已寫出 {path.relative_to(ROOT)}")
    print("本表供論文補充表與事後檢討判定準則之用，**不據此改判**；")
    print("最終類別一律由多數決決定（consensus），weak 題由 5_analyze.R §9e 做敏感度分析。")


# --- consensus --------------------------------------------------------------
CONS_FIELDS = ["item_id", "exam_year", "number", "cog_level",
               "n_raters", "n_recall", "n_non_recall", "strength", "raters"]


def cmd_consensus(args):
    order = load_order()
    store = load_store()
    raters = need_all(store, args.raters, "consensus")
    if len(raters) % 2 == 0:
        sys.exit(f"評分者 {len(raters)} 位為偶數，二分類多數決可能平手。"
                 "協定為奇數位評分者，請確認人數。")

    lacking = [i for i in order if not all(i in store[r] for r in raters)]
    if lacking:
        print(f"有 {len(lacking)} 題不是 {len(raters)} 位都判過：")
        for i in lacking[:20]:
            who = [r for r in raters if i not in store[r]]
            print(f"  {i}  未判：{', '.join(who)}")
        sys.exit("中止。多數決要求每題都由全體評分者判過，否則各題票數不一、可能平手。")

    rows = []
    for i in sorted(order, key=lambda i: int(order[i]["display_order"])):
        _, c = tally(store, raters, i)
        major, n_major = c.most_common(1)[0]
        rows.append({"item_id": i, "exam_year": order[i].get("exam_year", ""),
                     "number": order[i].get("number", ""), "cog_level": major,
                     "n_raters": len(raters), "n_recall": c["recall"],
                     "n_non_recall": c["non_recall"],
                     "strength": strength(n_major, len(raters)),
                     "raters": "+".join(raters)})

    write_csv(CDIR / "consensus.csv", CONS_FIELDS, rows)
    s = Counter(r["strength"] for r in rows)
    n_recall = sum(1 for r in rows if r["cog_level"] == "recall")
    print(f"已寫出 out/classify/consensus.csv：{len(rows)} 題（{len(raters)} 位多數決）")
    print(f"  recall {n_recall}、non_recall {len(rows) - n_recall}")
    print(f"  全體一致 {s['unanimous']}、strong {s['strong']}、weak {s['weak']}")
    print("下一步：python src/9_classify_ingest.py apply")


# --- apply ------------------------------------------------------------------
def cmd_apply(args):
    cpath = CDIR / "consensus.csv"
    if not cpath.exists():
        print("找不到 out/classify/consensus.csv。")
        print("本指令不接受未經多數決的個人判讀。")
        print("流程：ingest → 5_analyze.R（§7d 一致性）→ consensus → apply")
        sys.exit(1)

    cons = {r["item_id"]: r["cog_level"] for r in read_csv(cpath)}
    bad = {i: v for i, v in cons.items() if v not in LEVELS}
    if bad:
        sys.exit(f"consensus.csv 有不合法的 cog_level：{list(bad.items())[:5]}")

    items = load_corpus()
    missing = [i["item_id"] for i in items if i["item_id"] not in cons]
    if missing:
        print(f"corpus.jsonl 有 {len(missing)} 題不在 consensus.csv 內：{missing[:10]}")
        sys.exit("中止。分析用資料集必須涵蓋全部題目，缺題會讓子群分母悄悄變動。")
    extra = sorted(set(cons) - {i["item_id"] for i in items})
    if extra:
        sys.exit(f"consensus.csv 有 corpus 沒有的題目：{extra[:10]}")

    src = ROOT / "data" / "corpus.jsonl"
    backup = ROOT / "out" / "archive" / f"corpus_precog_{datetime.now():%Y%m%d}.jsonl"
    backup.parent.mkdir(parents=True, exist_ok=True)
    if not backup.exists():
        shutil.copy2(src, backup)
        print(f"  已備份 {src.relative_to(ROOT)} → {backup.relative_to(ROOT)}")

    changed = 0
    for it in items:
        new = cons[it["item_id"]]
        if it.get("cog_type") != new:
            changed += 1
        it["cog_type"] = new
    with src.open("w", encoding="utf-8", newline="\n") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    n_recall = sum(1 for it in items if it["cog_type"] == "recall")
    print(f"已寫回 {src.relative_to(ROOT)}：{len(items)} 題，異動 {changed} 題")
    print(f"  recall {n_recall}、non_recall {len(items) - n_recall}")
    print("下一步：重跑 5_analyze.R，第 9 節會出現 cog_level 的子群分析。")


def main():
    ap = argparse.ArgumentParser(description="認知層次分類的併檔與寫回")
    ap.add_argument("--raters", type=int, default=EXPECTED_RATERS,
                    help=f"預定評分者人數（預設 {EXPECTED_RATERS}）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, help_ in [
            ("ingest", cmd_ingest, "把 classify_*.csv 併入存放區"),
            ("status", cmd_status, "印各評分者的進度與票數分佈"),
            ("diff", cmd_diff, "列出非全體一致的題目（splits.csv）"),
            ("consensus", cmd_consensus, "多數決產生分析用資料集"),
            ("apply", cmd_apply, "把 consensus.csv 寫回 corpus.jsonl 的 cog_type")]:
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        if name == "ingest":
            p.add_argument("--allow-overwrite", action="store_true",
                           help="允許同名評分者大量改判（確認是同一人時才用）")
    args = ap.parse_args()
    if not hasattr(args, "allow_overwrite"):
        args.allow_overwrite = False
    args.fn(args)


if __name__ == "__main__":
    main()
