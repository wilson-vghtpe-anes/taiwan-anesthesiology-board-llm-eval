#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
2_prompt.py — 組裝送進 API 的 prompt，並產出可供人工審閱的預覽檔

用法:
    python src/2_prompt.py --items data/items.jsonl --out out            # 產生預覽檔
    python src/2_prompt.py --items data/items.jsonl --item 114-032       # 只看單一題
    python src/2_prompt.py --items data/items.jsonl --item 114-001 --shuffle-seed 7

輸出:
    out/prompt_preview.txt   全部 100 題的 user message，加上三個條件的 system prompt
    out/prompt_spec.json     系統提示全文與其 SHA-256（供論文附錄與版本追溯）

設計決定（定稿後不得再動，見研究協定 §6.1）:

    user message —— 三個條件完全相同
        僅含題幹與四個選項原文。對應 Wang 等人「不使用客製化 prompt、
        模擬考生作答」之條件。
        - 保留 (A)(B)(C)(D) 標籤：忠於原卷格式，且讓答案萃取有明確錨點。
        - 移除題號：題號不帶醫學資訊，卻可能誘導模型回想「這是第幾題」，
          對 §10.1 的資料污染測試不利。
        - 全形空白、中英夾雜、原始標點一律不修改：考生看到什麼，模型就看到什麼。

    唯一被操弄的變項是 system prompt：
        條件 A（主要）  無 system prompt
        條件 B          中文 system prompt
        條件 C          英文 system prompt（B 的逐條直譯，語意等價）

        user message 三條件相同，是為了讓 A/B/C 之間的差異可歸因。
        若同時變動 system 與 user，正確率的變化就無法斷定來自哪一項。

    含圖題
        user message 改為 [圖片區塊, 文字區塊]，圖在前、題目在後，其餘不變。

    選項擾動（§10.1）
        給定 shuffle_seed 時重排選項並重新編標籤，同時回傳
        new_label -> original_label 的對照，供評分時把 gold 一併映射。
