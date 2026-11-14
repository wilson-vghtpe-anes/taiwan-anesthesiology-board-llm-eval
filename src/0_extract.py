#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
0_extract.py — 從 Word 試卷擷取題目，產出 items.jsonl

用法:
    python src/0_extract.py --docx "data/2025麻專考古題.docx" --out data --year 114
    python src/0_extract.py --docx "麻專考古題/2026麻專考古題.docx" --out data --year 115 --stem-numid 4 --img-year-prefix

輸出:
    data/items_114.jsonl        每題一行的結構化題庫（全研究唯一資料來源）
    data/images/qNNN_k.png  含圖題的圖檔
    data/extract_report.txt 擷取結果自我檢查報告

設計說明:
    原卷以 Word 自動編號排版，題號為 "1." (decimal)、選項為 "(A)" (upperLetter)，
    純文字擷取會遺失這些標籤，故於此處依文件階層還原。

    判定規則：段落若屬主清單 (numId=1) 且階層為 0，視為「題幹」；
    其後直到下一個題幹為止的所有非空段落，一律視為該題的「選項」。
    此規則可正確處理少數作者另起新清單編號的段落（numId 2/3/5/7）。
    主清單的 numId 依檔案而異（114 年為 1、115 年為 4），以 --stem-numid 指定。

    自動標記的欄位一律以 auto_ 為前綴，屬「待人工確認」性質，
    不得直接用於論文分析。cog_type / domain / gold 保留空值，由人工填入。
