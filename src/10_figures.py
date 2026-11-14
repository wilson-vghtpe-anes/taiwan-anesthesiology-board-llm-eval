#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""10_figures.py — 由聚合分析結果產生論文圖 1–4（中英文各一份，300 dpi PNG）。

輸入：out/analysis_ABT/、out/analysis_ABT_v115/ 的模型層級 CSV。
輸出：paper/figures/fig{1..4}_{zh,en}.png

只讀模型層級的聚合結果，不讀逐題或答案資料。圖 1 的計數取自論文方法與結果段
（FLOW），其餘數字全部取自 CSV。

用法：python src/10_figures.py
"""
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch, Patch
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
M = ROOT / "out" / "analysis_ABT"
V = ROOT / "out" / "analysis_ABT_v115"
OUT = ROOT / "paper" / "figures"

# 色票經 dataviz validate_palette.js 檢查（白底）。藍／橘全組合通過；
# 水藍對白底 2.82:1，論文表 5 提供同一批數字的表格版。
PERIOD1, PERIOD2 = "#2a78d6", "#eb6834"
DISCORD, STABLE_ERR = "#1baf7a", "#6250d6"
STABLE_OK = "#dddcd5"
INK, INK2, MUTED = "#0b0b0b", "#52514e", "#6f6d68"
GRID, AXIS, BAND = "#e1e0d9", "#c3c2b7", "#f0efec"

HAIKU = "claude-haiku-4-5-20251001"
POOLED = "（8 模型合計）"
G37, G38 = "gemini-3.7-flash", "gemini-3.8-flash"
TIER = {
    "f": ["claude-opus-5", "gemini-3.1-pro-preview", "gpt-5.6-sol"],
    "m": ["claude-sonnet-5", G37, "gpt-5.6-terra"],
    "e": [HAIKU, "gemini-3.1-flash-lite", "gpt-5.6-luna"],
}

# 圖 1：與 manuscript 方法、資料完整性段落相同的計數
FLOW = {
    "main_parser": 16299, "main_manual": 978, "main_empty": 3,
    "val_parser": 8526, "val_manual": 382, "val_empty": 2,
}

TXT = {
    "zh": {
        "p1": "2024–2025 年", "p2": "2026 年", "tiers": {"f": "旗艦", "m": "中階", "e": "經濟"},
        "pooled": "八個共同模型", "all_items": "全部題目", "no_reuse": "排除 7 題重用題",
        "acc": "條件 A 單次作答正確率，%（95% CI）", "diff": "2026 年減 2024–2025 年，個百分點（95% CI）",
        "pass": "及格線 60%", "eq": "±5 等效界限", "same_day": "空心：gemini-3.8-flash 同日作答三次考試",
        "nc": "未作答率，%", "ba": "B−A 正確率差，個百分點（95% CI）",
        "cond_a": "條件 A（無 system prompt）", "cond_b": "條件 B（有 system prompt）",
        "stable_ok": "五次相同且答對", "discord": "分歧", "stable_err": "五次相同且答錯（穩定答錯）",
        "items": "題目比例，%", "k": "最大票數 k（五次中相同答案數）", "acc_k": "單次作答正確率，%",
        "guess": "猜測基準線 約 25%", "not_run": "未施測", "not_main": "未納入主回合",
    },
    "en": {
        "p1": "2024-2025", "p2": "2026", "tiers": {"f": "Flagship", "m": "Mid-tier", "e": "Economy"},
        "pooled": "8 common models", "all_items": "All items", "no_reuse": "Excluding 7 reused items",
        "acc": "Single-attempt accuracy, condition A, % (95% CI)",
        "diff": "2026 minus 2024-2025, percentage points (95% CI)",
        "pass": "Passing mark 60%", "eq": "±5 equivalence margin",
        "same_day": "Hollow: gemini-3.8-flash answered all 3 examinations on one day",
        "nc": "Noncommitment, %", "ba": "B−A in accuracy, percentage points (95% CI)",
        "cond_a": "Condition A (no system prompt)", "cond_b": "Condition B (system prompt)",
        "stable_ok": "Same answer 5 times, correct", "discord": "Discordant",
        "stable_err": "Same answer 5 times, incorrect (stable error)",
        "items": "Items, %", "k": "k (identical answers of 5)",
        "acc_k": "Single-attempt accuracy, %", "guess": "Guessing baseline, about 25%", "not_run": "Not tested", "not_main": "Not in main run",
    },
}


def count(n, lang):
    """中文稿一律千分位；英文稿五位數以上才加千分位（沿用 JMIR 體例，BMC 未規定）。"""
    return f"{n:,}" if lang == "zh" or n >= 10000 else str(n)


def rd(path):
    with open(path, encoding="utf8") as f:
        return list(csv.DictReader(f))


def by(rows, *keys):
    return {tuple(r[k] for k in keys) if len(keys) > 1 else r[keys[0]]: r for r in rows}


D = {
    "mar": by(rd(M / "P1_model_marginal.csv"), "model"),
    "mar26": by(rd(V / "P1_model_marginal.csv"), "model"),
    "v1": by(rd(V / "V1_prior_vs_115.csv"), "model"),
    "v2": by(rd(V / "V2_prior_vs_115_noreuse.csv"), "model"),
    "v5": rd(V / "V5_g38_years.csv")[0],
    "c2d": by(rd(M / "C2d_prompt_response_by_model.csv"), "model"),
    "c2d26": by(rd(V / "C2d_prompt_response_by_model.csv"), "model"),
    "s2": by(rd(M / "S2_consistency_outcome.csv"), "model", "condition"),
    "s226": by(rd(V / "S2_consistency_outcome.csv"), "model", "condition"),
    "s3": [r for r in rd(M / "S3_acc_by_consistency.csv") if r["condition"] == "A"],
    "s326": [r for r in rd(V / "S3_acc_by_consistency.csv") if r["condition"] == "A"],
}


def ordered_tier(t):
    ms = sorted(TIER[t], key=lambda m: -float(D["mar"][m]["prob"]))
    if G37 in ms:
        ms.insert(ms.index(G37) + 1, G38)
    return ms


def short(m):
    return m.replace("-20251001", "")


def layout(extra=()):
    """回傳列的 y 位置與分組標題位置；由上往下排。"""
    y, rows, heads = 0.0, {}, []
    for t in "fme":
        heads.append((t, y))
        y -= 1
        for m in ordered_tier(t):
            rows[m] = y
            y -= 1
        y -= 0.25
    for key, kind in extra:
        if kind == "head":
            heads.append((key, y))
        else:
            rows[key] = y
        y -= 1
    return rows, heads, y


def style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="x", colors=INK2, labelsize=8, length=0)
    ax.tick_params(axis="y", length=0, labelsize=8.5, colors=INK)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def setup_rows(ax, rows, heads, bottom, labels, tiers):
    """只在最左欄呼叫；sharey 的右欄沿用同一組刻度。"""
    ax.set_ylim(bottom + 0.3, 0.7)
    ax.set_yticks(list(rows.values()))
    ax.set_yticklabels([labels.get(k, short(k)) for k in rows])
    for key, y in heads:
        ax.text(-0.015, y, tiers.get(key, key), transform=ax.get_yaxis_transform(),
                ha="right", va="center", fontsize=8.5, fontweight="bold", color=INK2)


def panel(ax, letter):
    ax.text(-0.01, 1.03, letter, transform=ax.transAxes, fontsize=11, fontweight="bold",
            color=INK, ha="right", va="bottom")


def dot(ax, x, y, lo=None, hi=None, c=INK, m="o", s=4.6, hollow=False):
    if lo is not None:
        ax.plot([lo, hi], [y, y], color=c, linewidth=1.15, solid_capstyle="butt", zorder=2)
    ax.plot([x], [y], marker=m, markersize=s, markerfacecolor="white" if hollow else c,
            markeredgecolor=c, markeredgewidth=1.0, linestyle="none", zorder=3)


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / name, dpi=300, facecolor="white")
    plt.close(fig)


def fig2(lang):
    t = TXT[lang]
    extra = [("pooled", "head"), ("all", "row"), ("noreuse", "row")]
    rows, heads, bottom = layout(extra)
    labels = {"all": t["all_items"], "noreuse": t["no_reuse"]}
    tiers = {**t["tiers"], "pooled": t["pooled"]}
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.4, 5.4), gridspec_kw=dict(width_ratios=[1, 1], wspace=0.08),
                               sharey=True, layout="constrained")
    d = 0.17
    for m, y in rows.items():
        if m in ("all", "noreuse"):
            r = D["v1" if m == "all" else "v2"][POOLED]
            dot(a, float(r["acc_prior"]) * 100, y + d, c=PERIOD1)
            dot(a, float(r["acc_115"]) * 100, y - d, c=PERIOD2, m="D", s=4.2)
            dot(b, float(r["diff"]) * 100, y, float(r["lo"]) * 100, float(r["hi"]) * 100, m="D", s=5.2)
            continue
        if m in D["mar"]:
            r = D["mar"][m]
            dot(a, float(r["prob"]) * 100, y + d, float(r["lower.CL"]) * 100, float(r["upper.CL"]) * 100, c=PERIOD1)
        if m == G38:
            dot(a, float(D["v5"]["acc_prior"]) * 100, y + d, c=PERIOD1, hollow=True)
        if m in D["mar26"]:
            r = D["mar26"][m]
            dot(a, float(r["prob"]) * 100, y - d, float(r["lower.CL"]) * 100, float(r["upper.CL"]) * 100,
                c=PERIOD2, m="D", s=4.2)
        if m == G38:
            r = D["v5"]
            dot(b, float(r["diff"]) * 100, y, float(r["lo"]) * 100, float(r["hi"]) * 100, hollow=True)
        elif m in D["v1"]:
            r = D["v1"][m]
            dot(b, float(r["diff"]) * 100, y, float(r["lo"]) * 100, float(r["hi"]) * 100)
    for ax in (a, b):
        style(ax)
    a.set_xlim(55, 100)
    a.axvline(60, color=INK, linewidth=1.0, zorder=1)
    a.text(60.6, 0, t["pass"], fontsize=7.5, color=INK, va="center")
    b.set_xlim(-12, 20)
    b.axvspan(-5, 5, color=BAND, zorder=0, linewidth=0)
    b.axvline(0, color=AXIS, linewidth=1.0, zorder=1)
    b.text(5.4, 0, t["eq"], fontsize=7.5, color=INK2, va="center")
    b.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.0f}".replace("-", "−") if v else "0"))
    setup_rows(a, rows, heads, bottom, labels, tiers)
    b.tick_params(axis="y", labelleft=False)
    a.set_xlabel(t["acc"], fontsize=8, color=INK2)
    b.set_xlabel(t["diff"], fontsize=8, color=INK2)
    panel(a, "A")
    panel(b, "B")
    fig.legend(handles=[
        Line2D([], [], color=PERIOD1, marker="o", markersize=4.6, label=t["p1"]),
        Line2D([], [], color=PERIOD2, marker="D", markersize=4.2, label=t["p2"]),
        Line2D([], [], color=INK2, marker="o", markerfacecolor="white", markersize=4.6, linestyle="none", label=t["same_day"]),
    ], loc="outside lower center", ncol=3, frameon=False, fontsize=7.8)
    save(fig, f"fig2_{lang}.png")


def fig3(lang):
    t = TXT[lang]
    rows, heads, bottom = layout()
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.4, 4.5), sharey=True, gridspec_kw=dict(wspace=0.08),
                               layout="constrained")
    d = 0.17
    for m, y in rows.items():
        for key, c, off, mk, ms in (("c2d", PERIOD1, d, "o", 4.6), ("c2d26", PERIOD2, -d, "D", 4.2)):
            if m not in D[key]:
                continue
            r = D[key][m]
            na, nb = float(r["ncA"]) * 100, float(r["ncB"]) * 100
            a.plot([na, nb], [y + off, y + off], color=c, linewidth=1.15, zorder=2)
            dot(a, na, y + off, c=c, m=mk, s=ms)
            dot(a, nb, y + off, c=c, m=mk, s=ms, hollow=True)
            dot(b, float(r["BA1"]) * 100, y + off, float(r["BA1lo"]) * 100, float(r["BA1hi"]) * 100, c=c, m=mk, s=ms)
    for ax in (a, b):
        style(ax)
    a.set_xlim(-0.08, 2.5)
    b.set_xlim(-8.5, 6.5)
    b.axvline(0, color=INK, linewidth=0.9, zorder=1)
    b.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.0f}".replace("-", "−") if v else "0"))
    setup_rows(a, rows, heads, bottom, {}, t["tiers"])
    b.tick_params(axis="y", labelleft=False)
    a.set_xlabel(t["nc"], fontsize=8, color=INK2)
    b.set_xlabel(t["ba"], fontsize=8, color=INK2)
    panel(a, "A")
    panel(b, "B")
    fig.legend(handles=[
        Line2D([], [], color=PERIOD1, marker="o", markersize=4.6, label=t["p1"]),
        Line2D([], [], color=PERIOD2, marker="D", markersize=4.2, label=t["p2"]),
        Line2D([], [], color=INK2, marker="o", linestyle="none", markersize=4.6, label=t["cond_a"]),
        Line2D([], [], color=INK2, marker="o", markerfacecolor="white", linestyle="none", markersize=4.6, label=t["cond_b"]),
    ], loc="outside lower center", ncol=4, frameon=False, fontsize=7.8)
    save(fig, f"fig3_{lang}.png")


def fig4(lang):
    t = TXT[lang]
    rows, heads, bottom = layout()
    fig = plt.figure(figsize=(7.4, 4.6), layout="constrained")
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1, 1.05], wspace=0.05)
    a = fig.add_subplot(gs[0, 0])
    b = fig.add_subplot(gs[0, 1], sharey=a)
    c = fig.add_subplot(gs[0, 2])
    for ax, key in ((a, "s2"), (b, "s226")):
        for m, y in rows.items():
            if (m, "A") not in D[key]:
                ax.text(1.5, y, t["not_run"] if key == "s226" else t["not_main"], fontsize=7.5, color=MUTED, va="center")
                continue
            r = D[key][(m, "A")]
            n = int(r["n_item"])
            ok = int(r["一致正確"]) / n * 100
            disc = (int(r["分歧正確"]) + int(r["分歧答錯"])) / n * 100
            err = int(r["一致答錯"]) / n * 100
            left = 0
            for val, col in ((ok, STABLE_OK), (disc, DISCORD), (err, STABLE_ERR)):
                ax.barh(y, val, left=left, height=0.66, color=col, edgecolor="white", linewidth=0.8, zorder=2)
                left += val
            ax.text(101.5, y, f"{err:.1f}", fontsize=7.2, color=INK, va="center", clip_on=False)
        style(ax)
        ax.grid(False)
        ax.set_xlim(0, 100)
        ax.set_xticks([0, 50, 100])
        ax.set_xlabel(t["items"], fontsize=8, color=INK2)
    setup_rows(a, rows, heads, bottom, {}, t["tiers"])
    b.tick_params(axis="y", labelleft=False)
    a.set_title("A  " + t["p1"], fontsize=9, fontweight="bold", color=INK, loc="left", pad=4)
    b.set_title("B  " + t["p2"], fontsize=9, fontweight="bold", color=INK, loc="left", pad=4)
    c.set_title("C", fontsize=9, fontweight="bold", color=INK, loc="left", pad=4)

    for rowset, col, mk, ms, label in ((D["s3"], PERIOD1, "o", 5, t["p1"]), (D["s326"], PERIOD2, "D", 4.6, t["p2"])):
        rs = sorted(rowset, key=lambda r: -int(r["k_mode"]))
        rs = [r for r in rs if int(r["k_mode"]) >= 2]
        xs = [int(r["k_mode"]) for r in rs]
        ys = [float(r["single_acc"]) for r in rs]
        c.plot(xs, ys, color=col, linewidth=1.6, marker=mk, markersize=ms, label=label, zorder=3)
    c.axhline(25, color=INK2, linewidth=0.9, zorder=1)
    c.text(4.98, 26.5, t["guess"], fontsize=7.2, color=INK2, va="bottom", ha="left")
    c.set_xlim(5.2, 1.8)
    c.set_xticks([5, 4, 3, 2])
    c.set_ylim(0, 100)
    for s in ("top", "right"):
        c.spines[s].set_visible(False)
    c.spines["left"].set_color(AXIS)
    c.spines["bottom"].set_color(AXIS)
    c.tick_params(colors=INK2, labelsize=8, length=0)
    c.grid(axis="y", color=GRID, linewidth=0.6)
    c.set_axisbelow(True)
    c.set_xlabel(t["k"], fontsize=8, color=INK2)
    c.set_ylabel(t["acc_k"], fontsize=8, color=INK2)
    c.legend(frameon=False, fontsize=7.8, loc="upper right")
    fig.legend(handles=[Patch(color=STABLE_OK, label=t["stable_ok"]), Patch(color=DISCORD, label=t["discord"]),
                        Patch(color=STABLE_ERR, label=t["stable_err"])],
               loc="outside lower center", ncol=3, frameon=False, fontsize=7.8)
    save(fig, f"fig4_{lang}.png")


FLOW_TXT = {
    "zh": dict(
        h1="主要題庫：2024 與 2025 年考試", h2="驗證：2026 年考試",
        a1="公布 200 題\n排除含圖題目 8 題", a2="公布 100 題\n排除含圖題目 1 題",
        b1="納入 192 題\n（2024 年 97 題、2025 年 95 題）", b2="納入 99 題",
        c1="9 個模型（3 廠商 × 3 層級）\n條件 A、B × 每題 5 次", c2="8 個共同模型 + gemini-3.8-flash\n條件 A、B × 每題 5 次",
        d1="17,280 則回應（2026 年 9 月 1–5 日）\n另有選項重排 5,184 則（條件 A，每題 3 次）",
        d2="8,910 則回應（2026 年 10 月 25 日）\ngemini-3.8-flash 另答 2024–2025 年題目 1,920 則",
        e1="解析程式判定 {main_parser} 則\n人工判定 {main_manual} 則；空回應 {main_empty} 則",
        e2="解析程式判定 {val_parser} 則\n人工判定 {val_manual} 則；空回應 {val_empty} 則",
        f1="主要分析", f2="單獨分析，不與主要題庫合併\n跨期比較限八個共同模型、條件 A",
        s="兩個回合共同程序：截斷回應依統一規則人工覆核；自動擷取以盲判稽核估計可靠度",
        x="收集但未納入分析：第一版條件 B 6,778 則；英文 system prompt 條件 8,640 則",
    ),
    "en": dict(
        h1="Main item bank: 2024 and 2025 examinations", h2="Validation: 2026 examination",
        a1="200 items released\n8 items with images excluded", a2="100 items released\n1 item with an image excluded",
        b1="192 items included\n(97 from 2024, 95 from 2025)", b2="99 items included",
        c1="9 models (3 vendors × 3 tiers)\nConditions A and B × 5 attempts per item",
        c2="8 common models + gemini-3.8-flash\nConditions A and B × 5 attempts per item",
        d1="17,280 responses (September 1-5, 2026)\nPlus 5184 option-order responses\n(condition A, 3 attempts per item)",
        d2="8910 responses (October 25, 2026)\ngemini-3.8-flash also answered 2024-2025\nitems (1920 responses)",
        e1="Parser resolved {main_parser}\nManual verdict {main_manual}; empty {main_empty}",
        e2="Parser resolved {val_parser}\nManual verdict {val_manual}; empty {val_empty}",
        f1="Primary analysis", f2="Analyzed separately, not pooled with the main bank\nComparisons across periods: 8 common models, condition A",
        s="Both runs: truncated responses reviewed under one rule; automated extraction assessed by blinded audit",
        x="Collected but not analyzed: first-version condition B, 6778 responses; English system prompt condition, 8640 responses",
    ),
}


def fig1(lang):
    x = FLOW_TXT[lang]
    fig, ax = plt.subplots(figsize=(7.4, 6.9), layout="constrained")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    w = 0.46
    cols = ((0.015, PERIOD1, "1"), (0.525, PERIOD2, "2"))
    # (鍵, 上緣, 高度)
    spec = [("a", 0.925, 0.075), ("b", 0.81, 0.075), ("c", 0.695, 0.075), ("d", 0.58, 0.105),
            ("e", 0.435, 0.075), ("f", 0.32, 0.075)]
    fs = 8.3 if lang == "zh" else 7.9
    for cx, col, n in cols:
        ax.text(cx, 0.945, x[f"h{n}"], fontsize=9.2, fontweight="bold", color=INK, va="bottom")
        ax.plot([cx, cx + w], [0.937, 0.937], color=col, linewidth=2.2, solid_capstyle="butt")
        prev_bottom = None
        for key, top, h in spec:
            ax.add_patch(FancyBboxPatch((cx, top - h), w, h, boxstyle="round,pad=0,rounding_size=0.008",
                                        facecolor="white", edgecolor=AXIS, linewidth=0.9))
            s = x[f"{key}{n}"].format(**{k: count(v, lang) for k, v in FLOW.items()})
            ax.text(cx + w / 2, top - h / 2, s, ha="center", va="center", fontsize=fs, color=INK, linespacing=1.35)
            if prev_bottom is not None:
                ax.annotate("", xy=(cx + w / 2, top), xytext=(cx + w / 2, prev_bottom),
                            arrowprops=dict(arrowstyle="-|>", color=INK2, linewidth=0.9, shrinkA=0, shrinkB=0))
            prev_bottom = top - h
    for y0, h, s, fc in ((0.165, 0.055, x["s"], BAND), (0.09, 0.055, x["x"], "white")):
        ax.add_patch(FancyBboxPatch((0.015, y0), 0.97, h, boxstyle="round,pad=0,rounding_size=0.008",
                                    facecolor=fc, edgecolor=AXIS, linewidth=0.9))
        ax.text(0.5, y0 + h / 2, s, ha="center", va="center", fontsize=fs - 0.2, color=INK2)
    ax.set_ylim(0.08, 1.0)
    save(fig, f"fig1_{lang}.png")


def main():
    plt.rcParams.update({
        "font.family": ["Arial", "Microsoft JhengHei"],
        "axes.unicode_minus": True,
        "svg.fonttype": "none",
    })
    for lang in ("zh", "en"):
        fig1(lang)
        fig2(lang)
        fig3(lang)
        fig4(lang)
    print("寫入", OUT)


if __name__ == "__main__":
    main()
