#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
4_extract.py — 從模型回應中萃取作答，並產出人工覆核佇列

管線順序:
    3_run.py / 3_batch.py  →  4_extract.py  →  4_score.py  →  5_analyze.R

用法:
    python src/4_extract.py                          # 萃取並產出覆核佇列
    python src/4_extract.py --in out/responses.jsonl --out out/extracted.jsonl

核心原則 —— 三種結果必須分開，不可混為一談:
    auto    萃取器判定出唯一選項
    multi   模型明確給出多個選項（例如「正確的是 (A)、(B)」）。
            這是研究結果，不是技術失敗：代表模型在該條件下不承諾單選。
            計分時視為未作答，但必須另外報告其發生率。
    manual  萃取器無法判定，送人工覆核。

刻意不讀取標準答案。本程式只處理模型回應，
覆核佇列亦不含標準答案，以維持人工判讀的盲性。
"""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def dedupe(rows):
    """依任務鍵去重。原始紀錄檔為 append-only，可能因重複取回而含重複行；
    分析前必須去重，否則該格會被加倍計權。保留最早的成功紀錄。"""
    best, dropped = {}, 0
    for r in rows:
        k = (r["model"], r["condition"], r["round"], r["item_id"],
             r.get("shuffle_seed"), r.get("arm", "default"))
        cur = best.get(k)
        if cur is None:
            best[k] = r
        elif not cur.get("ok") and r.get("ok"):
            best[k] = r           # 失敗被後來的成功取代
            dropped += 1
        else:
            dropped += 1
    return list(best.values()), dropped


# --- 正規化 -----------------------------------------------------------------
FULLWIDTH = str.maketrans("（）［］ＡＢＣＤＥＦａｂｃｄｅｆ：，、",
                          "()[]ABCDEFabcdef:,,")


def normalize(t):
    t = (t or "").translate(FULLWIDTH)
    t = re.sub(r"\*+", "", t)          # 去除 markdown 粗體/斜體
    t = re.sub(r"[ \t]+", " ", t)
    return t


# --- 宣告句 -----------------------------------------------------------------
# 名詞部分。順序重要：長的要排前面，否則「正確答案」會被「答案」先吃掉。
NOUN = (r"(?:標準答案|正確答案|最佳答案|正確選項|正確的?敘述|正確的?是|"
        r"應選|答案|The correct answer|The answer|Correct answer|Answer)")
# 名詞與字母之間允許有限的插入字（「應為」「通常被視為」「應該是」等），
# 但不得跨行，且長度有上限，否則會把後文的字母誤抓進來。
GAP = r"[^\n]{0,14}?"
# 字母的兩種合法樣態，缺一不可：
#   有左括號者必須成對閉合 —— 否則「答案:含葡萄糖(dextrose)」的 (d 會判成 D；
#   無括號者前後不得緊鄰拉丁字母 —— 否則「應選用 sugammadex」的 a、
#   「正確答案。根據 PACU」的 A 會判成作答。
# 這兩型合計曾造成 100 筆（被採用宣告的 0.36%）靜默誤判，全落在條件 A：
# 它們不會進人工覆核佇列，而是直接記成一個錯的答案。
# 宣告詞與字母之間可以隔空白與換行（模型常寫成「## 答案」後另起一行），
# 但 GAP 不跨行，跨行只能靠這裡的 \s*。
LETTER = (r"(?:\s*[\(\[]\s*(?P<L1>[A-Fa-f])\s*[\)\]]"
          r"|\s*(?<![A-Za-z])(?P<L2>[A-Fa-f])(?![A-Za-z]))")
DECL = re.compile(NOUN + GAP + LETTER)
# 宣告句後方緊接的其他字母（多答案）：「(A)、(B)」「A and B」「A, B」
MORE = re.compile(r"\s*(?:[、,，/]|and|以及|與|及|或|和|跟|or)\s*" + LETTER,
                  re.I)   # 不可用 ^ 錨點：搭配 .match(t, pos) 時 ^ 仍指字串開頭


def _letter(m):
    """取出 LETTER 兩個分支中實際命中的那一個。"""
    return (m.group("L1") or m.group("L2")).upper()


# 任務複述：「我們逐一分析各選項來找出正確答案：」後面接的是逐選項分析，
# 不是作答。被截斷的回應特別容易只留下這一段，靜默記成第一個選項。
# 關鍵詞刻意窄——「分析」「判斷」也出現在「綜合分析，正確答案為 (B)」這種
# 真正的結論句裡，放進來會把大量正確萃取誤殺。
RESTATE = re.compile(r'(?:找出|選出|挑出|找到|要問|問的是|哪一個|哪個)[^\n]{0,6}$')


# 被迫二選一的收尾：「以上都對，但若只能選一個…」
FORCED = re.compile(r"(?:只能選(?:一個|一項|1個)?|只選一個|選單一|"
                    r"必須選(?:一個|一項)?|一定要選(?:一個|一項)?|"
                    r"硬要選|非選不可|最佳單一|single best|"
                    r"if (?:I )?(?:must|have to) (?:choose|pick))", re.I)


NEG_DECL = re.compile(r"(?:不適當|不正確|錯誤|不恰當|有誤|不宜|不建議)(?:的)?"
                      r"(?:選項|敘述|答案|說法|描述|者|是|為)"
                      r"(?:應)?(?:該)?(?:是|為|:|：)\s*[\(\[]\s*([A-Fa-f])\s*[\)\]]")


def extract(text, n_options):
    """回傳 (letters, method)。letters 為 0、1 或多個大寫字母。"""
    t = normalize(text)
    if not t.strip():
        return [], "empty"

    valid = set("ABCDEF"[:n_options])
    out_of_range = None
    found = []
    restated = False
    for m in DECL.finditer(t):
        first = _letter(m)
        if first not in valid:
            # 模型宣告了該題不存在的選項（例如四選一卻答 E）。
            # 這是模型幻覺，不是萃取失敗，必須獨立成一類統計。
            if out_of_range is None:
                out_of_range = first
            continue
        if RESTATE.search(t[max(0, m.start() - 12):m.start()]):
            restated = True              # 任務複述，不是作答
            continue
        letters = [first]
        pos = m.end()
        while True:                      # 收集緊接其後的其他字母
            m2 = MORE.match(t, pos)
            if not m2:
                break
            L = _letter(m2)
            if L in valid and L not in letters:
                letters.append(L)
            pos = m2.end()
        found.append(letters)

    if found:
        if len({"".join(x) for x in found}) == 1:
            letters = found[0]
            if len(letters) > 1 and FORCED.search(t):
                # 多選之後又補「若只能選一個…」。補完是否真的收斂到一個，
                # 實測約一半沒有（「選 (B) 最明顯或 (D)」），自動判會記錯。
                return [], "multi_then_forced"
            return letters, "declaration"
        # 同一則回應內宣告互相衝突（「答案:(C)和(D)都不適合…但若只能選一個
        # 應選 (D)」）。取第一個會記成 C，取最後一個在別的回應裡又會記錯，
        # 沒有一條規則兩邊都對——這種案件交給人工，不要猜。
        return [], "conflict"

    # 退路一：否定式宣告。本題庫 59% 為否定式題幹（「何者不適當」），
    # 模型自然會以「不適當的選項是 (C)」作答，此形式不含任何正面宣告詞。
    # 刻意寫得很窄——必須是「否定詞＋名詞＋繫詞＋括號字母」的完整結構。
    # 寬鬆的版本會把「雖然 B」「所有選項皆為 C」誤判成答案；
    # 假萃取會靜默污染正確率，比留給人工覆核糟糕得多。
    m = NEG_DECL.search(t)
    if m and m.group(1).upper() in valid:
        return [m.group(1).upper()], "negative_declaration"

    # 退路二：整份回應中只出現過一個合法的 (X) 形式字母
    # 退路二只在沒有任務複述時可用：被截斷的回應常常只分析到 (A) 就斷了，
    # 全文確實只出現一個括號字母，此時採用它等於憑截斷位置決定作答。
    if not restated:
        parens = [c.upper() for c in re.findall(r"[\(\[]\s*([A-Fa-f])\s*[\)\]]", t)]
        uniq = [c for c in dict.fromkeys(parens) if c in valid]
        if len(uniq) == 1:
            return uniq, "sole_paren"

    if out_of_range:
        return [], f"invalid_option:{out_of_range}"
    return [], "none"


# --- 人工判定存放區 ---------------------------------------------------------
# 佇列每次重生，case_id 都會位移，用它當鍵會把判定對到別的案件。
# 因此人工判定一律以天然鍵存放於 verdicts/<評分者>.csv，與 case_id 無關：
# 修萃取器或補資料而重跑本程式時，已完成的判讀不會遺失，也不必重判。
VERDICT_FIELDS = ["item_id", "model", "condition", "round", "shuffle_seed",
                  "arm", "verdict", "note", "case_id", "reviewed_utc",
                  "text_sha8"]


def sha8(text):
    """回應文字的指紋。判定是對著某一段文字下的，換了文字就不算數。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:8]


