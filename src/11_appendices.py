"""產生投稿用 Multimedia Appendix 1–8（英文 .docx），全部由既有輸出重建。

    python src/11_appendices.py            → paper/appendices/Multimedia_Appendix_{1..8}.docx

編號依正文首次引用順序（JMIR 要求）：
  1 排除題與 2026 年重用舊題文字      5 截斷回應覆核規則與結果
  2 system prompt 全文、雜湊與修訂紀錄  6 TRIPOD-LLM 檢核表（tripod_checklist.py）
  3 第一版 prompt 的拒答事件與二分定位  7 各模型 × 條件完整結果、prompt 效應、一致性與多數決
  4 重測信度與自動擷取盲判稽核         8 全部兩兩比較（正確率、一致率；兩期）

只讀檔，不改任何輸入。標準答案只在計分檔的 correct 欄以彙總形式使用，
不逐列輸出 answer 與 correct 的組合。附錄 3 需要 v1 專案的 out/archive/
（第一版 prompt 的 13,553 則回應），路徑見 V1_OUT。
"""
from __future__ import annotations

import collections
import csv
import json
import math
import statistics
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DST = ROOT / "paper" / "appendices"
V1_OUT = ROOT.parent / "AI寫考古題比較" / "out"

ORDER = ["claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5-20251001",
         "gemini-3.1-pro-preview", "gemini-3.7-flash", "gemini-3.8-flash",
         "gemini-3.1-flash-lite", "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"]
TIER = {"claude-opus-5": "Flagship", "gemini-3.1-pro-preview": "Flagship",
        "gpt-5.6-sol": "Flagship", "claude-sonnet-5": "Mid-tier",
        "gemini-3.7-flash": "Mid-tier", "gemini-3.8-flash": "Mid-tier",
        "gpt-5.6-terra": "Mid-tier", "claude-haiku-4-5-20251001": "Economy",
        "gemini-3.1-flash-lite": "Economy", "gpt-5.6-luna": "Economy"}


# --------------------------------------------------------------------------
# 讀檔與格式
# --------------------------------------------------------------------------
def rcsv(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def rjsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def name(m):
    return m.replace("-20251001", "")


def rank(m):
    return ORDER.index(m) if m in ORDER else 99


def pct(x, d=1):
    return f"{100 * x:.{d}f}"


def pp(x, d=1):
    s = f"{100 * x:+.{d}f}"
    return s.replace("-", "−")


def ci_pct(lo, hi, d=1):
    return f"{pct(lo, d)}-{pct(hi, d)}"


def ci_pp(lo, hi, d=1):
    return f"{pp(lo, d)} to {pp(hi, d)}"


def fmt_p(p):
    """JMIR 格式：無前導 0；<.001；邊界附近 3 位。"""
    p = float(p)
    if p < .001:
        return "<.001"
    if p >= .995:
        return ">.99"
    if p < .01 or .04 <= p < .06:
        return f"{p:.3f}".lstrip("0")
    return f"{p:.2f}".lstrip("0")


def cluster_ci(item_means, z=1.96):
    """與 src/4_score.py 相同：以題目為叢集、題目平均數的常態近似區間。"""
    n = len(item_means)
    m = statistics.fmean(item_means)
    se = statistics.stdev(item_means) / math.sqrt(n)
    return m - z * se, m + z * se


# --------------------------------------------------------------------------
# docx 輔助
# --------------------------------------------------------------------------
def new_doc(title, landscape=False):
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft JhengHei")
    sec = doc.sections[0]
    if landscape:
        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = sec.page_height, sec.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Cm(2))
    h = doc.add_heading(title, level=1)
    for r in h.runs:
        r.font.size = Pt(14)
    return doc


def para(doc, text, bold_lead=None, italic=False, size=None):
    p = doc.add_paragraph()
    if bold_lead:
        p.add_run(bold_lead).bold = True
    r = p.add_run(text)
    r.italic = italic
    if size:
        r.font.size = Pt(size)
    p.paragraph_format.space_after = Pt(6)
    return p


def mono(doc, text):
    """prompt 原文：等寬、保留換行。"""
    for line in text.split("\n"):
        p = doc.add_paragraph()
        r = p.add_run(line)
        r.font.name = "Consolas"
        r.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft JhengHei")
        r.font.size = Pt(9.5)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.left_indent = Cm(0.6)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def table(doc, header, rows, caption=None, note=None, size=8.5, bold_rows=()):
    if caption:
        p = doc.add_paragraph()
        p.add_run(caption).bold = True
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.keep_with_next = True
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(str(h))
        r.bold = True
        r.font.size = Pt(size)
        shade(c, "D9D9D9")
    # 表頭重複於每頁
    trPr = t.rows[0]._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trPr.append(el)
    for k, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            r = cells[i].paragraphs[0].add_run("" if v is None else str(v))
            r.font.size = Pt(size)
            if k in bold_rows:
                r.bold = True
    if note:
        p = doc.add_paragraph()
        r = p.add_run(note)
        r.font.size = Pt(8.5)
        p.paragraph_format.space_before = Pt(3)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def shade(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), hexcolor)
    tcPr.append(sh)


