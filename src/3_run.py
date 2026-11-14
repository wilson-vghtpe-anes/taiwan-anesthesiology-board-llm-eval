#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
3_run.py — API 施測 runner

管線順序:
    0_extract*.py  →  1_corpus.py  →  2_prompt.py  →  3_run.py  →  4_score.py …

用法:
    # 規模與成本試算，不呼叫 API
    python src/3_run.py --dry-run

    # 冒煙測試：1 個模型、3 題、1 回合、3 條件
    python src/3_run.py --models claude-opus-5 --limit 3 --rounds 1

    # 正式施測
    python src/3_run.py

    # 選項擾動輪（協定 §10.2 的主要穩健性檢查）
    python src/3_run.py --shuffle-seed 1 --conditions A --out out/responses_shuffled.jsonl

金鑰:
    從環境變數讀取 ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY；
    若未設定，會自動載入專案根目錄的 .env（見 .env.example）。
    切勿把金鑰寫進 config.yaml、提交進版控，或貼進對話——它會留在紀錄裡。

設計要點:
    * 每題一個獨立請求，不攜帶任何對話歷史。這是本研究相對於
      Wang 等人「人工貼入網頁介面」最關鍵的差異：網頁介面中前一題
      會污染後一題的脈絡。
    * 每回合重新隨機化題序（種子 = round），避免順序效應。
      題序不影響作答（請求彼此獨立），但保留隨機化以符合協定。
    * 斷點續跑：以 (model, condition, round, item_id, shuffle_seed)
      為唯一鍵，已完成者跳過。2 萬次呼叫必然會遇到中斷。
    * thinking / temperature 一律不覆寫，使用各模型預設（協定決策 A）。
    * 每筆紀錄保存完整參數、用量、延遲、UTC 時間戳與模型回傳的
      實際模型識別碼，供論文的可重現性揭露。