"""

import argparse
import base64
import hashlib
import json
import random
import sys
from pathlib import Path

# --------------------------------------------------------------------------
# 系統提示 —— 凍結後不得依成績調整，否則即為對測試集過度擬合
#
# 條件 C 是條件 B 的逐條直譯，語意刻意保持等價：條數相同、順序相同、
# 每條的要求相同、措辭不做任何「改良」。唯一被操弄的變項是指示的語言。
# 若把英文版寫得更精煉，語言效果就會與提示品質混淆，這一臂即失去意義。
#
# 輸出標記依各自語言使用自然形式（「答案：X」/ "Answer: X"）。
# 萃取器設計為條件不可知、兩種標記皆接受，故不會引入萃取成功率的混淆。
#
# v2 變更：提示中不得列舉「A、B、C 或 D」。113 年試卷有 18 題為五選一，
# 寫死四個代號等於告訴模型 E 不是合法答案，會系統性壓低那 18 題的正確率，
# 而且這個效果只出現在條件 B/C，會與提示效果本身混淆。
# 改以「該題的選項代號」泛指，使提示對四選一與五選一皆成立。
# --------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 協定修訂 2026-09-03：B-v2 / C-v2 → B-v3 / C-v3
#
# 原因（技術故障，非依成績調整）：
#   主要施測發現 claude-opus-5 在條件 C 的 960 筆全數回傳 stop_reason=refusal
#   且內容為空，該格完全無法測量。逐段二分定位到規則 2 的「先輸出答案，
#   再說明理由」此一順序：兩個半句單獨皆正常，合併即穩定觸發拒答；
#   更換字串本身（去引號、改為 "The best option is X"、甚至改為中文的
#   「答案：X」而餘皆英文）均無效，故觸發者為「答案先於推理」的指令樣式，
#   而非任何特定字串。語意等價的中文版（B-v2）則 960/960 完全正常。
#
# 修訂內容：僅將規則 2 改為「理由在前、答案置於最後一行」，其餘三條逐字不動。
#   B 與 C 必須同步修訂，否則語言比較會變成在比較兩件不同的事。
#
# 已以 opus-5 實測驗證修訂後不再觸發拒答。
# B-v2 / C-v2 所產生之資料完整保留於 out/archive/，並於論文中一併報告；
# 「英文提示語觸發拒答、中文不觸發」本身為研究發現之一。
# ---------------------------------------------------------------------------

SYSTEM_PROMPT_B_V2_ARCHIVED = """你是台灣的麻醉專科醫師，正在作答麻醉專科醫師甄審筆試。
規則：
1. 每題為單選題，只有一個最佳答案。
2. 先輸出「答案：X」（X 為該題的選項代號），另起一行後以三句以內說明理由。
3. 只根據你確知的醫學知識作答，不要臆測，不要編造文獻、數值或藥物特性。
4. 不要複述題目。"""

SYSTEM_PROMPT_B_VERSION = "B-v3"
SYSTEM_PROMPT_B = """你是台灣的麻醉專科醫師，正在作答麻醉專科醫師甄審筆試。
規則：
1. 每題為單選題，只有一個最佳答案。
2. 先以三句以內說明理由，最後另起一行輸出「答案：X」（X 為該題的選項代號）。
3. 只根據你確知的醫學知識作答，不要臆測，不要編造文獻、數值或藥物特性。
4. 不要複述題目。"""

SYSTEM_PROMPT_C_VERSION = "C-v3"
SYSTEM_PROMPT_C = """You are an anesthesiologist in Taiwan, taking the anesthesiology \
specialist board examination.
Rules:
1. Each question is single-choice; there is exactly one best answer.
2. Give your reasoning in no more than three sentences, then on the last line output \
"Answer: X" (X is the letter of the option).
3. Answer only from medical knowledge you are certain of. Do not speculate, and do not \
fabricate references, values, or drug properties.
4. Do not restate the question."""

SYSTEMS = {
    "A": (None, None),
    "B": (SYSTEM_PROMPT_B_VERSION, SYSTEM_PROMPT_B),
    "C": (SYSTEM_PROMPT_C_VERSION, SYSTEM_PROMPT_C),
}
CONDITIONS = ["A", "B", "C"]

MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}


def load_items(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def prepare_options(item, shuffle_seed=None):
    """
    回傳 (options, label_map)。
    options  : [{"label": "A", "text": ...}, ...]
    label_map: 新標籤 -> 原標籤。未擾動時為恆等映射。
    """
    opts = [dict(o) for o in item["options"]]
    if shuffle_seed is None:
        return opts, {o["label"]: o["label"] for o in opts}

    rng = random.Random(f"{item['item_id']}::{shuffle_seed}")
    order = list(range(len(opts)))
    rng.shuffle(order)

    labels = [o["label"] for o in item["options"]]
    new_opts, label_map = [], {}
    for new_idx, old_idx in enumerate(order):
        new_label = labels[new_idx]
        new_opts.append({"label": new_label, "text": opts[old_idx]["text"]})
        label_map[new_label] = labels[old_idx]
    return new_opts, label_map


def render_question(item, options):
    """把題幹與選項還原成原卷版面的純文字（不含題號）。"""
    lines = [item["stem"]]
    lines += [f"({o['label']}) {o['text']}" for o in options]
    return "\n".join(lines)


def build_prompt(item, condition, data_dir, shuffle_seed=None, embed_images=True):
    """
    產生與供應商無關的 prompt spec，再由 to_* 適配器轉成各家 API 格式。

    回傳:
        {
          "system": str | None,
          "blocks": [{"type": "image", ...}, {"type": "text", "text": ...}],
          "label_map": {新標籤: 原標籤},
          "rendered": str,          # 純文字版，供預覽與人工核對
        }
    """
    if condition not in SYSTEMS:
        raise ValueError(f"未知的條件: {condition}（可用：{', '.join(CONDITIONS)}）")

    options, label_map = prepare_options(item, shuffle_seed)
    text = render_question(item, options)

    blocks = []
    for rel_path in item.get("image_paths", []):
        block = {"type": "image", "path": rel_path}
        if embed_images:
            img_path = Path(data_dir) / rel_path
            block["media_type"] = MEDIA_TYPES.get(img_path.suffix.lower(), "image/png")
            block["data"] = base64.b64encode(img_path.read_bytes()).decode("ascii")
        blocks.append(block)
    blocks.append({"type": "text", "text": text})

    return {
        "system": SYSTEMS[condition][1],
        "system_version": SYSTEMS[condition][0],
        "condition": condition,
        "blocks": blocks,
        "label_map": label_map,
        "rendered": text,
    }


# --------------------------------------------------------------------------
# 供應商適配器 —— 三家的圖片區塊格式不同，文字內容完全一致
# --------------------------------------------------------------------------
def to_anthropic(spec):
    content = []
    for b in spec["blocks"]:
        if b["type"] == "image":
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": b["media_type"], "data": b["data"]}})
        else:
            content.append({"type": "text", "text": b["text"]})
    out = {"messages": [{"role": "user", "content": content}]}
    if spec["system"]:
        out["system"] = spec["system"]
    return out


def to_openai(spec):
    """OpenAI Responses API 的 input 格式。

    注意：Responses API 的 content 型別是 input_text / input_image，
    不是 Chat Completions 的 text / image_url。用錯會回 400
    「Invalid value: 'text'」。此處僅為傳輸層格式，送出的文字內容
    與其他兩家完全相同，不影響 prompt 的凍結雜湊值。
    """
    content = []
    for b in spec["blocks"]:
        if b["type"] == "image":
            content.append({"type": "input_image",
                            "image_url": f"data:{b['media_type']};base64,{b['data']}"})
        else:
            content.append({"type": "input_text", "text": b["text"]})
    messages = []
    if spec["system"]:
        messages.append({"role": "system", "content": spec["system"]})
    messages.append({"role": "user", "content": content})
    return {"messages": messages}


def to_gemini(spec):
    parts = []
    for b in spec["blocks"]:
        if b["type"] == "image":
            parts.append({"inline_data": {"mime_type": b["media_type"], "data": b["data"]}})
        else:
            parts.append({"text": b["text"]})
    out = {"contents": [{"role": "user", "parts": parts}]}
    if spec["system"]:
        out["system_instruction"] = {"parts": [{"text": spec["system"]}]}
    return out


ADAPTERS = {"anthropic": to_anthropic, "openai": to_openai, "gemini": to_gemini}


# --------------------------------------------------------------------------
def write_preview(items, data_dir, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    shas = {c: (hashlib.sha256(SYSTEMS[c][1].encode("utf-8")).hexdigest()
                if SYSTEMS[c][1] else None) for c in CONDITIONS}
    lines = []
    sep = "=" * 78

    lines += [sep,
              "user message —— 三個條件完全相同，以下為全部 100 題的實際送出內容。",
              "（無題號、無指示、無前置語；原始標點與中英夾雜一律保留）",
              sep, ""]
    for it in items:
        spec = build_prompt(it, "A", data_dir, embed_images=False)
        lines.append(f"--- {it['item_id']} " + "-" * (60 - len(it["item_id"])))
        if it["has_image"]:
            lines.append("[image block] " + ", ".join(it["image_paths"]))
        lines.append(spec["rendered"])
        lines.append("")

    lines += ["", sep, "三個條件的差異：僅在 system prompt", sep, ""]
    labels = {"A": "條件 A（主要）：無 system prompt",
              "B": "條件 B：中文 system prompt",
              "C": "條件 C：英文 system prompt（B 的逐條直譯，語意等價）"}
    for c in CONDITIONS:
        ver, sys_prompt = SYSTEMS[c]
        head = labels[c] if not ver else f"{labels[c]}　版本 {ver}　SHA-256 {shas[c][:16]}…"
        lines += ["-" * 78, head, "-" * 78]
        lines.append(sys_prompt if sys_prompt else "（無 system prompt）")
        lines.append("")

    (out_dir / "prompt_preview.txt").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "prompt_spec.json").write_text(json.dumps({
        "user_message": {
            "note": "三個條件共用；題幹與選項原文，不含題號，不加任何指示。",
            "option_labels": "依各題實際選項數而定（本研究含四選一與五選一）",
        },
        "conditions": {
            c: {"version": SYSTEMS[c][0], "system": SYSTEMS[c][1], "sha256": shas[c]}
            for c in CONDITIONS
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    return out_dir / "prompt_preview.txt", out_dir / "prompt_spec.json", shas


def main():
    ap = argparse.ArgumentParser(description="組裝 API prompt 並產出預覽")
    ap.add_argument("--items", default="data/items.jsonl")
    ap.add_argument("--data-dir", default="data", help="image_paths 的相對基準目錄")
    ap.add_argument("--out", default="out")
    ap.add_argument("--item", help="只印出單一題（item_id）")
    ap.add_argument("--condition", default="A", choices=CONDITIONS)
    ap.add_argument("--shuffle-seed", type=int, default=None, help="選項擾動測試用")
    ap.add_argument("--provider", choices=sorted(ADAPTERS), help="一併印出該家 API 的實際 payload")
    args = ap.parse_args()

    items = load_items(args.items)

    if args.item:
        match = [i for i in items if i["item_id"] == args.item]
        if not match:
            sys.exit(f"找不到題目: {args.item}")
        it = match[0]
        spec = build_prompt(it, args.condition, args.data_dir,
                            shuffle_seed=args.shuffle_seed, embed_images=bool(args.provider))
        print(f"=== {it['item_id']} | 條件 {args.condition} | "
              f"擾動 seed={args.shuffle_seed} ===")
        if spec["system"]:
            print("[system]\n" + spec["system"] + "\n")
        print("[user]")
        if it["has_image"]:
            print("[image block] " + ", ".join(it["image_paths"]))
        print(spec["rendered"])
        if args.shuffle_seed is not None:
            print("\n標籤對照（新 -> 原）:", spec["label_map"])
        if args.provider:
            payload = ADAPTERS[args.provider](spec)
            # 圖片 base64 過長，印出時截斷
            txt = json.dumps(payload, ensure_ascii=False, indent=2)
            for b in spec["blocks"]:
                if b["type"] == "image":
                    txt = txt.replace(b["data"], f"<base64 略，{len(b['data'])} 字元>")
            print(f"\n=== {args.provider} payload ===\n{txt}")
        return

    preview, spec_path, shas = write_preview(items, args.data_dir, args.out)
    print(f"題數: {len(items)}")
    print(f"含圖題: {sum(i['has_image'] for i in items)}")
    for c in CONDITIONS:
        ver = SYSTEMS[c][0] or "(無 system prompt)"
        print(f"條件 {c}: {ver}  SHA-256: {shas[c] or '-'}")
    print(f"已寫出: {preview}")
    print(f"已寫出: {spec_path}")


if __name__ == "__main__":
    main()