def save(doc, n):
    DST.mkdir(parents=True, exist_ok=True)
    p = DST / f"Multimedia_Appendix_{n}.docx"
    doc.save(p)
    print("寫出", p.relative_to(ROOT))


ID_NOTE = ("Item identifiers give the examination year in the Republic of China "
           "calendar followed by the item number: 113 = 2024, 114 = 2025, 115 = 2026 "
           "(eg, 115-014 is item 14 of the 2026 examination).")


# --------------------------------------------------------------------------
# 附錄 1：排除題與重用題
# --------------------------------------------------------------------------
def app1():
    doc = new_doc("Multimedia Appendix 1. Excluded items and 2026 items that reused "
                  "earlier text")
    para(doc, ID_NOTE)

    reason = {"題幹含圖": "Image in stem", "選項為圖片": "Options are images"}
    ex = rcsv(ROOT / "data/excluded.csv") + rcsv(ROOT / "data/y115/excluded.csv")
    yr = {"113": "2024", "114": "2025", "115": "2026"}
    rows = [[e["item_id"], yr[e["exam_year"]], reason.get(e["reason"], e["reason"]),
             e["n_images"]] for e in ex]
    table(doc, ["Item", "Examination", "Reason for exclusion", "Images, n"], rows,
          caption="Table 1. Items excluded before testing (criterion: any image in "
                  "the stem or options).",
          note=f"Excluded: {sum(e['exam_year'] != '115' for e in ex)} of 200 items in "
               f"2024-2025 and {sum(e['exam_year'] == '115' for e in ex)} of 100 in "
               "2026. All other released items were included.")

    para(doc, "Rule for reused items. ", )
    doc.paragraphs[-1].runs[0].bold = True
    doc.paragraphs[-1].add_run(
        "Each 2026 item was compared with every 2024-2025 item after text "
        "normalization. An item was classified as reused if any of its options of at "
        "least 15 normalized characters had a similarity of at least 0.8 to a "
        "2024-2025 option, or if its stem had a similarity of at least 0.9 to a "
        "2024-2025 stem. The rule detects reuse of wording only; it cannot detect a "
        "concept tested again in new words (for example, 115-076 described a clinical "
        "scenario close to 114-045 but did not reach either threshold). The rule and "
        "its thresholds were set after the 2026 data had been seen.")

    v0 = rcsv(OUT / "analysis_ABT_v115/V0_item_reuse.csv")
    reused = [r for r in v0 if r["reused"] == "1"]
    rows = []
    for r in reused:
        if r["stem_match"]:
            rows.append([r["item_id"], r["stem_match"], "Stem",
                         f"{float(r['stem_ratio']):.3f}", "—"])
        else:
            rows.append([r["item_id"], r["opt_match"], "Options",
                         f"{float(r['opt_ratio']):.3f}", r["n_opts_reused"]])

    # 8 個共同模型、條件 A 在重用題與其餘題的正確率（只用彙總）
    sc = rcsv(OUT / "scored_ABT_v115.csv")
    common = {m for m in ORDER if m not in ("gemini-3.7-flash", "gemini-3.8-flash")}
    ru = {r["item_id"] for r in reused}
    acc = collections.defaultdict(list)
    for s in sc:
        if s["condition"] == "A" and s["model"] in common:
            acc[s["item_id"] in ru].append(int(s["correct"]))
    a_ru, a_other = statistics.fmean(acc[True]), statistics.fmean(acc[False])
    n_items_other = len({s["item_id"] for s in sc}) - len(ru)

    table(doc, ["2026 item", "Closest 2024-2025 item", "Matched on",
                "Maximum similarity", "Options at ≥0.8, n"], rows,
          caption=f"Table 2. The {len(reused)} items in the 2026 examination that met "
                  "the definition of reused items.",
          note=f"Under condition A, the 8 models common to both periods answered "
               f"{pct(a_ru)}% of attempts on these {len(reused)} items correctly and "
               f"{pct(a_other)}% on the other {n_items_other} items. The comparison "
               "between periods without these items is reported in the Results of the "
               "manuscript.")
    para(doc, "Note on reproducibility. The similarity values are computed with "
              "difflib.SequenceMatcher in Python after NFKC normalization, lowercasing "
              "and removal of punctuation and spaces; pairs failing a quick-ratio "
              "prefilter of 0.8 are recorded as 0. The script src/14_item_reuse.py "
              "reproduces the file out/analysis_ABT_v115/V0_item_reuse.csv byte for byte.",
              italic=True, size=8.5)
    save(doc, 1)