"""

import argparse
import importlib.util
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path=None):
    """把專案根目錄的 .env 讀進 os.environ（不覆蓋已存在的變數）。

    刻意不依賴 python-dotenv，少一個相依套件。
    .env 必須列入 .gitignore，且永遠不要把金鑰貼進對話或提交進版控。
    """
    path = Path(path or ROOT / ".env")
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


load_env_file()


def load_prompt_module():
    """2_prompt.py 的模組名以數字開頭，無法用一般 import。"""
    spec = importlib.util.spec_from_file_location(
        "prompt_mod", Path(__file__).with_name("2_prompt.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P = load_prompt_module()


def is_daily_quota(exc):
    """是否為『每日配額用罄』。與每分鐘限流不同，這種錯誤重試無用，
    必須立刻停止該模型的所有後續請求，否則會空轉出上千筆失敗紀錄。"""
    m = str(exc)
    return "429" in m and ("per_day" in m or "PerDay" in m or "per day" in m)


# ---------------------------------------------------------------- 供應商呼叫
class Caller:
    """封裝兩家 SDK 的差異，對外只暴露 call(spec, model_cfg) -> dict。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._anthropic = None
        self._openai = None
        self._google = None
        self._lock = threading.Lock()

    def _get_anthropic(self):
        with self._lock:
            if self._anthropic is None:
                import anthropic
                key = os.environ.get("ANTHROPIC_API_KEY")
                if not key:
                    raise RuntimeError("未設定環境變數 ANTHROPIC_API_KEY")
                kw = dict(api_key=key,
                          timeout=self.cfg["runtime"]["timeout_seconds"],
                          max_retries=self.cfg["runtime"]["max_retries"])
                # identity-linked 金鑰（新式）必須指明 workspace，
                # 否則一律 400。workspace-scoped 金鑰則不需要。
                ws = os.environ.get("ANTHROPIC_WORKSPACE_ID")
                if ws:
                    kw["default_headers"] = {"anthropic-workspace-id": ws}
                self._anthropic = anthropic.Anthropic(**kw)
            return self._anthropic

    def _get_openai(self):
        with self._lock:
            if self._openai is None:
                import openai
                key = os.environ.get("OPENAI_API_KEY")
                if not key:
                    raise RuntimeError("未設定環境變數 OPENAI_API_KEY")
                self._openai = openai.OpenAI(
                    api_key=key,
                    timeout=self.cfg["runtime"]["timeout_seconds"],
                    max_retries=self.cfg["runtime"]["max_retries"])
            return self._openai

    def _get_google(self):
        with self._lock:
            if self._google is None:
                from google import genai
                key = (os.environ.get("GEMINI_API_KEY")
                       or os.environ.get("GOOGLE_API_KEY"))
                if not key:
                    raise RuntimeError("未設定環境變數 GEMINI_API_KEY")
                from google.genai import types as gtypes
                rt = self.cfg["runtime"]
                # 429/5xx 由 SDK 原生退避重試。Gemini 的 503
                # 「high demand」在尖峰時段頗常見，必須重試。
                self._google = genai.Client(
                    api_key=key,
                    http_options=gtypes.HttpOptions(
                        timeout=rt["timeout_seconds"] * 1000,
                        retry_options=gtypes.HttpRetryOptions(
                            attempts=rt["max_retries"],
                            http_status_codes=[429, 500, 502, 503, 504])))
            return self._google

    def call(self, spec, model_cfg, arm_cfg=None):
        max_tokens = self.cfg["sampling"]["max_tokens"]
        prov = model_cfg["provider"]
        if prov == "anthropic":
            return self._call_anthropic(spec, model_cfg, max_tokens, arm_cfg)
        if prov == "google":
            return self._call_google(spec, model_cfg, max_tokens)
        return self._call_openai(spec, model_cfg, max_tokens)

    def _call_anthropic(self, spec, model_cfg, max_tokens, arm_cfg=None):
        client = self._get_anthropic()
        payload = P.to_anthropic(spec)
        kwargs = dict(model=model_cfg["id"], max_tokens=max_tokens,
                      messages=payload["messages"])
        if "system" in payload:
            kwargs["system"] = payload["system"]
        # 主要臂不傳 temperature / thinking，使用模型預設（協定決策 A）。
        # 思考臂（arm=anthropic-thinking）明確開啟 extended thinking，
        # 用以分離「家族差異」與「有無推理」兩種效果。
        think = (arm_cfg or {}).get("thinking_by_model", {}).get(model_cfg["id"])
        if think:
            kwargs["thinking"] = dict(think)
        resp = client.messages.create(**kwargs)

        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        # 必須數「區塊個數」而非 .thinking 的字數：Claude 5 的思考內容
        # 是加密回傳的，.thinking 長度為 0，用長度判斷會把有思考誤判成沒有。
        thinking = sum(1 for b in resp.content
                       if getattr(b, "type", "") == "thinking")
        return {
            "text": text,
            "has_thinking_block": thinking > 0,
            "stop_reason": resp.stop_reason,
            "response_id": resp.id,
            "model_returned": resp.model,
            "usage": {"input": resp.usage.input_tokens,
                      "output": resp.usage.output_tokens},
        }

    def _call_google(self, spec, model_cfg, max_tokens):
        from google.genai import types
        client = self._get_google()
        payload = P.to_gemini(spec)
        gcfg = {"max_output_tokens": max_tokens}
        if "system_instruction" in payload:
            gcfg["system_instruction"] = (
                payload["system_instruction"]["parts"][0]["text"])
        # 不傳 temperature / thinking_level：使用模型預設（協定決策 A）
        resp = client.models.generate_content(
            model=model_cfg["id"],
            contents=payload["contents"],
            config=types.GenerateContentConfig(**gcfg))

        u = getattr(resp, "usage_metadata", None)
        thoughts = getattr(u, "thoughts_token_count", None) if u else None
        cands = getattr(resp, "candidates", None) or []
        finish = getattr(cands[0], "finish_reason", None) if cands else None
        return {
            "text": getattr(resp, "text", "") or "",
            "has_thinking_block": bool(thoughts or 0),
            "stop_reason": str(finish) if finish is not None else None,
            "response_id": getattr(resp, "response_id", None),
            "model_returned": getattr(resp, "model_version", None),
            "usage": {
                "input": getattr(u, "prompt_token_count", None) if u else None,
                # Gemini 的 candidates_token_count 不含思考 token，須自行相加
                "output": ((getattr(u, "candidates_token_count", 0) or 0)
                           + (thoughts or 0)) if u else None,
                "reasoning": thoughts},
        }

    def _call_openai(self, spec, model_cfg, max_tokens):
        client = self._get_openai()
        payload = P.to_openai(spec)
        # Responses API：system 走 instructions，其餘走 input
        instructions = None
        msgs = []
        for m in payload["messages"]:
            if m["role"] == "system":
                instructions = m["content"]
            else:
                msgs.append(m)
        kwargs = dict(model=model_cfg["id"], input=msgs,
                      max_output_tokens=max_tokens, store=False)
        if instructions:
            kwargs["instructions"] = instructions
        # 不傳 temperature / reasoning：使用模型預設（協定決策 A）
        resp = client.responses.create(**kwargs)

        usage = getattr(resp, "usage", None)
        out_details = getattr(usage, "output_tokens_details", None) if usage else None
        return {
            "text": getattr(resp, "output_text", "") or "",
            "has_thinking_block": bool(
                getattr(out_details, "reasoning_tokens", 0) or 0),
            "stop_reason": getattr(resp, "status", None),
            "response_id": getattr(resp, "id", None),
            "model_returned": getattr(resp, "model", None),
            "usage": {"input": getattr(usage, "input_tokens", None) if usage else None,
                      "output": getattr(usage, "output_tokens", None) if usage else None,
                      "reasoning": getattr(out_details, "reasoning_tokens", None)
                      if out_details else None},
        }