"""

import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
V = "{urn:schemas-microsoft-com:vml}"

OPTION_LABELS = ["A", "B", "C", "D", "E", "F"]

# 少數選項在原檔中是手打 "(C) " 而非使用 Word 自動編號。還原標籤時會造成重複，
# 故予以移除；為求保守，僅在手打標籤與該位置應有的標籤一致時才移除。
RE_MANUAL_LABEL = re.compile(r"^\s*[\(（]?\s*([A-Da-d])\s*[\)）\.、]\s*")


def strip_manual_label(text, expected_label):
    m = RE_MANUAL_LABEL.match(text)
    if m and m.group(1).upper() == expected_label:
        return text[m.end():].strip()
    return text

# 否定式題幹（反向題）用語
RE_NEGATIVE = re.compile(r"錯誤|為非|不正確|不恰當|不適當|何者非|最不")
# 含病人描述的情境／案例題
RE_VIGNETTE = re.compile(r"\d+\s*歲|一位|一名|病患|患者|先生|女士|小姐|男性|女性")
# 可能含計算的題幹（數值＋單位）
RE_NUMERIC = re.compile(
    r"\d+\s*(mg|mcg|µg|ug|mL|ml|L|kg|cm|%|mmHg|mEq|mmol|g/dL|mL/kg|分鐘|小時|週|wk)"
)


def para_text(p):
    """取出段落的純文字（合併所有 run）。"""
    return "".join(t.text or "" for t in p.iter(W + "t"))


def para_numbering(p):
    """回傳 (numId, ilvl)；非清單段落回傳 (None, None)。"""
    num_pr = p.find(f".//{W}numPr")
    if num_pr is None:
        return None, None
    ilvl = num_pr.find(f"{W}ilvl")
    num_id = num_pr.find(f"{W}numId")
    return (
        num_id.get(W + "val") if num_id is not None else None,
        ilvl.get(W + "val") if ilvl is not None else None,
    )


def para_image_rids(p):
    """回傳段落內所有圖片的 relationship id（DrawingML 與舊式 VML 皆處理）。"""
    rids = []
    for blip in p.iter(A + "blip"):
        rid = blip.get(R + "embed")
        if rid:
            rids.append(rid)
    for imagedata in p.iter(V + "imagedata"):
        rid = imagedata.get(R + "id")
        if rid:
            rids.append(rid)
    return rids


def load_rel_map(zf):
    """relationship id -> media 檔在 zip 內的路徑。"""
    rels = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
    ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    out = {}
    for rel in rels.findall(ns + "Relationship"):
        target = rel.get("Target")
        if target and "media/" in target:
            out[rel.get("Id")] = "word/" + target.lstrip("/").replace("../", "")
    return out


def parse(docx_path, stem_numid="1"):
    """解析 docx，回傳題目清單。"""
    with zipfile.ZipFile(docx_path) as zf:
        doc = ET.fromstring(zf.read("word/document.xml"))
        rel_map = load_rel_map(zf)
        media = {name: zf.read(name) for name in rel_map.values() if name in zf.namelist()}

    body = doc.find(W + "body")
    questions = []
    current = None
    preamble = []

    for p in body.iter(W + "p"):
        text = para_text(p).strip()
        num_id, ilvl = para_numbering(p)
        rids = para_image_rids(p)

        is_stem = num_id == stem_numid and ilvl == "0"

        if is_stem:
            # 115 年第 69 題的題幹以「上圖」指涉前方的圖，該圖排在第 68 題最後一個選項之後。
            # 依位置歸屬會讓第 68 題被誤判為含圖而排除，故把前一題選項之後的純圖段落移給本題。
            moved = []
            if current is not None and "上圖" in text and current["trailing_rids"]:
                moved = current["trailing_rids"]
                current["image_rids"] = current["image_rids"][:-len(moved)]
            current = {"stem": text, "options": [], "image_rids": moved + list(rids),
                       "trailing_rids": []}
            questions.append(current)
        elif current is not None:
            if text:
                current["options"].append(text)
                current["trailing_rids"] = []
            else:
                current["trailing_rids"].extend(rids)
            current["image_rids"].extend(rids)
        else:
            if text:
                preamble.append(text)

    return questions, preamble, rel_map, media


def build_items(questions, rel_map, media, year, out_dir, img_year_prefix=False):
    """轉為 items.jsonl 的資料結構，並輸出圖檔。"""
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    items = []
    for idx, q in enumerate(questions, start=1):
        item_id = f"{year}-{idx:03d}"

        image_paths = []
        for k, rid in enumerate(q["image_rids"], start=1):
            src = rel_map.get(rid)
            if not src or src not in media:
                continue
            ext = Path(src).suffix or ".png"
            fname = f"{year + '_' if img_year_prefix else ''}q{idx:03d}_{k}{ext}"
            (img_dir / fname).write_bytes(media[src])
            image_paths.append(f"images/{fname}")

        # 不做任何截斷：選項數異常必須在報告中現形，而不是被悄悄切掉。
        # 113 年試卷即混有五選一題目，寫死 4 個標籤會靜默吞掉第 5 個選項。
        if len(q["options"]) > len(OPTION_LABELS):
            raise ValueError(
                f"第 {idx} 題有 {len(q['options'])} 個選項，超出可用標籤數")
        options = [
            {"label": OPTION_LABELS[i], "text": strip_manual_label(opt, OPTION_LABELS[i])}
            for i, opt in enumerate(q["options"])
        ]

        items.append(
            {
                "item_id": item_id,
                "exam_year": year,
                "number": idx,
                "stem": q["stem"],
                "options": options,
                "n_options": len(q["options"]),
                "has_image": bool(image_paths),
                "image_paths": image_paths,
                # --- 自動預判，待人工確認，不可直接用於分析 ---
                "auto_negative": bool(RE_NEGATIVE.search(q["stem"])),
                "auto_vignette": bool(RE_VIGNETTE.search(q["stem"])),
                "auto_numeric": bool(RE_NUMERIC.search(q["stem"])),
                "auto_stem_len": len(q["stem"]),
                # --- 待人工填入 ---
                "gold": None,
                "cog_type": None,
                "domain": None,
                "disputed": False,
            }
        )
    return items


def report(items, preamble):
    """自我檢查報告：題數、選項數異常、分布概況。"""
    lines = []
    lines.append(f"題數                : {len(items)}")
    bad = [it for it in items if it["n_options"] != 4]
    lines.append(f"選項數 != 4 的題目  : {len(bad)}")
    for it in bad:
        lines.append(f"    {it['item_id']} (n={it['n_options']}) {it['stem'][:60]}")
    lines.append(f"含圖題              : {sum(it['has_image'] for it in items)}"
                 f"  -> {[it['item_id'] for it in items if it['has_image']]}")
    lines.append("")
    lines.append("--- 自動預判分布（待人工確認，僅供規劃參考）---")
    lines.append(f"否定式題幹 auto_negative : {sum(it['auto_negative'] for it in items)}")
    lines.append(f"情境題     auto_vignette : {sum(it['auto_vignette'] for it in items)}")
    lines.append(f"含數值單位 auto_numeric  : {sum(it['auto_numeric'] for it in items)}")
    lines.append(f"題幹 >= 80 字            : {sum(it['auto_stem_len'] >= 80 for it in items)}")
    lines.append("")
    lines.append("--- 題幹之前的非題目段落（應僅為標題）---")
    for t in preamble:
        lines.append(f"    {t}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="從 Word 試卷擷取題目為 items.jsonl")
    ap.add_argument("--docx", required=True, help="試卷 .docx 路徑")
    ap.add_argument("--out", default="data", help="輸出目錄")
    ap.add_argument("--year", default="114", help="考試年度，用於 item_id 前綴")
    ap.add_argument("--stem-numid", default="1", help="題幹所屬主清單的 numId（114 年為 1、115 年為 4）")
    ap.add_argument("--img-year-prefix", action="store_true",
                    help="圖檔名加年度前綴（同 113 年），避免與 114 年的 qNNN_k 撞名")
    args = ap.parse_args()

    docx_path = Path(args.docx)
    if not docx_path.exists():
        sys.exit(f"找不到檔案: {docx_path}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    questions, preamble, rel_map, media = parse(docx_path, args.stem_numid)
    items = build_items(questions, rel_map, media, args.year, out_dir, args.img_year_prefix)

    items_path = out_dir / f"items_{args.year}.jsonl"
    with items_path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    txt = report(items, preamble)
    (out_dir / f"extract_report_{args.year}.txt").write_text(txt, encoding="utf-8")

    print(txt)
    print(f"\n已寫出: {items_path}")
    print(f"已寫出: {out_dir / f'extract_report_{args.year}.txt'}")


if __name__ == "__main__":
    main()