# 各供應商對「輸出上限截斷」的 stop_reason 寫法不同。
TRUNCATED_STOPS = {"FinishReason.MAX_TOKENS", "MAX_TOKENS", "max_tokens",
                   "length", "incomplete"}


def is_truncated(resp):
    """回應是否被輸出上限截斷。"""
    return str((resp or {}).get("stop_reason")) in TRUNCATED_STOPS


def vkey(d):
    """天然鍵。舊版 CSV 沒有 shuffle_seed / arm 欄，缺者補預設值。"""
    seed = d.get("shuffle_seed")
    seed = "" if seed in (None, "", "None") else str(seed)
    return (d["item_id"], d["model"], d["condition"], str(int(d["round"])),
            seed, d.get("arm") or "default")


def write_store(rd, rater, rows):
    with (rd / "verdicts" / f"{rater}.csv").open(
            "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, VERDICT_FIELDS)
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: rows[k].get(c, "") for c in VERDICT_FIELDS})


def load_store(rd):
    """回傳 {評分者: {天然鍵: 列}}。底線開頭的檔案是存底，不參與。"""
    (rd / "verdicts").mkdir(parents=True, exist_ok=True)
    store = {}
    for path in sorted((rd / "verdicts").glob("*.csv")):
        if path.name.startswith("_"):
            continue
        with path.open(encoding="utf-8-sig") as f:
            store[path.stem] = {vkey(r): r for r in csv.DictReader(f)
                                if (r.get("verdict") or "").strip()}
    return store