# --------------------------------------------------------------------------
# 附錄 2：system prompt
# --------------------------------------------------------------------------
def app2():
    doc = new_doc("Multimedia Appendix 2. System prompts, hashes, and the revision "
                  "made during data collection")
    spec = json.load(open(OUT / "prompt_spec.json", encoding="utf-8"))["conditions"]
    old = json.load(open(V1_OUT / "archive/prompt_spec_v2_stale_20260912.json",
                         encoding="utf-8"))["conditions"]

    para(doc, "User message. ", )
    doc.paragraphs[-1].runs[0].bold = True
    doc.paragraphs[-1].add_run(
        "Identical in every condition: the item stem on the first line, followed by one "
        "line per option in the form \"(A) option text\", reproduced from the released "
        "examination. No item number, instruction, or preamble was added. Condition A "
        "(primary) sent this message with no system prompt.")

    rows = [
        ["B-v3", "B (Traditional Chinese)", "Analyzed", spec["B"]["sha256"]],
        ["C-v3", "C (English)", "Collected; preliminary analysis only, not included in this paper", spec["C"]["sha256"]],
        ["B-v2", "B (Traditional Chinese)", "First version; collected, not analyzed",
         old["B"]["sha256"]],
        ["C-v2", "C (English)", "First version; collected, not analyzed",
         old["C"]["sha256"]],
    ]
    table(doc, ["Version", "Condition", "Status", "SHA-256 of the system prompt (UTF-8)"],
          rows, caption="Table 1. System prompt versions.", size=8)

    para(doc, "System prompt for condition B, version B-v3 (analyzed), verbatim:",
         bold_lead=None)
    mono(doc, spec["B"]["system"])
    para(doc, "English version, C-v3 (used only in condition C, which was not analyzed; "
              "it is a clause-by-clause translation of B-v3 and is given here so that "
              "readers can follow the Chinese text):")
    mono(doc, spec["C"]["system"])

    doc.add_heading("Revision during data collection", level=2)
    para(doc, "The first version (B-v2 and C-v2) differed from the final version only in "
              "rule 2, which asked for the answer first and the reasoning afterward. "
              "Rules 1, 3, and 4 and the opening sentence are identical in both versions.")
    para(doc, "Rule 2 in the first version (B-v2):")
    mono(doc, old["B"]["system"].split("\n")[3])
    para(doc, "Rule 2 in the final version (B-v3):")
    mono(doc, spec["B"]["system"].split("\n")[3])
    para(doc, "Rule 2 in C-v2 and C-v3, respectively:")
    mono(doc, old["C"]["system"].split("\n")[3] + "\n" + spec["C"]["system"].split("\n")[3])

    bc = rjsonl(V1_OUT / "archive/responses_BC_v2_20260903.jsonl")
    n_b = sum(r["condition"] == "B" for r in bc)
    n_c = sum(r["condition"] == "C" for r in bc)
    models_v2 = sorted({r["model"] for r in bc}, key=rank)
    missing = [name(m) for m in ORDER
               if m not in models_v2 and m not in ("gemini-3.8-flash",)]
    t_bc = sorted(r["utc"] for r in bc)
    val = rjsonl(V1_OUT / "validate_v3.jsonl")
    t_val = sorted(r["utc"] for r in val)
    rows = [
        [t_bc[0][:10], "Condition A and the first-version conditions (B-v2, C-v2) "
         "submitted in the same round of the main run"],
        [t_bc[0][:10], f"First-version records collected: {n_b} under B-v2 and {n_c} "
         f"under C-v2 ({n_b + n_c} in total), from {len(models_v2)} models; none from "
         f"{' or '.join(missing)}. The counts include failed requests."],
        [t_bc[-1][:10], "claude-opus-5 found to return an empty refusal to all 960 "
         "C-v2 requests; trigger localized by bisection (Multimedia Appendix 3)"],
        [t_val[0][:10], f"Final version verified on claude-opus-5: 25 items × 2 "
         f"conditions, {sum(r['stop_reason'] == 'end_turn' for r in val)}/{len(val)} "
         "normal terminations"],
        [t_val[-1][:10], "Conditions B and C rerun in full with B-v3 and C-v3 (8640 "
         "responses each); condition A unaffected and not rerun"],
    ]
    table(doc, ["Date (UTC)", "Event"], rows,
          caption="Table 2. Record of the revision.",
          note="Dates are request submission times in Coordinated Universal Time "
               "(September 3, 2026, in Taiwan). The first-version responses were not "
               "analyzed. The English condition (C-v3) was fully collected and examined "
               "in a preliminary analysis; the decision not to include it was made "
               "after those results had been seen (see Limitations).")
    save(doc, 2)