# ---------------------------------------------------------------- 任務組裝
def task_key(t):
    # arm 必須進入任務鍵：思考臂與主要臂同為條件 A，若不區分會撞號，
    # 導致續跑誤判成已完成。舊紀錄無此欄位，視為 default。
    return (f"{t['model']}|{t['condition']}|{t['round']}|{t['item_id']}"
            f"|{t['shuffle_seed']}|{t.get('arm', 'default')}")


def build_tasks(items, models, conditions, rounds, shuffle_seed, arm="default"):
    tasks = []
    for m in models:
        for cond in conditions:
            for rnd in range(1, rounds + 1):
                order = list(items)
                random.Random(f"order::{arm}::{m['id']}::{cond}::{rnd}").shuffle(order)
                for it in order:
                    tasks.append({
                        "model": m["id"], "provider": m["provider"],
                        "family": m["family"], "tier": m["tier"],
                        "condition": cond, "round": rnd,
                        "item_id": it["item_id"], "shuffle_seed": shuffle_seed,
                        "arm": arm,
                    })
    return tasks


def load_done(out_path):
    done = set()
    if not Path(out_path).exists():
        return done
    with open(out_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue          # 中斷時可能留下半行，忽略
            if r.get("ok"):
                done.add(task_key(r))
    return done


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser(description="API 施測 runner")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--models", nargs="*", help="只跑指定模型 id")
    ap.add_argument("--conditions", nargs="*", help="只跑指定條件")
    ap.add_argument("--rounds", type=int, help="覆寫回合數")
    ap.add_argument("--limit", type=int, help="只取前 N 題（冒煙測試用）")
    ap.add_argument("--arm", default="default",
                    help="施測臂（見 config.yaml 的 arms）；預設 default")
    ap.add_argument("--shuffle-seed", type=int, default=None,
                    help="選項擾動輪；None 表示原始選項順序")
    ap.add_argument("--out", help="覆寫輸出路徑")
    ap.add_argument("--corpus", help="覆寫題庫路徑（v3：115 年題庫 data/y115/corpus.jsonl）")
    ap.add_argument("--dry-run", action="store_true", help="只試算規模與成本")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(ROOT / args.config, encoding="utf-8"))
    items = [json.loads(l) for l in
             open(ROOT / (args.corpus or cfg["corpus"]), encoding="utf-8") if l.strip()]
    if args.limit:
        items = items[:args.limit]

    models = cfg["models"]
    if args.models:
        models = [m for m in models if m["id"] in args.models]
        missing = set(args.models) - {m["id"] for m in models}
        if missing:
            sys.exit(f"設定檔中沒有這些模型: {sorted(missing)}")
    conditions = args.conditions or cfg["conditions"]
    rounds = args.rounds or cfg["rounds"]
    out_path = ROOT / (args.out or cfg["out"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 原始回應檔設為唯讀；輸出到唯讀檔代表忘了指定 --out。批次一經送出就計費，
    # 等到 fetch 才因無法寫檔而失敗就太遲了，故在送出前擋下。
    if out_path.exists() and not os.access(out_path, os.W_OK):
        sys.exit(f"輸出檔 {out_path} 為唯讀（原始回應檔），請以 --out 指定新檔")

    arms = cfg.get("arms", {})
    if args.arm != "default" and args.arm not in arms:
        sys.exit(f"config.yaml 的 arms 中沒有 {args.arm!r}；"
                 f"可用: {sorted(arms) + ['default']}")
    arm_cfg = arms.get(args.arm, {})
    # 臂可自帶模型與條件範圍；命令列指定者優先
    if not args.models and arm_cfg.get("models"):
        models = [m for m in models if m["id"] in arm_cfg["models"]]
    if not args.conditions and arm_cfg.get("conditions"):
        conditions = [c for c in conditions if c in arm_cfg["conditions"]]

    tasks = build_tasks(items, models, conditions, rounds,
                        args.shuffle_seed, args.arm)
    done = load_done(out_path)
    todo = [t for t in tasks if task_key(t) not in done]

    print(f"題數      : {len(items)}")
    print(f"模型      : {[m['id'] for m in models]}")
    print(f"條件      : {conditions}   回合: {rounds}   "
          f"擾動種子: {args.shuffle_seed}")
    print(f"施測臂    : {args.arm}"
          + (f"   {arm_cfg.get('note', '')}" if arm_cfg else ""))
    print(f"任務總數  : {len(tasks)}   已完成: {len(done)}   待跑: {len(todo)}")

    if args.dry_run:
        # 以每題 700 input / 1500 output tokens 粗估；實際值由冒煙測試校正
        per_model = len(tasks) // max(len(models), 1)
        total = 0.0
        print("\n成本粗估（假設 700 in / 1500 out tokens，未計 Batch 五折）:")
        for m in models:
            c = (per_model * 700 / 1e6 * m["price_in"]
                 + per_model * 1500 / 1e6 * m["price_out"])
            total += c
            print(f"    {m['id']:<28} {per_model:>6} 次   約 US${c:,.2f}")
        print(f"    {'合計':<28} {len(tasks):>6} 次   約 US${total:,.2f}")
        print(f"    走 Batch API 約 US${total/2:,.2f}")
        return

    items_by_id = {it["item_id"]: it for it in items}
    models_by_id = {m["id"]: m for m in models}
    caller = Caller(cfg)
    write_lock = threading.Lock()
    counters = {"ok": 0, "err": 0, "quota_skipped": 0}
    quota_stop = {}
    started = time.time()

    def run_one(t):
        item = items_by_id[t["item_id"]]
        spec = P.build_prompt(item, t["condition"], ROOT / "data",
                              shuffle_seed=t["shuffle_seed"], embed_images=True)
        rec = dict(t)
        rec.update({
            "utc": datetime.now(timezone.utc).isoformat(),
            "system_version": spec["system_version"],
            "label_map": spec["label_map"],
            "n_options": item["n_options"],
            "sampling_mode": cfg["sampling"]["mode"],
            "max_tokens": cfg["sampling"]["max_tokens"],
            "arm_params": arm_cfg.get("thinking_by_model", {}).get(t["model"]),
        })
        if quota_stop.get(t["model"]):
            counters["quota_skipped"] += 1
            return None                    # 該模型今日配額已滿，直接跳過
        t0 = time.time()
        try:
            out = caller.call(spec, models_by_id[t["model"]], arm_cfg)
            rec.update(out)
            rec["ok"] = True
        except Exception as exc:
            if is_daily_quota(exc):
                with write_lock:
                    if not quota_stop.get(t["model"]):
                        quota_stop[t["model"]] = True
                        print(f"\n  [{t['model']}] 每日配額用罄，停止該模型今日的後續請求")
                counters["quota_skipped"] += 1
                return None                # 不寫入失敗紀錄，避免污染檔案
            rec["ok"] = False
            rec["error"] = f"{type(exc).__name__}: {exc}"
        rec["latency_s"] = round(time.time() - t0, 2)

        with write_lock:
            with open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            counters["ok" if rec["ok"] else "err"] += 1
            n = counters["ok"] + counters["err"]
            if n % 25 == 0 or n == len(todo):
                rate = n / max(time.time() - started, 1e-6)
                eta = (len(todo) - n) / max(rate, 1e-6)
                print(f"  {n}/{len(todo)}  成功 {counters['ok']} "
                      f"失敗 {counters['err']}  {rate:.1f}/s  剩餘 ~{eta/60:.1f} 分")
        return rec["ok"]

    # 依供應商分流，各自套用並行度上限
    by_provider = {}
    for t in todo:
        by_provider.setdefault(t["provider"], []).append(t)

    print()
    threads = []
    for provider, plist in by_provider.items():
        conc = cfg["runtime"]["concurrency"].get(provider, 4)

        def worker(plist=plist, conc=conc):
            with ThreadPoolExecutor(max_workers=conc) as ex:
                futs = [ex.submit(run_one, t) for t in plist]
                for _ in as_completed(futs):
                    pass

        th = threading.Thread(target=worker)
        th.start()
        threads.append(th)
    for th in threads:
        th.join()

    print(f"\n完成: 成功 {counters['ok']}  失敗 {counters['err']}"
          + (f"  因配額跳過 {counters['quota_skipped']}"
             if counters["quota_skipped"] else ""))
    if quota_stop:
        print(f"今日配額用罄: {sorted(quota_stop)} —— 明日重跑同一道指令即可接續")
    print(f"耗時: {(time.time()-started)/60:.1f} 分")
    print(f"已寫出: {out_path}")
    if counters["err"]:
        print("失敗者可直接重跑本指令，已完成的會自動跳過。")


if __name__ == "__main__":
    main()