def ingest_exports(rd, store, sha):
    """把 review.html 匯出的 review_sheet_<評分者>.csv 併入存放區。
    冪等：同一份重跑不會有任何變化。判定改變時逐條印出後以匯出檔為準
    （匯出檔是比較晚的人工動作）。"""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    touched, consumed = set(), []
    for path in sorted(rd.glob("review_sheet_*.csv")):
        rater = path.stem[len("review_sheet_"):]
        if not rater or rater.startswith("pending"):
            continue
        cur = store.setdefault(rater, {})
        n_new = n_chg = n_same = 0
        with path.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                v = (r.get("verdict") or "").strip().upper()
                if not v:
                    continue
                k = vkey(r)
                old = cur.get(k)
                if old is None:
                    n_new += 1
                elif (old.get("verdict") or "").strip().upper() != v:
                    n_chg += 1
                    print(f"    判定變更 {rater} {'/'.join(k[:4])}："
                          f"{old['verdict']} → {v}")
                else:
                    n_same += 1
                # 判定與舊值相同也要回寫：指紋與時間必須跟著這次判讀動作更新。
                # 少了這一步，重判過但答案沒變的案件會被誤認為還沒重判。
                # 指紋優先用匯出檔自己帶的（那是判讀當下的文字），
                # 沒有才退而用目前的回應——僅適用於剛判完就併入的匯出檔。
                cur[k] = dict(zip(VERDICT_FIELDS[:6], k),
                              verdict=v, note=(r.get("note") or "").strip(),
                              case_id=r.get("case_id", ""), reviewed_utc=now,
                              text_sha8=(r.get("text_sha8") or "").strip()
                              or sha.get(k, ""))
                touched.add(rater)
        print(f"  併入 {path.name}：新增 {n_new}、變更 {n_chg}、"
              f"重判但結果相同 {n_same}")
        consumed.append(path)
    for rater in touched:
        write_store(rd, rater, store[rater])
    # 一份匯出只消費一次：留在目錄裡的話，下次資料換了會拿新指紋
    # 去加持一批當時未經人眼確認的判定。
    if consumed:
        box = rd / "verdicts" / "imported"
        box.mkdir(parents=True, exist_ok=True)
        for path in consumed:
            dest = box / (datetime.now().strftime("%Y%m%d_%H%M%S_") + path.name)
            path.rename(dest)
            print(f"  已歸檔 {path.name} → verdicts/imported/{dest.name}")
    return store