# --------------------------------------------------------------------------
# 附錄 3：拒答事件
# --------------------------------------------------------------------------
def app3():
    doc = new_doc("Multimedia Appendix 3. Refusal event under the first system prompt "
                  "and the bisection protocol")
    bc = rjsonl(V1_OUT / "archive/responses_BC_v2_20260903.jsonl")

    def kind(r):
        s = r.get("stop_reason")
        t = (r.get("text") or "").strip()
        if s is None:
            return "failed"
        if s == "refusal":
            return "refusal"
        if "max" in s.lower():
            return "limit"
        return "normal" if t else "empty"

    cnt = collections.Counter((r["model"], r["condition"], kind(r)) for r in bc)
    rows = []
    for m in sorted({r["model"] for r in bc}, key=rank):
        row = [name(m)]
        for c in ("B", "C"):
            tot = sum(v for (mm, cc, _), v in cnt.items() if mm == m and cc == c)
            row += [tot, cnt[(m, c, "normal")], cnt[(m, c, "limit")],
                    cnt[(m, c, "refusal")], cnt[(m, c, "failed")]]
        rows.append(row)
    table(doc, ["Model", "B-v2 records", "Normal", "Output limit", "Refusal",
                "Failed", "C-v2 records", "Normal", "Output limit", "Refusal", "Failed"],
          rows,
          caption="Table 1. Termination of first-version requests by model "
                  "(192 items × 5 attempts = 960 requests per cell).",
          note="Normal: the vendor's normal stop reason (end_turn, STOP, or completed) "
               "with text. Refusal: stop_reason=refusal with empty content. Failed: "
               "request returned no response; failed Google requests were retried, so "
               "those cells hold more than 960 records. gpt-5.6-terra and gpt-5.6-luna "
               "had no first-version records.",
          size=8)

    doc.add_heading("Bisection protocol", level=2)
    steps = [
        "Observation: under C-v2, claude-opus-5 returned stop_reason=refusal with empty "
        "content for all 960 requests. The other models were unaffected under C-v2, and "
        "claude-opus-5 answered normally under the Chinese prompt B-v2 (960/960).",
        "The C-v2 system prompt was split clause by clause and each part was sent to "
        "claude-opus-5 with the same user messages, keeping all other settings fixed.",
        "Removing or keeping each rule in turn localized the trigger to rule 2. Its 2 "
        "halves (\"First output 'Answer: X'\" and \"then on a new line give your reasoning "
        "in no more than three sentences\") were each benign when sent alone and "
        "reliably triggered refusal when combined.",
        "Changing the wording of the answer instruction did not prevent the refusal: "
        "removing the quotation marks, replacing it with \"The best option is X\", or "
        "writing that one clause in Chinese while the rest remained in English.",
        "Conclusion: the trigger was the instruction to give the answer before the "
        "reasoning, not a particular string. Rule 2 was rewritten to put reasoning first "
        "and the answer on the last line, in both languages, with the other rules "
        "unchanged (Multimedia Appendix 2).",
    ]
    for i, s in enumerate(steps, 1):
        para(doc, s, bold_lead=f"Step {i}. ")

    val = rjsonl(V1_OUT / "validate_v3.jsonl")
    vc = collections.Counter((r["condition"], r["system_version"], r["stop_reason"])
                             for r in val)
    rows = [[c, v, s, n] for (c, v, s), n in sorted(vc.items())]
    table(doc, ["Condition", "Prompt version", "Stop reason", "Responses, n"], rows,
          caption="Table 2. Verification of the revised prompt on claude-opus-5 "
                  f"({len({r['item_id'] for r in val})} items × 2 conditions).")

    main = rjsonl(OUT / "responses.jsonl")
    ref = sum(1 for r in main if r["model"] == "claude-opus-5"
              and r["condition"] in ("B", "C") and r.get("stop_reason") == "refusal")
    para(doc, ("No" if ref == 0 else str(ref)) + " claude-opus-5 response under B-v3 "
              "or C-v3 in the main run ended in refusal.")
    para(doc, "Record keeping. The full first-version data set (13,553 records) is "
              "retained in the project archive. The individual bisection probes were run "
              "interactively and were documented as the protocol and outcome above; "
              "their responses were not saved as a separate data file.",
         italic=True, size=8.5)
    save(doc, 3)


