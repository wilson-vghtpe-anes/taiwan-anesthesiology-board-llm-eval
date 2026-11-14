#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
3_batch.py — 以三家的 Batch API 施測（單價五折）

管線順序:
    0_extract*.py → 1_corpus.py → 2_prompt.py → 3_run.py / 3_batch.py → 4_score.py

用法:
    python src/3_batch.py submit              # 送出，印出批次編號
    python src/3_batch.py status              # 查進度
    python src/3_batch.py fetch               # 取回結果，寫入 responses.jsonl
    python src/3_batch.py status --watch 300  # 每 5 分鐘輪詢一次直到全部結束

    # 冒煙測試（小批）
    python src/3_batch.py submit --limit 2 --rounds 1 --out out/smoke_batch.jsonl

為什麼要有這支:
    Batch API 在三家都是即時價的五折，代價是最長 24 小時的延遲。
    本研究沒有時效性，25,920 次呼叫可省約 US$75。

與 3_run.py 的關係:
    輸出格式完全相同（含 ok 欄位與同一組任務鍵），因此兩者可混用：
    批次若有部分失敗，直接跑 3_run.py 就會把缺口補上，已完成的自動跳過。

設計要點:
    * 一個模型一個批次。理由有三：Google 的 inline 請求有 20MB 上限；
      分開後單一模型出問題不會拖垮其他八個；進度也看得比較細。
    * custom_id 一律用短序號（r000123），因為 Anthropic 限 64 字元且
      只允許英數與 _-，而任務鍵含 | 與句點。序號對應的完整任務存在
      out/batch_tasks/*.jsonl，fetch 時再合併回來。
    * Google 的 inline batch 沒有 custom_id，只能靠順序對應，
      故 fetch 時會斷言回應筆數與送出筆數相同，不同就中止。
    * 送出時就把 prompt 組好並記下 label_map / system_version，
      確保 submit 與 fetch 之間即使改了設定也不會錯配。
"""

import argparse
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).with_name(filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = _load("run_mod", "3_run.py")      # 沿用 build_tasks / task_key / load_done / load_env_file
P = _load("prompt_mod", "2_prompt.py")

STATE = ROOT / "out" / "batches.json"
TASKDIR = ROOT / "out" / "batch_tasks"


# ---------------------------------------------------------------- 用戶端
def anthropic_client():
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("未設定環境變數 ANTHROPIC_API_KEY")
    kw = {"api_key": key, "timeout": 600.0}
    ws = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    if ws:
        kw["default_headers"] = {"anthropic-workspace-id": ws}
    return anthropic.Anthropic(**kw)


def openai_client():
    import openai
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("未設定環境變數 OPENAI_API_KEY")
    return openai.OpenAI(api_key=key, timeout=600.0)


def google_client():
    from google import genai
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("未設定環境變數 GEMINI_API_KEY")
    return genai.Client(api_key=key)


# 用單例快取。若寫成 google_client().batches.create(...)，client 只是暫時
# 物件，取得 .batches 後就失去參照，CPython 可能在請求送出前回收它並關閉
# 底層 httpx，導致 "Cannot send a request, as the client has been closed"。
_CLIENTS = {}


def client_for(provider):
    if provider not in _CLIENTS:
        _CLIENTS[provider] = {"anthropic": anthropic_client,
                              "openai": openai_client,
                              "google": google_client}[provider]()
    return _CLIENTS[provider]


# ---------------------------------------------------------------- 送出
def submit_anthropic(model_id, specs, max_tokens, arm_cfg=None):
    reqs = []
    for cid, spec in specs:
        payload = P.to_anthropic(spec)
        params = {"model": model_id, "max_tokens": max_tokens,
                  "messages": payload["messages"]}
        if "system" in payload:
            params["system"] = payload["system"]
        # 與 3_run.py 一致：主要臂不傳 temperature / thinking（協定決策 A）；
        # 思考臂明確開啟 extended thinking。
        think = (arm_cfg or {}).get("thinking_by_model", {}).get(model_id)
        if think:
            params["thinking"] = dict(think)
        reqs.append({"custom_id": cid, "params": params})
    b = client_for("anthropic").messages.batches.create(requests=reqs)
    return b.id


def submit_openai(model_id, specs, max_tokens, arm_cfg=None):
    client = client_for("openai")
    TASKDIR.mkdir(parents=True, exist_ok=True)
    path = TASKDIR / f"openai_{model_id}_{int(time.time())}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for cid, spec in specs:
            payload = P.to_openai(spec)
            instructions, msgs = None, []
            for m in payload["messages"]:
                if m["role"] == "system":
                    instructions = m["content"]
                else:
                    msgs.append(m)
            body = {"model": model_id, "input": msgs,
                    "max_output_tokens": max_tokens, "store": False}
            if instructions:
                body["instructions"] = instructions
            f.write(json.dumps({"custom_id": cid, "method": "POST",
                                "url": "/v1/responses", "body": body},
                               ensure_ascii=False) + "\n")
    with path.open("rb") as fh:
        up = client.files.create(file=fh, purpose="batch")
    # files.create 回傳時檔案可能還在處理中，立刻建批次會得到
    # 「Cannot find file ...」而讓整個批次 validation 失敗。必須等到
    # status == processed 再送。
    for _ in range(60):
        f = client.files.retrieve(up.id)
        if f.status == "processed":
            break
        if f.status == "error":
            raise RuntimeError(f"檔案處理失敗: {up.id} {f.status_details}")
        time.sleep(2)
    else:
        raise RuntimeError(f"檔案 {up.id} 逾時仍未處理完成")
    b = client.batches.create(input_file_id=up.id, endpoint="/v1/responses",
                              completion_window="24h")
    return b.id


def submit_google(model_id, specs, max_tokens, arm_cfg=None):
    from google.genai import types as gt
    src = []
    for _cid, spec in specs:
        payload = P.to_gemini(spec)
        gcfg = {"max_output_tokens": max_tokens}
        if "system_instruction" in payload:
            gcfg["system_instruction"] = (
                payload["system_instruction"]["parts"][0]["text"])
        src.append(gt.InlinedRequest(
            model=model_id, contents=payload["contents"],
            # metadata 會原樣回傳（2026-09-03 實測），是唯一可靠的對應依據。
            # 絕不可靠順序：Google 的 inlined_responses 不保證依送出順序回傳。
            metadata={"custom_id": _cid},
            config=gt.GenerateContentConfig(**gcfg)))
    job = client_for("google").batches.create(model=model_id, src=src)
    return job.name


SUBMITTERS = {"anthropic": submit_anthropic, "openai": submit_openai,
              "google": submit_google}


# ---------------------------------------------------------------- 解析回應
def parse_anthropic(msg):
    text = "".join(b.text for b in msg.content
                   if getattr(b, "type", "") == "text")
    thinking = sum(1 for b in msg.content if getattr(b, "type", "") == "thinking")
    return {"text": text, "has_thinking_block": thinking > 0,
            "stop_reason": msg.stop_reason, "response_id": msg.id,
            "model_returned": msg.model,
            "usage": {"input": msg.usage.input_tokens,
                      "output": msg.usage.output_tokens}}


def parse_openai(body):
    out = body.get("output") or []
    text = "".join(c.get("text", "")
                   for blk in out if blk.get("type") == "message"
                   for c in (blk.get("content") or [])
                   if c.get("type") == "output_text")
    usage = body.get("usage") or {}
    det = usage.get("output_tokens_details") or {}
    return {"text": text,
            "has_thinking_block": bool(det.get("reasoning_tokens") or 0),
            "stop_reason": body.get("status"), "response_id": body.get("id"),
            "model_returned": body.get("model"),
            "usage": {"input": usage.get("input_tokens"),
                      "output": usage.get("output_tokens"),
                      "reasoning": det.get("reasoning_tokens")}}


def parse_google(resp):
    u = getattr(resp, "usage_metadata", None)
    thoughts = getattr(u, "thoughts_token_count", None) if u else None
    cands = getattr(resp, "candidates", None) or []
    finish = getattr(cands[0], "finish_reason", None) if cands else None
    return {"text": getattr(resp, "text", "") or "",
            "has_thinking_block": bool(thoughts or 0),
            "stop_reason": str(finish) if finish is not None else None,
            "response_id": getattr(resp, "response_id", None),
            "model_returned": getattr(resp, "model_version", None),
            # candidates_token_count 不含思考 token，須自行相加
            "usage": {"input": getattr(u, "prompt_token_count", None) if u else None,
                      "output": ((getattr(u, "candidates_token_count", 0) or 0)
                                 + (thoughts or 0)) if u else None,
                      "reasoning": thoughts}}


# ---------------------------------------------------------------- 狀態
def poll(entry):
    """回傳 (是否已結束, 人類可讀狀態字串)。"""
    prov, bid = entry["provider"], entry["batch_id"]
    if prov == "anthropic":
        b = client_for("anthropic").messages.batches.retrieve(bid)
        c = b.request_counts
        s = (f"{b.processing_status}  成功 {c.succeeded} 失敗 {c.errored} "
             f"處理中 {c.processing}")
        return b.processing_status == "ended", s
    if prov == "openai":
        b = client_for("openai").batches.retrieve(bid)
        c = b.request_counts
        s = f"{b.status}  完成 {c.completed} 失敗 {c.failed} / {c.total}"
        entry["output_file_id"] = b.output_file_id
        entry["error_file_id"] = b.error_file_id
        return b.status in ("completed", "failed", "expired", "cancelled"), s
    job = client_for("google").batches.get(name=bid)
    st = str(job.state)
    done = any(k in st for k in ("SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED"))
    return done, st


# ---------------------------------------------------------------- 取回
def fetch_one(entry, tasks_by_cid, out_path):
    prov, bid = entry["provider"], entry["batch_id"]
    recs, n_ok, n_err = [], 0, 0

    def emit(cid, out=None, err=None):
        nonlocal n_ok, n_err
        t = tasks_by_cid.get(cid)
        if t is None:
            return
        rec = dict(t)
        rec.pop("custom_id", None)
        rec.update({"via": "batch", "batch_id": bid,
                    "fetched_utc": datetime.now(timezone.utc).isoformat(),
                    "latency_s": None})
        if err is None:
            rec.update(out)
            rec["ok"] = True
            n_ok += 1
        else:
            rec["ok"] = False
            rec["error"] = err
            n_err += 1
        recs.append(rec)

    if prov == "anthropic":
        for e in client_for("anthropic").messages.batches.results(bid):
            rt = e.result.type
            if rt == "succeeded":
                emit(e.custom_id, out=parse_anthropic(e.result.message))
            else:
                emit(e.custom_id, err=f"batch_{rt}: "
                     f"{getattr(e.result, 'error', '')}")

    elif prov == "openai":
        client = client_for("openai")
        b = client.batches.retrieve(bid)
        for fid, is_err in ((b.output_file_id, False), (b.error_file_id, True)):
            if not fid:
                continue
            for line in client.files.content(fid).text.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                cid = row.get("custom_id")
                resp = row.get("response") or {}
                if not is_err and resp.get("status_code") == 200:
                    emit(cid, out=parse_openai(resp.get("body") or {}))
                else:
                    emit(cid, err=f"batch_error: "
                         f"{json.dumps(row.get('error') or resp, ensure_ascii=False)[:300]}")

    else:
        job = client_for("google").batches.get(name=bid)
        dest = getattr(job, "dest", None)
        inlined = getattr(dest, "inlined_responses", None) if dest else None
        order = entry["custom_ids"]
        if inlined is None:
            for cid in order:
                emit(cid, err=f"batch_no_output: state={job.state}")
        else:
            # 一律以 metadata.custom_id 對應。曾經改用「送出順序」，
            # 結果 Google 並不依序回傳，造成 Gemini 條件 B/C 全數錯配
            # （2026-09-03）。筆數相同不等於順序相同，不可用筆數當代理。
            if len(inlined) != len(order):
                sys.exit(f"[{bid}] 回應筆數 {len(inlined)} != 送出筆數 {len(order)}，中止。")
            missing = [i for i, ir in enumerate(inlined)
                       if not (getattr(ir, "metadata", None) or {}).get("custom_id")]
            if missing:
                sys.exit(f"[{bid}] 有 {len(missing)} 筆回應缺 metadata.custom_id，"
                         f"無法可靠對應，中止以免錯配。")
            got = set()
            for ir in inlined:
                cid = ir.metadata["custom_id"]
                got.add(cid)
                r = getattr(ir, "response", None)
                if r is None:
                    emit(cid, err=f"batch_error: {getattr(ir, 'error', '')}")
                else:
                    emit(cid, out=parse_google(r))
            unknown = got - set(order)
            if unknown:
                sys.exit(f"[{bid}] 回傳了 {len(unknown)} 個未知的 custom_id，中止。")
            for cid in set(order) - got:
                emit(cid, err="batch_missing: 回應中無此 custom_id")

    with open(out_path, "a", encoding="utf-8") as f:
        for rec in recs:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return n_ok, n_err


# ---------------------------------------------------------------- 主流程
def read_state():
    if not STATE.exists():
        sys.exit(f"找不到 {STATE}，請先執行 submit。")
    return json.loads(STATE.read_text(encoding="utf-8"))


def write_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2),
                     encoding="utf-8")


def cmd_submit(args, cfg):
    items = [json.loads(l) for l in
             open(ROOT / (args.corpus or cfg["corpus"]), encoding="utf-8") if l.strip()]
    if args.limit:
        items = items[:args.limit]
    models = cfg["models"]
    if args.models:
        models = [m for m in models if m["id"] in args.models]
    conditions = args.conditions or cfg["conditions"]
    rounds = args.rounds or cfg["rounds"]
    out_path = ROOT / (args.out or cfg["out"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 原始回應檔設為唯讀；輸出到唯讀檔代表忘了指定 --out。批次一經送出就計費，
    # 等到 fetch 才因無法寫檔而失敗就太遲了，故在送出前擋下。
    if out_path.exists() and not os.access(out_path, os.W_OK):
        sys.exit(f"輸出檔 {out_path} 為唯讀（原始回應檔），請以 --out 指定新檔")
    max_tokens = cfg["sampling"]["max_tokens"]

    arms = cfg.get("arms", {})
    if args.arm != "default" and args.arm not in arms:
        sys.exit(f"config.yaml 的 arms 中沒有 {args.arm!r}")
    arm_cfg = arms.get(args.arm, {})
    if not args.models and arm_cfg.get("models"):
        models = [m for m in models if m["id"] in arm_cfg["models"]]
    if not args.conditions and arm_cfg.get("conditions"):
        conditions = [c for c in conditions if c in arm_cfg["conditions"]]

    tasks = R.build_tasks(items, models, conditions, rounds,
                          args.shuffle_seed, args.arm)
    done = R.load_done(out_path)
    todo = [t for t in tasks if R.task_key(t) not in done]
    print(f"任務總數 {len(tasks)}   已完成 {len(done)}   待送 {len(todo)}")
    if not todo:
        return

    items_by_id = {it["item_id"]: it for it in items}
    by_model = {}
    for t in todo:
        by_model.setdefault(t["model"], []).append(t)

    # 防重複送出：批次一經建立就計費，重跑 submit 會把同一批任務送第二遍。
    # 已有未取回批次的模型一律跳過；除非該批次已確定失敗（失敗不計費，
    # 且任務必須重送），或使用者明確加上 --force。
    if not args.dry_run and STATE.exists():
        for e in read_state().get("batches", []):
            if (e.get("fetched") or e["model"] not in by_model
                    or e.get("arm", "default") != args.arm):
                continue
            try:
                _done, s_ = poll(e)
                dead = any(k in s_.lower() for k in
                           ("failed", "expired", "cancel"))
            except Exception as exc:
                _done, s_, dead = False, f"查詢失敗: {exc}", False
            if dead:
                print(f"  {e['model']:<26} 前批已失效（{s_}），將重送")
                continue
            if args.force:
                print(f"  {e['model']:<26} --force：仍將重送（會重複計費）")
                continue
            print(f"  {e['model']:<26} 已有未取回批次 {e['batch_id']}"
                  f"（{s_}），跳過。先 fetch 或加 --force。")
            by_model.pop(e["model"], None)
    if not by_model:
        print()
        print("沒有需要送出的模型。")
        return

    TASKDIR.mkdir(parents=True, exist_ok=True)
    st = {"out_path": str(out_path), "created_utc":
          datetime.now(timezone.utc).isoformat(), "batches": []}
    if STATE.exists():
        st = read_state()
        st["out_path"] = str(out_path)

    models_by_id = {m["id"]: m for m in cfg["models"]}
    for mid, mtasks in by_model.items():
        m = models_by_id[mid]
        specs, enriched, cids = [], [], []
        for i, t in enumerate(mtasks):
            cid = f"r{i:06d}"
            item = items_by_id[t["item_id"]]
            spec = P.build_prompt(item, t["condition"], ROOT / "data",
                                  shuffle_seed=t["shuffle_seed"],
                                  embed_images=True)
            specs.append((cid, spec))
            cids.append(cid)
            rec = dict(t)
            rec.update({"custom_id": cid,
                        "utc": datetime.now(timezone.utc).isoformat(),
                        "system_version": spec["system_version"],
                        "label_map": spec["label_map"],
                        "n_options": item["n_options"],
                        "sampling_mode": cfg["sampling"]["mode"],
                        "max_tokens": max_tokens,
                        "arm_params": arm_cfg.get("thinking_by_model", {}).get(mid)})
            enriched.append(rec)

        if args.dry_run:
            print(f"  [dry-run] {mid:<26} 將送出 {len(specs)} 筆")
            continue

        bid = SUBMITTERS[m["provider"]](mid, specs, max_tokens, arm_cfg)
        tf = TASKDIR / f"{bid.replace('/', '_')}.jsonl"
        with tf.open("w", encoding="utf-8") as f:
            for rec in enriched:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        st["batches"] = [e for e in st["batches"]
                         if not (e["model"] == mid and not e.get("fetched")
                                 and e.get("arm", "default") == args.arm)]
        st["batches"].append({
            "provider": m["provider"], "model": mid, "arm": args.arm,
            "batch_id": bid, "out_path": str(out_path),
            "n": len(specs), "task_file": str(tf), "custom_ids": cids,
            "submitted_utc": datetime.now(timezone.utc).isoformat(),
            "fetched": False})
        # 每送出一個就立刻落盤。批次一旦建立就會計費，若等全部送完才寫檔，
        # 中途拋例外會留下無法追蹤的孤兒批次。
        write_state(st)
        print(f"  已送出 {mid:<26} {len(specs):>6} 筆   {bid}")

    if not args.dry_run:
        print(f"\n批次狀態已寫入 {STATE}")
        print("接著執行: python src/3_batch.py status --watch 300")


def cmd_status(args, cfg):
    while True:
        st = read_state()
        pend = 0
        print(f"\n--- {datetime.now().strftime('%H:%M:%S')} ---")
        for e in st["batches"]:
            if e.get("fetched"):
                print(f"  {e['model']:<26} 已取回")
                continue
            done, s = poll(e)
            e["done"] = done
            pend += 0 if done else 1
            print(f"  {e['model']:<26} {'完成' if done else '進行中'}  {s}")
        write_state(st)
        if not pend:
            print("\n全部結束，可執行: python src/3_batch.py fetch")
            return
        if not args.watch:
            return
        time.sleep(args.watch)


def cmd_fetch(args, cfg):
    st = read_state()
    # 每個批次記錄自己的輸出檔。v3 同時有 115 年施測與 gemini-3.8-flash 補測兩個輸出檔，
    # 只用狀態檔頂層的 out_path（最後一次 submit 的值）會把前一次送出的批次寫錯檔。
    tot_ok = tot_err = 0
    written = set()
    for e in st["batches"]:
        if e.get("fetched") and not args.force:
            continue
        done, s = poll(e)
        if not done:
            print(f"  {e['model']:<26} 尚未結束（{s}），略過")
            continue
        tasks = {}
        for line in open(e["task_file"], encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                tasks[r["custom_id"]] = r
        out_path = Path(e.get("out_path") or st["out_path"])
        n_ok, n_err = fetch_one(e, tasks, out_path)
        written.add(str(out_path))
        e["fetched"] = True
        # 每取回一個就立刻落盤。若等全部取回才寫檔，兩個併行的 fetch
        # 會都認為批次尚未取回而重複下載，產生重複紀錄。
        write_state(st)
        tot_ok += n_ok
        tot_err += n_err
        print(f"  {e['model']:<26} 取回 成功 {n_ok} 失敗 {n_err}")
    write_state(st)
    print(f"\n合計 成功 {tot_ok}  失敗 {tot_err}")
    print(f"已寫入 {sorted(written) or '（無）'}")
    if tot_err:
        print("失敗者可用即時 API 補齊: python src/3_run.py")


def main():
    ap = argparse.ArgumentParser(description="Batch API 施測（五折）")
    ap.add_argument("cmd", choices=["submit", "status", "fetch"])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--models", nargs="*")
    ap.add_argument("--conditions", nargs="*")
    ap.add_argument("--rounds", type=int)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--arm", default="default",
                    help="施測臂（見 config.yaml 的 arms）")
    ap.add_argument("--shuffle-seed", type=int, default=None)
    ap.add_argument("--out")
    ap.add_argument("--corpus", help="覆寫題庫路徑（v3：115 年題庫 data/y115/corpus.jsonl）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--watch", type=int, default=0,
                    help="status: 每 N 秒輪詢一次直到全部結束")
    ap.add_argument("--force", action="store_true",
                    help="fetch: 連已標記取回的批次也重抓")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(ROOT / args.config, encoding="utf-8"))
    {"submit": cmd_submit, "status": cmd_status, "fetch": cmd_fetch}[args.cmd](
        args, cfg)


if __name__ == "__main__":
    main()
