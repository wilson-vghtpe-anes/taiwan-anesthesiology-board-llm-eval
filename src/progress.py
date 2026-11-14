#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""progress.py — 印出施測進度，供 daily_backfill.ps1 記錄用。

用法:  python src/progress.py [模型id]
輸出:  <該模型完成數>|<全研究唯一鍵數>
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
model = sys.argv[1] if len(sys.argv) > 1 else "gemini-3.1-pro-preview"
ok = set()
with open(ROOT / "out/responses.jsonl", encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("ok"):
            ok.add((r["model"], r["condition"], r["round"], r["item_id"]))
print(f"{len([k for k in ok if k[0] == model])}|{len(ok)}")