# --------------------------------------------------------------------------
# 附錄 4：重測信度
# --------------------------------------------------------------------------
def app4():
    doc = new_doc("Multimedia Appendix 4. Measurement reliability: test-retest agreement "
                  "and blinded audit of answer extraction")
    rt = [r for r in rcsv(OUT / "gemini_retest.csv") if r["condition"] in ("A", "B")]
    para(doc, "Origin of the data. The Google batches of the main run returned responses "
              "out of submission order (see Methods). After the shift was found, the 3 "
              "gemini models were also rerun in full as an independent second "
              "administration. The "
              "analyzed data are the restored original responses; the rerun was not "
              "analyzed and is used here only to estimate test-retest agreement. This "
              "comparison was not planned before data collection.")
    para(doc, "Method. For every model × condition × item × attempt present in both "
              "administrations, the frozen parser was applied to both responses. A pair "
              "was comparable when the parser assigned a single option in both. Agreement "
              "is the proportion of comparable pairs with the same option, and Cohen κ "
              "treats the chosen option (not correctness) as the category. Manual "
              "verdicts were not used, so that both administrations were read the same "
              "way.")
    r3 = rcsv(OUT / "analysis_ABT/R3_retest.csv")
    tot = collections.Counter((r["model"], r["condition"]) for r in rt)
    rows = []
    for r in sorted(r3, key=lambda x: (rank(x["model"]), x["condition"])):
        k = (r["model"], r["condition"])
        rows.append([name(r["model"]), r["condition"], tot[k], r["n"],
                     pct(float(r["agreement"])), f"{float(r['kappa']):.3f}"])
    n_all = sum(int(r["n"]) for r in r3)
    table(doc, ["Model", "Condition", "Pairs in both administrations", "Comparable pairs",
                "Agreement, %", "Cohen κ"], rows,
          caption="Table 1. Agreement between 2 independent administrations.",
          note=f"Comparable pairs in total: {n_all}. Fewer pairs were comparable for "
               "gemini-3.1-pro-preview because more of its responses required a "
               "fallback path or manual reading.")

    # 自動擷取的盲判稽核（原稿表 6 移來此處）
    para(doc, "Blinded audit of automated answer extraction. Random samples were drawn "
              "from responses the parser had resolved on its primary path, and every "
              "response resolved through a fallback path was audited (census). The "
              "adjudicator saw neither the parser's output nor the correct answer. "
              "Discordant cases were not corrected in the analyzed data (see Methods).")
    a1 = {r["batch"]: r for r in rcsv(OUT / "analysis_ABT/A1_audit_by_batch.csv")}

    def from_dir(d):
        rt = {r["case_id"]: r for r in rcsv(OUT / "review/audit" / d / "review_sheet_rater.csv")}
        ex = rcsv(OUT / "review/audit" / d / "extractor_hidden.csv")
        return len(ex), sum(rt[e["case_id"]]["verdict"] == e["auto"] for e in ex)

    rows = []
    for lab, key in (("Main run, random sample", "main_sample"),
                     ("Main run, fallback-path census", "main_fallback"),
                     ("Option-order run, random sample", "shuffled_sample"),
                     ("Option-order run, fallback-path census", "shuffled_fallback")):
        r = a1[key]
        n, k = int(r["n"]), int(r["agree"])
        lo, hi = wilson(k, n)
        assert abs(lo * 100 - float(r["lo"])) < 1e-4, key
        rows.append([lab, f"{k}/{n}", f"{pct(k / n)} ({ci_pct(lo, hi)})"])
    for lab, d in (("2026 examination, 8 models, primary-path random sample", "y115_sample"),
                   ("2026 examination, 8 models, fallback-path census", "y115_fallback"),
                   ("gemini-3.8-flash, 3 examinations, primary-path random sample", "g38_sample"),
                   ("gemini-3.8-flash, 3 examinations, fallback-path census", "g38_fallback")):
        n, k = from_dir(d)
        rows.append([lab, f"{k}/{n}", f"{pct(k / n)} ({ci_pct(*wilson(k, n))})"])
    dis = rcsv(OUT / "analysis_ABT/A3_audit_disagreements.csv")
    nl = sum(r["verdict"].upper() not in ("MULTI", "NONE", "UNCLEAR") for r in dis)
    table(doc, ["Batch", "Concordant/audited, n/N", "Concordance, % (95% CI)"], rows,
          caption="Table 2. Blinded audit of automated answer extraction.",
          note="Batches have different sampling frames and are not pooled. 95% CIs are "
               "Wilson intervals. The main-run random sample is restricted to conditions "
               "A and B. Of the "
               f"{len(dis)} discordant cases in the main and option-order runs, "
               f"{len(dis) - nl} were letters assigned by the parser that the "
               "adjudicator recorded as UNCLEAR or NONE, and "
               f"{nl} were recorded as a different option. The 3 discordant cases in "
               "the 2026 and gemini-3.8-flash batches were truncated responses to the "
               "same item (115-047), recorded as UNCLEAR on review (Multimedia "
               "Appendix 5).")
    save(doc, 4)


def wilson(k, n, z=1.959964):   # 與 5_analyze.R 的 wilson_ci 相同
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


