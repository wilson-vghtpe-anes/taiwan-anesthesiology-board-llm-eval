#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
0_extract_pdf.py — 從 PDF 試卷擷取題目，產出與 0_extract.py 相同格式的 items.jsonl

用法:
    python src/0_extract_pdf.py --pdf "2024麻專考古題.pdf" --out data --year 113

輸出:
    data/items_113.jsonl          每題一行
    data/images/113_qNNN_k.png    含圖題的圖檔
    data/extract_report_113.txt   自我檢查報告

為什麼不能沿用 0_extract.py:
    docx 版是靠 Word 的清單階層（numId / ilvl）判斷題幹與選項，PDF 沒有這種結構。
    這裡改用文字模式切題：行首的 "N. " 為題幹起點，"(A) "～"(D) " 為選項起點。

    pdftotext 對本檔的中文字型（Identity-H 編碼的標楷體）解不出 Unicode，
    中文會整段消失；PyMuPDF 可正確還原，故本腳本以 PyMuPDF 為準。

    題號採「嚴格遞增」判定：只有當行首數字恰為前一題號 +1 才視為新題，
    否則視為內文。這可避免選項或題幹內的數字（例如「1. 」開頭的條列）被誤判成題號，
    同時也自動排除封面注意事項的 1./2./3.。

圖片歸屬:
    將「題號起點」與「圖片」依 (頁碼, y 座標) 排成單一事件流，
    每張圖歸給在它之前最近出現的題號。跨頁的圖也能正確歸位。
