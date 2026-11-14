# -*- coding: utf-8 -*-
"""4_extract.py 萃取器的回歸測試。改動 NOUN/GAP/LETTER/MORE/RESTATE 後務必重跑。

    python src/test_extract.py

每一條都對應一個真的踩過的坑，不是想像出來的案例。
"""
import importlib.util

spec = importlib.util.spec_from_file_location("e", "src/4_extract.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

CASES = [
    # (回應片段, 選項數, 期望字母, 期望 method 的前綴或 None)
    # --- 靜默污染：字母落在英文單字內部或未閉合的括號內 -------------------
    ("應選用 sugammadex 來反轉", 4, [], "none"),
    ("正確答案。根據 PACU 的規範", 4, [], "none"),
    ("答案:含葡萄糖(dextrose)", 4, [], "none"),
    ("正確答案是 propofol 而非 etomidate", 4, [], "none"),
    # --- 正常宣告 ---------------------------------------------------------
    ("正確答案是 (B)。", 4, ["B"], "declaration"),
    ("Answer: C", 4, ["C"], "declaration"),
    ("答案：**(A)**。", 4, ["A"], "declaration"),
    ("正確答案為 D", 4, ["D"], "declaration"),
    ("The correct answer is A because ...", 4, ["A"], "declaration"),
    ("這題的標準答案應該是 (E)", 5, ["E"], "declaration"),
    ("正確答案應為：(C)", 4, ["C"], "declaration"),
    ("正確答案通常被視為 (D)", 4, ["D"], "declaration"),
    # --- 標題式宣告：字母在下一行，只能靠 LETTER 的 \\s* 跨行 --------------
    ("...結論如上\n\n## 答案\n\nC\n\n理由：...", 4, ["C"], "declaration"),
    ("## 答案\nC) 在未通氣的肺部施加 CPAP", 4, ["C"], "declaration"),
    ("答案\n\n(B)", 4, ["B"], "declaration"),
    # --- 否定式題幹（本題庫 59%）：「答案:(D) 錯誤」就是在回答「何者錯誤」--
    ("答案: (D) 錯誤。\n\n- N₂O 單獨使用時對呼吸道阻力影響不大", 4, ["D"], "declaration"),
    ("不適當的選項是 (C)", 4, ["C"], "negative_declaration"),
    # --- 多選：研究結果，不是萃取失敗 -------------------------------------
    ("正確的是 (A)、(B)", 4, ["A", "B"], "declaration"),
    ("答案 A and B", 4, ["A", "B"], "declaration"),
    ("## 答案\n答案:(C) 和 (D) 都不適合", 4, ["C", "D"], "declaration"),
    # --- 任務複述後接逐選項分析，不是作答（截斷的回應特別常見）------------
    ("我們可以逐一分析各選項的內容來找出正確答案：\n\n(A) 錯誤。BZD 屬於正向別構調節劑",
     4, [], "none"),
    # --- 同一則回應內宣告互相衝突：不猜，送人工 ---------------------------
    ("## 結論\n\n答案:(C) 和 (D) 都不適合\n\n但題目若要求選一個，應選 (D)。",
     4, [], "conflict"),
    # --- 多選之後又補「若只能選一個」：是否真的收斂由人判，不自動化 -------
    ("## 答案:(B)和(C)都正確\n\n如果只能選一個,(B) 是最直接的臨床藥理學概念",
     4, [], "multi_then_forced"),
    # --- 被截斷仍可讀 -----------------------------------------------------
    ("答案：(B", 4, ["B"], "declaration"),
    # --- 超出選項範圍：模型幻覺，獨立成一類 -------------------------------
    ("正確答案是 (E)", 4, [], "invalid_option"),
]

bad = 0
for text, n, want, want_method in CASES:
    got, meth = m.extract(text, n)
    ok = got == want and (want_method is None or meth.startswith(want_method))
    bad += not ok
    print(("OK  " if ok else "FAIL"), repr(text[:44]), "->", got, meth,
          "" if ok else "（期望 %s / %s）" % (want, want_method))
print("\n失敗 %d / %d" % (bad, len(CASES)))
raise SystemExit(1 if bad else 0)