# --------------------------------------------------------------------------
# 附錄 5：截斷回應
# --------------------------------------------------------------------------
def app5():
    doc = new_doc("Multimedia Appendix 5. Review rule and results for truncated "
                  "responses", landscape=True)
    para(doc, "Rule. ", )
    doc.paragraphs[-1].runs[0].bold = True
    doc.paragraphs[-1].add_run(
        "Every response cut off by the output limit (8192 tokens) was flagged and "
        "reviewed manually to determine whether an answer could be read. A response was "
        "assigned an option only if, before the cutoff, it contained a definitive "
        "statement (such as \"least correct\" or \"the answer to this item\") or had "
        "already judged all options. A statement such as \"(X) is incorrect\" alone was "
        "not considered definitive. Otherwise the response was recorded as UNCLEAR, "
        "because it could not be assumed that the model would not also have selected an "
        "option that was cut off. Responses naming several options without choosing "
        "were recorded as MULTI, as elsewhere. The review interface hid the correct "
        "answer, the parser's output, and earlier manual verdicts. These verdicts took "
        "precedence over earlier automated and manual verdicts. The rule was set after "
        "the data had been seen (October 31, 2026).")
    para(doc, "Scope. ", )
    doc.paragraphs[-1].runs[0].bold = True
    doc.paragraphs[-1].add_run(
        "Conditions A and B of the main run, the 2026 examination, and the same-day "
        "gemini-3.8-flash run. Truncated responses with no text could not be reviewed "
        "and were scored as noncommittal. The 23 truncated responses in the option-order "
        "run were flagged but not reviewed under this rule.")

    sheet = {r["case_id"]: r for r in rcsv(OUT / "review/truncation/sheet.csv")}
    rater = rcsv(OUT / "review/truncation/review_sheet_rater.csv")
    run_of = lambda r: "2026" if r["item_id"].startswith("115") else "2024-2025"

    def vclass(v):
        return "Single option" if len(v) == 1 else v

    # 每格：截斷數（含空白）來自 TR1；覆核結果來自判定檔
    trunc = {}
    for period, f in (("2024-2025", "analysis_ABT/TR1_truncated.csv"),
                      ("2026", "analysis_ABT_v115/TR1_truncated.csv")):
        for r in rcsv(OUT / f):
            trunc[(period, r["model"], r["condition"])] = int(r["n_truncated"])
    res = collections.Counter((run_of(r), r["model"], r["condition"], vclass(r["verdict"]))
                              for r in rater)
    rows = []
    keys = sorted(trunc, key=lambda k: (k[0], rank(k[1]), k[2]))
    tots = collections.Counter()
    for k in keys:
        rev = sum(v for kk, v in res.items() if kk[:3] == k)
        so, mu, un = (res[k + (c,)] for c in ("Single option", "MULTI", "UNCLEAR"))
        rows.append([k[0], name(k[1]), k[2], trunc[k], trunc[k] - rev, rev, so, mu, un])
        for j, v in zip(("t", "e", "r", "s", "m", "u"),
                        (trunc[k], trunc[k] - rev, rev, so, mu, un)):
            tots[(k[0], j)] += v
    for period in ("2024-2025", "2026"):
        rows.append([period, "Total", "", *(tots[(period, j)] for j in "tersmu")])
    table(doc, ["Period", "Model", "Condition", "Truncated", "Empty (not reviewable)",
                "Reviewed", "Single option", "MULTI", "UNCLEAR"], rows,
          caption="Table 1. Truncated responses and review verdicts by model and "
                  "condition.",
          bold_rows={len(rows) - 2, len(rows) - 1})

    note_en = {
        "0002": "Re-read under the revised rule; option assigned",
        "0003": "Definitive statement before the cutoff; option assigned under the "
                "revised rule",
        "0006": "As 0003", "0012": "As 0003", "0064": "As 0003",
        "0026": "Read a second time; UNCLEAR retained",
        "0057": "Read a second time; UNCLEAR retained",
    }
    rows = []
    for r in sorted(rater, key=lambda x: x["case_id"]):
        src = sheet[r["case_id"]]["source"]
        run = {"out/responses.jsonl": "Main", "out/responses_115.jsonl": "2026",
               "out/responses_g38.jsonl": "gemini-3.8-flash"}[src]
        rows.append([r["case_id"], run, r["item_id"], name(r["model"]), r["condition"],
                     r["round"], r["verdict"], r["text_sha8"],
                     note_en.get(r["case_id"], "")])
    table(doc, ["Case", "Run", "Item", "Model", "Condition", "Attempt", "Verdict",
                "Text fingerprint", "Note"], rows,
          caption=f"Table 2. All {len(rater)} reviewed responses.",
          note="Text fingerprint: first 8 hexadecimal characters of the SHA-256 hash of "
               "the response text; a verdict is invalidated if the text changes. Cases "
               "0057, 0059, and 0060 (item 115-047) were also the 3 discordant cases in "
               "the 2026 extraction audit. " + ID_NOTE,
          size=7.5)
    save(doc, 5)


# --------------------------------------------------------------------------
# 附錄 6：完整結果
# --------------------------------------------------------------------------
def cells_from_scored(rows):
    """依模型 × 條件彙總：兩種分母、題目叢集區間、未作答分類。"""
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["model"], r["condition"])].append(r)
    out = {}
    for k, rs in by.items():
        items = collections.defaultdict(list)
        items_c = collections.defaultdict(list)
        for r in rs:
            items[r["item_id"]].append(int(r["correct"]))
            if r["committed"] == "1":
                items_c[r["item_id"]].append(int(r["correct"]))
        n, k_ok = len(rs), sum(int(r["correct"]) for r in rs)
        nc = sum(r["committed"] == "1" for r in rs)
        kc = sum(int(r["correct"]) for r in rs if r["committed"] == "1")
        cat = collections.Counter(r["answer"] for r in rs if r["committed"] != "1")
        out[k] = dict(n=n, k=k_ok, acc=k_ok / n,
                      ci=cluster_ci([statistics.fmean(v) for v in items.values()]),
                      nc=nc, kc=kc, accc=kc / nc,
                      cic=cluster_ci([statistics.fmean(v) for v in items_c.values()]),
                      multi=cat["MULTI"], none=cat["NONE"], unclear=cat["UNCLEAR"])
    return out