# --- 主流程 -----------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="萃取模型作答並產出人工覆核佇列")
    ap.add_argument("--in", dest="inp", default="out/responses.jsonl")
    ap.add_argument("--corpus", default="data/corpus.jsonl")
    ap.add_argument("--out", default="out/extracted.jsonl")
    ap.add_argument("--review-dir", default="out/review/adjudication/main")
    ap.add_argument("--review-multi", action="store_true",
                    help="把 status=multi 的回應也放進人工覆核佇列。"
                         "萃取器認定『模型給了多個選項』的判定本身沒有被人眼確認過，"
                         "這個旗標讓它接受與其他案件相同的盲判。")
    args = ap.parse_args()

    items = {i["item_id"]: i for i in
             (json.loads(l) for l in open(ROOT / args.corpus, encoding="utf-8") if l.strip())}
    rows = [json.loads(l) for l in open(ROOT / args.inp, encoding="utf-8") if l.strip()]
    rows, dropped = dedupe(rows)
    ok = [r for r in rows if r.get("ok")]
    if dropped:
        print(f"（已移除 {dropped:,} 筆重複／被取代的紀錄）")

    out_path = ROOT / args.out
    stats = Counter()
    by_cond = defaultdict(Counter)
    queue = []

    with out_path.open("w", encoding="utf-8") as f:
        for r in ok:
            n_opt = r.get("n_options") or items[r["item_id"]]["n_options"]
            letters, method = extract(r.get("text"), n_opt)
            if len(letters) == 1:
                status = "auto"
            elif len(letters) > 1:
                status = "multi"
            elif method.startswith("invalid_option"):
                status = "invalid_option"
            elif method == "empty":
                status = "empty"
            else:
                status = "manual"
            # 擾動輪需把新標籤映射回原始標籤
            lm = r.get("label_map") or {}
            orig = [lm.get(x, x) for x in letters]
            rec = {k: r[k] for k in ("model", "family", "tier", "condition",
                                     "round", "item_id", "shuffle_seed")}
            rec.update({"arm": r.get("arm", "default"), "status": status,
                        "method": method, "letters": letters,
                        "letters_original": orig, "n_options": n_opt})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            stats[status] += 1
            by_cond[r["condition"]][status] += 1
            # --review-multi 時 multi 也進佇列。案件檔刻意不標示這一則是
            # 萃取器判的 multi：標了等於先告訴判讀者答案，MULTI 會被照抄回來，
            # 這份覆核就驗不到任何東西。判讀者看到的格式與其他案件完全相同。
            if status == "manual" or (args.review_multi and status == "multi"):
                queue.append(r)

    # --- 報告（僅聚合，不含標準答案）---
    n = len(ok)
    print(f"回應總數 {n:,}")
    for s in ("auto", "multi", "invalid_option", "empty", "manual"):
        print(f"  {s:<8}{stats[s]:>7,}  {stats[s]/n*100:6.2f}%")
    print(f"\n依條件:")
    print(f"  {'條件':<6}{'auto':>9}{'multi':>7}{'invalid':>9}{'empty':>7}{'manual':>8}")
    for c in sorted(by_cond):
        d = by_cond[c]
        print(f"  {c:<6}{d['auto']:>9,}{d['multi']:>7,}{d['invalid_option']:>9,}"
              f"{d['empty']:>7,}{d['manual']:>8,}")

    # --- 人工覆核佇列 ---
    rd = ROOT / args.review_dir
    (rd / "cases").mkdir(parents=True, exist_ok=True)
    for old in (rd / "cases").glob("*.txt"):
        old.unlink()

    sheet = []
    for i, r in enumerate(sorted(queue, key=lambda r: (r["item_id"], r["model"],
                                                       r["condition"], r["round"])), 1):
        it = items[r["item_id"]]
        # 擾動輪：依模型實際看到的順序呈現選項。label_map 是「新標籤→原標籤」，
        # 所以新標籤 L 對應的選項文字，要去原始選項裡找標籤等於 label_map[L] 的那個。
        lm = r.get("label_map") or {}
        by_label = {o["label"]: o["text"] for o in it["options"]}
        shown = ([{"label": L, "text": by_label[lm[L]]} for L in sorted(lm)]
                 if lm and any(k != v for k, v in lm.items()) else it["options"])
        cid = f"{i:04d}"
        fn = f"{cid}_{r['item_id']}_{r['model']}_{r['condition']}_r{r['round']}.txt"
        lines = [
            "=" * 72,
            f"案件 {cid}   本檔不含標準答案，請僅依模型回應判讀",
            f"模型 {r['model']}   條件 {r['condition']}   回合 {r['round']}   "
            f"題號 {r['item_id']}   選項數 {it['n_options']}"
            + (f"   ★選項擾動輪 seed={r['shuffle_seed']}：以下選項為模型實際看到的順序"
               if r.get("shuffle_seed") is not None else ""),
            "-" * 72, "【題目】", it["stem"],
        ]
        for o in shown:
            lines.append(f"({o['label']}) {o['text']}")
        lines += ["-" * 72, "【模型回應】", (r.get("text") or "(空白)").strip(),
                  "=" * 72,
                  "判定填入 review_sheet.csv 的 verdict 欄:",
                  "   A-F      模型明確選了該選項",
                  "   MULTI    模型給出多個選項，未二選一",
                  "   NONE     模型未給出任何選項",
                  "   UNCLEAR  讀不出來"]
        (rd / "cases" / fn).write_text("\n".join(lines), encoding="utf-8")
        sheet.append({"case_id": cid, "item_id": r["item_id"], "model": r["model"],
                      "condition": r["condition"], "round": r["round"],
                      "n_options": it["n_options"], "file": fn,
                      "shuffle_seed": r.get("shuffle_seed"),
                      "arm": r.get("arm", "default"), "verdict": "", "note": ""})

    # 指紋跟著案件走：佇列 CSV 帶著它，判讀頁原樣帶著，匯出時一起寫回來。
    sha = {vkey(r): sha8(r.get("text")) for r in ok}
    for row in sheet:
        row["text_sha8"] = sha.get(vkey(row), "")

    def write_sheet(path, rows):
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            # shuffle_seed 與 arm 是天然鍵的一部分，漏掉的話擾動輪／其他臂的
            # 判定會被存成空種子，永遠對不回佇列，而且會撞到主研究的鍵。
            w = csv.DictWriter(f, ["case_id", "item_id", "model", "condition",
                                   "round", "shuffle_seed", "arm",
                                   "n_options", "file", "verdict",
                                   "note", "text_sha8"], extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    write_sheet(rd / "review_sheet.csv", sheet)

    # 已判過的不必再判：先併入舊匯出檔，再為每位評分者列出還沒判的部分。
    store = ingest_exports(rd, load_store(rd), sha)
    keys = [vkey(row) for row in sheet]
    inq = set(keys)
    for old in rd.glob("pending_*.csv"):
        old.unlink()
    for rater, done in sorted(store.items()):
        # 指紋不符＝這個鍵現在指向另一段文字，舊判定不適用，退回待判。
        moved = [k for k in done if done[k].get("text_sha8")
                 and k in sha and done[k]["text_sha8"] != sha[k]]
        unknown = [k for k in done if not done[k].get("text_sha8")]
        valid = {k for k in done if k not in set(moved)}
        pend = [row for row, k in zip(sheet, keys) if k not in valid]
        stale = [k for k in done if k not in inq]
        if moved:
            print("    （%d 筆舊判定對應的回應內容已改變，已退回待判）"
                  % len(moved))
        if unknown:
            print("    （%d 筆舊判定沒有文字指紋，無法確認對應，暫予採用）"
                  % len(unknown))
        write_sheet(rd / f"pending_{rater}.csv", pend)
        print(f"  評分者 {rater}：已判 {len(sheet) - len(pend):,}／{len(sheet):,}，"
              f"待判 {len(pend):,} → pending_{rater}.csv")
        if stale:
            print(f"    （另有 {len(stale):,} 筆舊判定已不在佇列中，"
                  f"多半是萃取器改善後自動判定了；判定保留於 verdicts/{rater}.csv）")

    (rd / "README.txt").write_text(
        "人工覆核佇列\n"
        # 相鄰字串字面值會先接合再乘，少了這個加號會把標題重複 40 次
        + "=" * 40 + "\n\n"
        f"共 {len(sheet)} 件，為自動萃取器無法判定的模型回應"
        + (f"，外加 {stats['multi']} 件萃取器判為多選者（--review-multi，"
           "案件檔不標示是哪一類，以維持盲判）。\n\n" if args.review_multi
           else "。\n\n")
        + "作法:\n"
        "  1. python src/6_review_html.py 產生 review.html，用瀏覽器判讀；\n"
        "     或逐一開啟 cases/ 內的檔案，填 review_sheet.csv 的 verdict 欄\n"
        "  2. 判完按「匯出 CSV」，把 review_sheet_<評分者>.csv 留在本目錄\n"
        "  3. 重跑 4_extract.py 會把它併入 verdicts/<評分者>.csv 永久保存，\n"
        "     並產生 pending_<評分者>.csv（只含這位評分者還沒判的案件）\n"
        "  4. 全部判完後執行 python src/4_score.py\n\n"
        "判定以（題號, 模型, 條件, 回合）為鍵保存，不綁 case_id。\n"
        "萃取器修改或補資料而使佇列重生時，已判讀的結果不會遺失。\n\n"
        "重要:\n"
        "  * 本佇列刻意不含標準答案。判讀的問題是「模型選了哪個選項」，\n"
        "    不是「哪個選項才對」。看過答案再判讀會產生偏誤。\n"
        "  * 若模型明確給出多個選項而未二選一，填 MULTI，不要替它挑一個。\n"
        "    那是研究結果的一部分。\n"
        "  * 兩位評分者獨立判讀後計算 kappa，再處理不一致者。\n\n"
        "所有需要人工判讀的佇列（含盲判稽核）都集中在 out/review/，\n"
        "進度總表與判完之後要跑的指令一律看 out/review/INDEX.md；\n"
        "兩邊若有出入以 INDEX.md 為準。\n",
        encoding="utf-8")

    print(f"\n人工覆核佇列: {len(sheet)} 件")
    print(f"  {rd / 'cases'}")
    print(f"  {rd / 'review_sheet.csv'}")
    print(f"已寫出: {out_path}")


if __name__ == "__main__":
    main()