"""

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    sys.exit("需要 PyMuPDF：pip install pymupdf")

# 113 年試卷混有四選一與五選一（18 題為五選一），故標籤不可寫死為 A-D。
# 早期版本把選項樣式寫成 [A-D]，導致所有 (E) 選項被當成 D 選項的續行文字
# 靜默併吞，而「每題恰 4 個選項」的檢查反而讓這個錯誤看起來像通過。
OPTION_LABELS = ["A", "B", "C", "D", "E", "F"]

RE_QNUM = re.compile(r"^\s*(\d{1,3})\.\s")
RE_OPTION = re.compile(r"^\s*\(([A-F])\)\s*")
RE_PAGE_NUM = re.compile(r"^\s*\d{1,3}\s*$")
# 頁首只在少數頁面出現，且必為整行。務必整行錨定：早期版本用
# 「注意事項」做關鍵字比對，結果把第 10 題的題幹（「…麻醉相關注意事項…」）
# 整行刪掉，導致其後 91 題全被吞進第 9 題。
RE_HEADER = re.compile(r"^\s*\d*\s*年?麻醉專科醫師[^\n]{0,10}試題\s*$")

# 自動預判（與 docx 版一致，欄位皆以 auto_ 前綴標示為待人工確認）
RE_NEGATIVE = re.compile(r"錯誤|為非|不正確|不恰當|不適當|何者非|最不")
RE_VIGNETTE = re.compile(r"\d+\s*歲|一位|一名|病患|患者|先生|女士|小姐|男性|女性")
RE_NUMERIC = re.compile(
    r"\d+\s*(mg|mcg|µg|ug|mL|ml|L|kg|cm|%|mmHg|mEq|mmol|g/dL|mL/kg|分鐘|小時|週|wk)"
)


def clean_lines(page_text):
    """
    去掉頁碼與頁首，回傳剩餘行。

    頁碼只在頁面「開頭」移除。純數字行若出現在內文中可能是題目的一部分
    （例如選項本身就是一個數值），全頁一律刪除會誤傷。
    頁首則以整行錨定的樣式比對，不做關鍵字包含判斷。
    """
    lines = page_text.split("\n")
    start = 0
    while start < len(lines) and (not lines[start].strip()
                                  or RE_PAGE_NUM.match(lines[start])):
        start += 1
    return [l for l in lines[start:] if not RE_HEADER.match(l)]


def collect_events(doc, skip_pages=1):
    """
    掃描全文件，回傳依閱讀順序排列的事件流：
        ("q", 題號, 該行文字) / ("img", xref, bbox)
    題號採嚴格遞增判定。
    """
    events = []
    expected = 1
    for pno in range(skip_pages, doc.page_count):
        page = doc[pno]
        # 文字區塊帶座標，用來與圖片交錯排序
        blocks = page.get_text("blocks")  # (x0, y0, x1, y1, text, block_no, block_type)
        text_events = []
        for x0, y0, x1, y1, text, *_ in blocks:
            for line in clean_lines(text):
                m = RE_QNUM.match(line)
                if m and int(m.group(1)) == expected:
                    text_events.append((y0, "q", expected, line))
                    expected += 1
        img_events = []
        for info in page.get_image_info(xrefs=True):
            bbox = info.get("bbox")
            img_events.append((bbox[1], "img", info.get("xref"), bbox))

        for ev in sorted(text_events + img_events, key=lambda e: e[0]):
            events.append((pno, ev[0], ev[1], ev[2], ev[3] if len(ev) > 3 else None))
    return events


def extract_text_stream(doc, skip_pages=1):
    """把全文件（去頁碼頁首後）串成一個行清單，供切題使用。"""
    lines = []
    for pno in range(skip_pages, doc.page_count):
        lines.extend(clean_lines(doc[pno].get_text()))
    return lines


def join_wrapped(chunks):
    """
    PDF 會在版面寬度處斷行，需接回原句。
    保留前一行的結尾空白（英文單字之間的空格靠它），只去掉續行的前導空白。
    """
    buf = ""
    for i, c in enumerate(chunks):
        buf += c if i == 0 else c.lstrip()
    return re.sub(r"[ \t]+", " ", buf).strip()


def parse_questions(lines):
    """依題號與選項標記切出題幹與選項。"""
    questions = []
    cur = None
    bucket = None  # 目前正在累積的文字塊（題幹或某個選項）
    expected = 1

    def flush():
        nonlocal bucket
        if cur is None or bucket is None:
            return
        text = join_wrapped(bucket["chunks"])
        if bucket["kind"] == "stem":
            cur["stem"] = text
        else:
            cur["options"].append({"label": bucket["label"], "text": text})
        bucket = None

    for line in lines:
        m_q = RE_QNUM.match(line)
        if m_q and int(m_q.group(1)) == expected:
            flush()
            cur = {"number": expected, "stem": "", "options": []}
            questions.append(cur)
            bucket = {"kind": "stem", "label": None,
                      "chunks": [line[m_q.end():]]}
            expected += 1
            continue

        if cur is None:
            continue  # 封面等題號之前的內容

        m_o = RE_OPTION.match(line)
        if m_o:
            flush()
            bucket = {"kind": "option", "label": m_o.group(1),
                      "chunks": [line[m_o.end():]]}
            continue

        if bucket is not None and line.strip():
            bucket["chunks"].append(line)

    flush()
    return questions


def assign_images(doc, questions, year, out_dir, skip_pages=1):
    """把圖片存檔並依事件流歸給對應題號。"""
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    by_number = {q["number"]: q for q in questions}
    for q in questions:
        q["image_paths"] = []

    current = None
    counters = {}
    for pno, _y, kind, a, b in collect_events(doc, skip_pages):
        if kind == "q":
            current = a
        elif kind == "img" and current is not None:
            xref = a
            try:
                pix = fitz.Pixmap(doc, xref)
                if pix.n - pix.alpha >= 4:  # CMYK -> RGB
                    pix = fitz.Pixmap(fitz.csRGB, pix)
                counters[current] = counters.get(current, 0) + 1
                fname = f"{year}_q{current:03d}_{counters[current]}.png"
                pix.save(str(img_dir / fname))
                by_number[current]["image_paths"].append(f"images/{fname}")
            except Exception as exc:  # 圖片解不開時記錄而非中斷
                print(f"  警告: 第 {current} 題的圖片 xref={xref} 無法輸出 ({exc})")

    attach_option_images(questions)
    return questions


def attach_option_images(questions):
    """
    處理「選項本身就是圖」的題型（113 年第 37 題即為四段 CVP 波形）。

    判定規則刻意保守：只有當該題「文字為空的選項數」恰等於「該題的圖片數」時，
    才依閱讀順序把圖片逐一掛到那些空選項上。理由是空文字選項必須由圖片承載語意，
    這比用座標去猜「圖屬於哪個選項」可靠——版面上圖片與選項標籤的 y 範圍會重疊，
    幾何比對在相鄰題目之間會誤判。

    不符合此規則的圖片維持題目層級（放在題幹之前），與 114 年的處理方式一致。
    """
    for q in questions:
        for o in q["options"]:
            o.setdefault("image_path", None)

        empties = [o for o in q["options"] if not o["text"].strip()]
        if empties and len(empties) == len(q["image_paths"]):
            for opt, path in zip(empties, q["image_paths"]):
                opt["image_path"] = path
            q["option_images"] = True
            q["image_paths"] = []
        else:
            q["option_images"] = False
    return questions


def build_items(questions, year):
    items = []
    for q in questions:
        stem = q["stem"]
        items.append({
            "item_id": f"{year}-{q['number']:03d}",
            "exam_year": year,
            "number": q["number"],
            "stem": stem,
            "options": q["options"],
            "n_options": len(q["options"]),
            "has_image": bool(q["image_paths"]) or q.get("option_images", False),
            "image_paths": q["image_paths"],
            "option_images": q.get("option_images", False),
            "auto_negative": bool(RE_NEGATIVE.search(stem)),
            "auto_vignette": bool(RE_VIGNETTE.search(stem)),
            "auto_numeric": bool(RE_NUMERIC.search(stem)),
            "auto_stem_len": len(stem),
            "gold": None,
            "cog_type": None,
            "domain": None,
            "disputed": False,
        })
    return items


def report(items):
    from collections import Counter
    lines = [f"題數                : {len(items)}"]

    sizes = Counter(it["n_options"] for it in items)
    lines.append(f"每題選項數分布      : {dict(sorted(sizes.items()))}")
    five = [it["item_id"] for it in items if it["n_options"] == 5]
    lines.append(f"五選一題目          : {len(five)} -> {five}")

    bad = [it for it in items if it["n_options"] not in (4, 5)]
    lines.append(f"選項數不是 4 或 5   : {len(bad)}")
    for it in bad:
        lines.append(f"    {it['item_id']} (n={it['n_options']}) "
                     f"標籤={[o['label'] for o in it['options']]} {it['stem'][:50]}")

    mislabeled = [it for it in items
                  if [o["label"] for o in it["options"]]
                  != OPTION_LABELS[:it["n_options"]]]
    lines.append(f"選項標籤非連續 A,B,C…: {len(mislabeled)}")
    for it in mislabeled:
        lines.append(f"    {it['item_id']} {[o['label'] for o in it['options']]}")

    empty = [it for it in items if not it["stem"].strip()]
    lines.append(f"題幹為空            : {len(empty)}  {[i['item_id'] for i in empty]}")
    short = [(it, o) for it in items for o in it["options"]
             if len(o["text"].strip()) < 3 and not o.get("image_path")]
    lines.append(f"選項文字過短(<3字)且無圖: {len(short)}")
    for it, o in short:
        lines.append(f"    {it['item_id']} ({o['label']}) {o['text']!r}")

    opt_img = [it for it in items if it.get("option_images")]
    lines.append(f"選項本身為圖片的題目: {len(opt_img)} -> {[i['item_id'] for i in opt_img]}")

    orphan = [it for it in items if any(
        not o["text"].strip() and not o.get("image_path") for o in it["options"])]
    lines.append(f"空選項且無圖（需人工處理）: {len(orphan)} -> {[i['item_id'] for i in orphan]}")

    imgs = [it for it in items if it["has_image"]]
    lines.append(f"含圖題              : {len(imgs)} -> "
                 f"{[(i['item_id'], len(i['image_paths'])) for i in imgs]}")
    lines.append("")
    lines.append("--- 自動預判分布（待人工確認）---")
    lines.append(f"否定式題幹 auto_negative : {sum(it['auto_negative'] for it in items)}")
    lines.append(f"情境題     auto_vignette : {sum(it['auto_vignette'] for it in items)}")
    lines.append(f"含數值單位 auto_numeric  : {sum(it['auto_numeric'] for it in items)}")
    lines.append(f"題幹 >= 80 字            : {sum(it['auto_stem_len'] >= 80 for it in items)}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="從 PDF 試卷擷取題目為 items.jsonl")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", default="data")
    ap.add_argument("--year", default="113")
    ap.add_argument("--skip-pages", type=int, default=1,
                    help="略過開頭幾頁（封面／注意事項頁，其編號會被誤判為題號）")
    args = ap.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.exists():
        sys.exit(f"找不到檔案: {pdf_path}")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_path)
    questions = parse_questions(extract_text_stream(doc, args.skip_pages))
    questions = assign_images(doc, questions, args.year, out_dir, args.skip_pages)
    items = build_items(questions, args.year)

    items_path = out_dir / f"items_{args.year}.jsonl"
    with items_path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    txt = report(items)
    (out_dir / f"extract_report_{args.year}.txt").write_text(txt, encoding="utf-8")
    print(txt)
    print(f"\n已寫出: {items_path}")


if __name__ == "__main__":
    main()