def check_against(cells, path):
    """與 4_score.py 的 score_by_cell 逐格核對，不一致就中止。"""
    for r in rcsv(path):
        c = cells[(r["model"], r["condition"])]
        assert c["n"] == int(r["n"]) and c["k"] == int(r["n_correct"]), r
        assert abs(c["ci"][0] - float(r["acc_all_lo"])) < 1e-5, r
        assert abs(c["cic"][0] - float(r["acc_comm_lo"])) < 1e-5, r


def app6():
    doc = new_doc("Multimedia Appendix 7. Full results for each model × condition, "
                  "with both denominators", landscape=True)
    para(doc, "All answering opportunities: the primary denominator, with MULTI, NONE, "
              "and UNCLEAR scored as incorrect. Committed responses: responses that gave "
              "a single option. Intervals in Tables 1-3 are item-clustered 95% CIs "
              "(normal approximation on item means), computed by the scoring script; "
              "Table 3 of the manuscript reports intervals from the GEE on the logit "
              "scale, which differ slightly.")

    main = cells_from_scored(rcsv(OUT / "scored_ABT.csv"))
    check_against(main, OUT / "score_by_cell_ABT.csv")
    y115 = cells_from_scored(rcsv(OUT / "scored_ABT_v115.csv"))
    check_against(y115, OUT / "score_by_cell_ABT_y115.csv")
    g38 = cells_from_scored([r for r in rcsv(OUT / "scored_ABT_g38.csv")
                             if r["year"] in ("113", "114")])

    def rows_of(cells):
        rows = []
        for (m, c), v in sorted(cells.items(), key=lambda kv: (rank(kv[0][0]), kv[0][1])):
            rows.append([name(m), TIER[m], c, v["n"], v["k"],
                         f"{pct(v['acc'])} ({ci_pct(*v['ci'])})", v["nc"], v["kc"],
                         f"{pct(v['accc'])} ({ci_pct(*v['cic'])})",
                         v["multi"], v["none"], v["unclear"],
                         f"{pct((v['n'] - v['nc']) / v['n'], 2)}"])
        return rows

    hdr = ["Model", "Tier", "Condition", "Responses", "Correct",
           "Accuracy, all, % (95% CI)", "Committed", "Correct, committed",
           "Accuracy, committed, % (95% CI)", "MULTI", "NONE", "UNCLEAR",
           "Noncommitment, %"]
    table(doc, hdr, rows_of(main),
          caption="Table 1. Main run, 2024-2025 examinations (192 items × 5 attempts "
                  "= 960 responses per cell).", size=7.5)
    table(doc, hdr, rows_of(y115),
          caption="Table 2. 2026 examination (99 items × 5 attempts = 495 responses "
                  "per cell).", size=7.5)
    table(doc, hdr, rows_of(g38),
          caption="Table 3. gemini-3.8-flash on the 2024-2025 items, tested on the "
                  "same day as the 2026 examination (descriptive comparison only).",
          size=7.5)

    # 條件 B − A
    rows = []
    for period, d in (("2024-2025", "analysis_ABT"), ("2026", "analysis_ABT_v115")):
        c2d = {r["model"]: r for r in rcsv(OUT / d / "C2d_prompt_response_by_model.csv")}
        c12 = {r["model"]: r for r in rcsv(OUT / d / "C1C2_condition_contrasts.csv")}
        for m in sorted(c2d, key=rank):
            r, g = c2d[m], c12[m]
            rows.append([period, name(m), pct(float(r["ncA"]), 2), pct(float(r["ncB"]), 2),
                         f"{pp(float(r['BA1']))} ({ci_pp(float(r['BA1lo']), float(r['BA1hi']))})",
                         pp(float(r["BA2"])), pp(float(r["fmtB"])),
                         f"{float(g['odds.ratio']):.2f}", fmt_p(g["p.value"])])
    table(doc, ["Period", "Model", "Noncommitment A, %", "Noncommitment B, %",
                "B−A, all, pp (95% CI)", "B−A, committed, pp", "Format component, pp",
                "GEE OR, A/B", "P"], rows,
          caption="Table 4. Effect of the system prompt by model.",
          note="B−A, all: difference in accuracy with all answering opportunities as the "
               "denominator, with an item-level paired 95% CI. B−A, committed: the same "
               "difference among committed responses. Format component: B−A, all minus "
               "B−A, committed; a descriptive bound, not a causal mediation estimate. "
               "GEE OR: odds ratio for condition A versus B within each model from the "
               "GEE with a model × condition interaction; with a single contrast per "
               "model, Holm correction leaves P unchanged. pp: percentage points.",
          size=7.5)

    # 一致性與多數決（原稿表 5 移來此處）
    rows = []
    for period, d in (("2024-2025", "analysis_ABT"), ("2026", "analysis_ABT_v115")):
        s1 = {r["model"]: r for r in rcsv(OUT / d / "S1_consistency_dist.csv")
              if r["condition"] == "A"}
        s2 = {r["model"]: r for r in rcsv(OUT / d / "S2_consistency_outcome.csv")
              if r["condition"] == "A"}
        single = {r["model"]: float(r["acc"]) for r in rcsv(OUT / d / "P2P3_benchmarks.csv")}
        maj = rcsv(OUT / d / "P1_majority_by_item.csv")
        for m in sorted(s1, key=rank):
            a, b = s1[m], s2[m]
            n = int(a["n_item"])
            mj = statistics.fmean(int(r["maj." + m]) for r in maj)
            disc = int(b["分歧正確"]) + int(b["分歧答錯"])
            # 一致＝k=5 且五次都有單一選項；k=5 但全為未作答類別者歸入分歧（5_analyze.R 5c）
            assert disc == n - int(b["一致正確"]) - int(b["一致答錯"]), m
            assert int(a["k5"]) >= n - disc, m
            rows.append([period, name(m), n, *(a[f"k{i}"] for i in (5, 4, 3, 2, 1)),
                         pct(float(a["pct_k5"]) / 100),
                         f"{b['一致答錯']} ({pct(float(b['pct_一致答錯']) / 100)})", disc,
                         pct(single[m]), pct(mj), pp(mj - single[m])])
    table(doc, ["Period", "Model", "Items", "k=5", "k=4", "k=3", "k=2", "k=1", "k=5, %",
                "Stable errors, n (%)", "Discordant, n", "Single-attempt accuracy, %",
                "Majority-vote accuracy, %", "Majority gain, pp"], rows,
          caption="Table 5. Response consistency and majority voting under condition A.",
          note="k: the largest number of identical answers across the 5 attempts on an "
               "item, with noncommittal categories treated as answers. Stable errors: "
               "the same incorrect single option on all 5 attempts. Discordant: items not "
               "answered with the same single option on all 5 attempts, including the "
               "few items with k=5 on a noncommittal category. "
               "Majority vote: the modal answer of the 5 attempts, with "
               "ties scored as incorrect. pp: percentage points.",
          size=7.5)
    save(doc, 7)


# --------------------------------------------------------------------------
# 附錄 7：兩兩比較
# --------------------------------------------------------------------------
def app7():
    doc = new_doc("Multimedia Appendix 8. All pairwise model comparisons in both periods",
                  landscape=False)
    para(doc, "Each comparison is the odds ratio of the first model relative to the "
              "second, from the GEE with items as clusters (binomial distribution, logit "
              "link, exchangeable working correlation, sandwich SEs), with Holm "
              "correction across the 36 comparisons in each table. Accuracy uses "
              "single-attempt correctness under condition A. Consistency uses whether all "
              "5 attempts on an item gave the same single option (k=5 with no "
              "noncommittal response), also under condition A. "
              "In 2026, gemini-3.8-flash took the Google mid-tier position. Comparisons "
              "with Holm-corrected P<.05 are marked with an asterisk.")

    def rows_of(path):
        rows, nsig = [], 0
        for r in rcsv(path):
            a, b = [s.strip("() ") for s in r["contrast"].split(" / ")]
            p = float(r["p.value"])
            nsig += p < .05
            o, se, z = float(r["odds.ratio"]), float(r["SE"]), float(r["t.ratio"])
            if rank(a) > rank(b):          # 依表 2 的模型順序重排，OR 取倒數
                a, b, o, se, z = b, a, 1 / o, se / o ** 2, -z
            zs = f"{z:.2f}".replace("-", "−")
            rows.append((rank(a), rank(b), [name(a), name(b), f"{o:.2f}", f"{se:.3f}",
                                            "0.00" if zs == "−0.00" else zs,
                                            fmt_p(p) + ("*" if p < .05 else "")]))
        rows.sort(key=lambda x: (x[0], x[1]))
        return [r[2] for r in rows], nsig

    hdr = ["Model 1", "Model 2", "OR (model 1/model 2)", "SE of OR", "z", "Holm P"]
    for i, (lab, path) in enumerate([
            ("accuracy, 2024-2025", "analysis_ABT/P1_model_pairwise.csv"),
            ("accuracy, 2026", "analysis_ABT_v115/P1_model_pairwise.csv"),
            ("consistency (k=5), 2024-2025", "analysis_ABT/S4_unanimity_pairwise.csv"),
            ("consistency (k=5), 2026", "analysis_ABT_v115/S4_unanimity_pairwise.csv")], 1):
        rows, nsig = rows_of(OUT / path)
        table(doc, hdr, rows,
              caption=f"Table {i}. Pairwise comparisons of {lab} "
                      f"({nsig}/36 significant after correction).")
    para(doc, "Models are ordered by vendor and tier as in Table 2 of the manuscript; "
              "where the software reported the reverse comparison, the OR was inverted "
              "and its SE transformed by the delta method (SE/OR²). z: the Wald "
              "statistic reported by emmeans as a t ratio; the residual degrees of "
              "freedom exceed 1700 in every table, so it is effectively a z statistic. "
              "OR: odds ratio.", size=8.5)
    save(doc, 8)


if __name__ == "__main__":
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "tripod", Path(__file__).with_name("tripod_checklist.py"))
    tripod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tripod)
    for f in (app1, app2, app3, app4, app5, lambda: tripod.build(globals()), app6, app7):
        f()
