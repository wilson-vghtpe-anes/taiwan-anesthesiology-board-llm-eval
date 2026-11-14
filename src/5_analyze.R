#!/usr/bin/env Rscript
# ---------------------------------------------------------------------------
# 5_analyze.R — 統計分析
#
# 管線順序: 4_extract.py → （人工覆核）→ 4_score.py → 5_analyze.R
#
# 執行:
#   "C:/Program Files/R/R-4.6.1/bin/Rscript.exe" src/5_analyze.R
#   （R 未加入 PATH，見 HANDOFF §4.5）
#
# 輸入: out/scored<_id>.csv、out/scored<_id>_shuffled.csv（若存在）、
#       out/gemini_retest.csv
# 輸出: out/analysis<_id>/*.csv 與 analysis_log.txt（本檔輸出的完整副本）
#
# v2：選擇組、等價界、校正法、主要條件都在下方「設定區」，可用命令列覆寫。
#     不給任何參數時與 v1 完全相同。
#
# ---------------------------------------------------------------------------
# 分析決定（2026-09-06 使用者定案，改動須記錄理由與日期）
#
#   D1 主要結果指標 = 條件 A、**單次作答、分母一**（未承諾單選計為答錯）。
#      理由：這回答「這個模型去考這場試會拿幾分」，最貼近考試情境。
#      多數決正確率與分母二一併報告，但降為次要。
#   D2 擾動輪用**等價性檢定 TOST，等價界 ±5 個百分點**。
#      理由：我們要主張的是「沒有位置效應」，而檢定不顯著不等於等價。
#   D3 污染分析**降為描述性敏感度檢查**，不做推論性宣稱。
#      理由：跨界組只有 3 個模型、與家族及層級共線、平行趨勢不可檢驗、
#      其中一個模型的訓練截止日是推定值。設計撐不起因果宣稱。
#   D4 B vs C（中文 vs 英文逐條直譯）為**驗證性**對比，列入 F2 校正家族。
#
# 為什麼不是 χ²：模型間的比較是完全配對的（每個模型都答了同一批題目），
# 且同一題的 5 個回合不獨立。把 25,920 則當獨立觀測會低估標準誤——
# 這正是原研究（Wang 等人）的缺陷之一。全部分析一律叢集在**題目**層級。
# ---------------------------------------------------------------------------

.libPaths(c(file.path(Sys.getenv("LOCALAPPDATA"), "R", "win-library", "4.6"),
            .libPaths()))
suppressPackageStartupMessages({
  library(geepack)
  library(emmeans)
  library(irr)
})
options(width = 100)
emm_options(msg.interaction = FALSE)

# --- v2 設定區：改這裡，不要改下面的分析碼 --------------------------------
# 命令列可覆寫，例如：
#   Rscript src/5_analyze.R --selection=v2a
#   Rscript src/5_analyze.R --selection=v2a --margin=0.03 --adjust=BH --primary=B
# selection 對應 4_score.py 的 --selection：讀 out/scored_<id>.csv，
# 寫 out/analysis_<id>/。留空＝沿用 v1 的檔名與目錄，結果與 v1 相同。
.argv <- commandArgs(trailingOnly = TRUE)
.opt <- function(name, default) {
  hit <- grep(paste0("^--", name, "="), .argv, value = TRUE)
  if (length(hit)) sub(paste0("^--", name, "="), "", hit[1]) else default
}
SEL_ID       <- .opt("selection", "")
MARGIN       <- as.numeric(.opt("margin", "0.05"))  # D2：等價界（比例）
ADJUST       <- .opt("adjust", "holm")              # 校正法 holm / BH / bonferroni / none
PASS         <- as.numeric(.opt("pass", "0.60"))    # 及格線
PRIMARY_COND <- .opt("primary", "A")                # 主要條件
SID          <- if (nzchar(SEL_ID)) paste0("_", SEL_ID) else ""
INPUT        <- .opt("input", sprintf("out/scored%s.csv", SID))
INPUT_SHUF   <- .opt("input_shuffled", sprintf("out/scored%s_shuffled.csv", SID))
OUT          <- .opt("out", sprintf("out/analysis%s", SID))
STOP_AFTER   <- .opt("stop_after", "")                # "5"＝只跑第 0–5 節（115 年獨立驗證）
# --------------------------------------------------------------------------

dir.create(OUT, recursive = TRUE, showWarnings = FALSE)
con <- file(file.path(OUT, "analysis_log.txt"), open = "wt", encoding = "UTF-8")
sink(con, split = TRUE)
on.exit({sink(); close(con)}, add = TRUE)

CHANCE <- NA        # 隨機猜對基準線，稍後由題庫算出
# PASS / MARGIN / ADJUST / PRIMARY_COND 見上方設定區

hr <- function(t) cat("\n", strrep("=", 78), "\n", t, "\n",
                      strrep("=", 78), "\n", sep = "")
sub <- function(t) cat("\n── ", t, " ", strrep("─", max(0, 68 - nchar(t))), "\n", sep = "")

# geeglm 沒有 $converged；收斂與否看 geese$error（0 = 正常收斂）。
# 印 $geese$converged 會得到空白，看起來像收斂失敗，其實是欄位不存在。
conv <- function(f) if (identical(f$geese$error, 0L) ||
                        identical(f$geese$error, 0)) "是" else
                          paste0("否（error=", f$geese$error, "）")

# GEE 要求同一叢集的列相鄰。少了這一步 geepack 會把同一題拆成多個叢集，
# 而且**不會報錯**，只是標準誤悄悄變小。
prep <- function(d) {
  d <- d[order(d$item_id, d$model, d$condition, d$round), ]
  d$item_id   <- factor(d$item_id)
  d$model     <- factor(d$model)
  d$condition <- factor(d$condition)
  d$family    <- factor(d$family)
  d$tier      <- factor(d$tier, levels = c("economy", "mid", "frontier"))
  d
}

# 題目層級的配對區間：同一題的多個回合不是獨立觀測，
# 故先把每題壓成一個平均，再對題目做 t 區間。
item_ci <- function(x, id, conf = 0.95) {
  m <- tapply(x, id, mean)
  m <- m[!is.na(m)]
  n <- length(m)
  se <- sd(m) / sqrt(n)
  tq <- qt(1 - (1 - conf) / 2, n - 1)
  c(est = mean(m), lo = mean(m) - tq * se, hi = mean(m) + tq * se, n_item = n)
}

# ---------------------------------------------------------------------------
hr("0. 資料")

# in_denom 由 4_score.py 依 scoring.noncommit 寫出：0＝未承諾單選且政策為
# exclude，故不進分母。v1 的 scored.csv 沒有這一欄，全部列都算。
load_scored <- function(path) {
  x <- read.csv(path, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  if ("in_denom" %in% names(x)) {
    n0 <- nrow(x)
    x <- x[x$in_denom == 1, ]
    if (nrow(x) < n0)
      cat("分母政策（in_denom）：自", basename(path), "排除",
          n0 - nrow(x), "則未承諾單選的回應\n")
  }
  prep(x)
}

cat("設定  selection=", if (nzchar(SEL_ID)) SEL_ID else "（無，等同 v1）",
    "  主要條件=", PRIMARY_COND, "  等價界=±", MARGIN * 100, "pp",
    "  校正=", ADJUST, "  及格線=", PASS * 100, "%\n", sep = "")
cat("輸入  ", INPUT, "\n", sep = "")

d <- load_scored(INPUT)
cat(basename(INPUT), "  ", nrow(d), "則\n")
cat("模型", nlevels(d$model), "  條件", nlevels(d$condition),
    "  題目", nlevels(d$item_id),
    "  回合", length(unique(d$round)), "\n")

items <- unique(d[, c("item_id", "n_options")])
CHANCE <- mean(1 / items$n_options)
cat("隨機猜對基準線", sprintf("%.4f", CHANCE),
    "（逐題 1/選項數 取平均；本題庫有 18 題五選一，不是固定的 0.25）\n")

unrev <- sum(d$source == "none")
if (unrev > 0) cat("注意：", unrev, "則尚未取得判定（回應為空者屬正常）\n")

# 截斷回應一律標註（4_score.py 帶 --truncation-verdicts 時才有這一欄）
if ("truncated" %in% names(d)) {
  cut <- d[d$truncated == 1, ]
  cat("標註截斷", nrow(cut), "則：讀出單一答案", sum(cut$committed),
      "則、未承諾", sum(cut$committed == 0), "則\n")
  if (nrow(cut)) {
    t1 <- aggregate(cbind(n_truncated = truncated, n_committed = committed) ~
                      model + condition, data = droplevels(cut), FUN = sum)
    write.csv(t1, file.path(OUT, "TR1_truncated.csv"), row.names = FALSE)
  }
}

CONDS <- levels(d$condition)                     # 資料裡實際有的條件

# 稽核、重測、母體組成這幾節是直接讀原始檔案，不經過 scored_<id>.csv。
# 它們也必須跟著 selection 篩條件，否則選擇組的報表會混進沒選的條件
# ——那等於在一份「只分析 A/B」的結果裡引用 C 的證據。
in_conds <- function(x) x[!is.na(x$condition) & x$condition %in% CONDS, ,
                          drop = FALSE]
COND_RE <- sprintf('"condition"[[:space:]]*:[[:space:]]*"(%s)"',
                   paste(CONDS, collapse = "|"))
ALL_CONDS <- identical(sort(CONDS), c("A", "B", "C"))
if (!PRIMARY_COND %in% CONDS)
  stop(sprintf("主要條件 %s 不在資料中（資料只有 %s）",
               PRIMARY_COND, paste(CONDS, collapse = "/")))
A <- droplevels(subset(d, condition == PRIMARY_COND))   # 主要條件

# ---------------------------------------------------------------------------
hr(sprintf("1. 主要分析：九個模型的正確率（條件 %s、單次作答、分母一）",
           PRIMARY_COND))

sub("1a. GEE（binomial／logit，exchangeable，叢集＝題目，sandwich SE）")
fit1 <- geeglm(correct ~ model, id = item_id, data = A,
               family = binomial, corstr = "exchangeable")
cat("收斂:", conv(fit1), "  叢集數:", nlevels(A$item_id), "\n")
print(anova(fit1))

em1 <- emmeans(fit1, ~ model, type = "response")
s1 <- summary(em1)
write.csv(s1, file.path(OUT, "P1_model_marginal.csv"), row.names = FALSE)
print(s1, digits = 3)

sub("1b. 兩兩比較（F1 家族，36 個對比，Holm 校正）")
p1 <- as.data.frame(pairs(em1, adjust = ADJUST))
write.csv(p1, file.path(OUT, "P1_model_pairwise.csv"), row.names = FALSE)
cat("顯著的對比（Holm 校正後 p < .05）:", sum(p1$p.value < .05), "／", nrow(p1), "\n")
print(head(p1[order(p1$p.value), c("contrast", "odds.ratio", "p.value")], 12), digits = 3)

sub("1c. 每個模型 vs 及格線 60% 與 vs 隨機基準線（題目叢集的配對區間）")
res <- do.call(rbind, lapply(levels(A$model), function(m) {
  x <- subset(A, model == m)
  ci <- item_ci(x$correct, x$item_id)
  data.frame(model = m, acc = ci["est"], lo = ci["lo"], hi = ci["hi"],
             pass60 = ci["lo"] > PASS, above_chance = ci["lo"] > CHANCE)
}))
write.csv(res, file.path(OUT, "P2P3_benchmarks.csv"), row.names = FALSE)
print(res, digits = 3, row.names = FALSE)
cat("\npass60 = 95% 區間下界高於 60%；above_chance = 下界高於",
    sprintf("%.4f", CHANCE), "\n")

# 稿件定案以 GEE 在 logit 尺度估計後反轉的區間為準（不對稱、不會逸出 [0,1]），
# 故同一判定另以 1a 的 emmeans 區間重算一次，數字與稿件一致。
# 上面的配對 t 區間保留作對照：兩者若對及格判定給出不同結論，必須在文中交代。
s1c <- as.data.frame(s1)
lo_col <- intersect(c("lower.CL", "asymp.LCL"), names(s1c))[1]
hi_col <- intersect(c("upper.CL", "asymp.UCL"), names(s1c))[1]
resg <- data.frame(model = as.character(s1c$model), acc = s1c$prob,
                   lo = s1c[[lo_col]], hi = s1c[[hi_col]])
resg$pass60 <- resg$lo > PASS
resg$above_chance <- resg$lo > CHANCE
write.csv(resg, file.path(OUT, "P2P3_benchmarks_gee.csv"), row.names = FALSE)
cat("\n同一判定改用 GEE 的 logit 反轉區間（稿件採用此版）\n")
print(resg, digits = 3, row.names = FALSE)
disagree <- sum(resg$pass60 != res$pass60[match(resg$model, res$model)] |
                resg$above_chance != res$above_chance[match(resg$model, res$model)])
cat("兩種區間對及格／高於基準線的判定不一致的模型數:", disagree, "\n")

sub("1d. 敏感度：多數決正確率 → Cochran's Q（9 個相關樣本）")
# 每題取 5 回合的眾數；平手或全無作答＝不給分。
majority <- function(x) {
  a <- x$answer[x$committed == 1]
  if (!length(a)) return(0L)
  tb <- sort(table(a), decreasing = TRUE)
  if (length(tb) > 1 && tb[1] == tb[2]) return(0L)      # 平手不給分
  as.integer(any(x$correct[x$answer == names(tb)[1]] == 1))
}
mj <- aggregate(cbind(correct, committed, answer_dummy = correct) ~ item_id + model,
                data = transform(A, answer_dummy = correct), FUN = length)[, 1:2]
mj$maj <- mapply(function(i, m) majority(A[A$item_id == i & A$model == m, ]),
                 as.character(mj$item_id), as.character(mj$model))
M <- reshape(mj[, c("item_id", "model", "maj")], idvar = "item_id",
             timevar = "model", direction = "wide")
Mx <- as.matrix(M[, -1])
k <- ncol(Mx); n <- nrow(Mx)
Gj <- colSums(Mx); Li <- rowSums(Mx)
Q <- (k - 1) * (k * sum(Gj^2) - sum(Gj)^2) / (k * sum(Li) - sum(Li^2))
cat("Cochran's Q =", sprintf("%.2f", Q), " df =", k - 1,
    " p =", format.pval(pchisq(Q, k - 1, lower.tail = FALSE), digits = 3), "\n")
cat("多數決正確率:\n")
print(round(sort(colMeans(Mx), decreasing = TRUE), 3))
write.csv(M, file.path(OUT, "P1_majority_by_item.csv"), row.names = FALSE)

# ---------------------------------------------------------------------------
hr("2. 條件效應（system prompt）")

# 本節需要至少兩個條件。selection 只留一個條件時整節跳過，
# 不讓 geeglm 在只有一個水準的因子上倒掉。
MULTI_COND <- length(CONDS) >= 2
if (!MULTI_COND)
  cat("資料只有條件 ", paste(CONDS, collapse = "/"),
      "，本節（條件對比）與 4b 自動跳過。\n", sep = "")
if (MULTI_COND) {

sub("2a. GEE 含 模型×條件 交互項")
fit2 <- geeglm(correct ~ model * condition, id = item_id, data = d,
               family = binomial, corstr = "exchangeable")
cat("收斂:", conv(fit2), "\n")
print(anova(fit2))

HAS_C <- "C" %in% CONDS
ADJ_LAB <- if (identical(ADJUST, "holm")) "Holm" else ADJUST
sub(sprintf("2b. 每個模型的條件對比（F2 家族，每模型 %d 個，%s 校正）",
            choose(length(CONDS), 2), ADJ_LAB))
if (HAS_C) {
  cat("A vs B、A vs C = system prompt 效應；B vs C = 語言效應（驗證性，D4）\n\n")
} else {
  cat("A vs B = system prompt 效應。本選擇組無條件 C，故無語言效應（D4）對比。\n\n")
}
em2 <- emmeans(fit2, ~ condition | model, type = "response")
p2 <- as.data.frame(pairs(em2, adjust = ADJUST))
write.csv(p2, file.path(OUT, "C1C2_condition_contrasts.csv"), row.names = FALSE)
print(p2[, c("model", "contrast", "odds.ratio", "p.value")], digits = 3, row.names = FALSE)

sub("2d. 逐模型的 system prompt 反應（描述性；交互項顯著時必須看這張表）")
cat("交互項顯著、但每個模型的對比經 Holm 校正後都不顯著，意思是各模型的\n")
cat("反應方向不同、互相抵銷。只報平均會把這件事蓋掉。\n\n")
cat("**效果拆成兩層**：分母一把未承諾計為答錯，所以 B−A 的提升可能只是\n")
cat("「system prompt 讓模型願意承諾單選」，未必是判斷變準。分母二剔除未承諾者，\n")
cat("剩下的差才是「它想選的那個選項有沒有變準」。兩者相減即格式效應。\n")

# 逐題配對的差（同一題在兩個條件下各有一個平均正確率）
pair_diff <- function(x, y) {
  k <- intersect(names(x), names(y))
  d <- y[k] - x[k]
  n <- length(d); se <- sd(d) / sqrt(n); q <- qt(0.975, n - 1)
  c(diff = mean(d), lo = mean(d) - q * se, hi = mean(d) + q * se)
}
item_mean <- function(dd) tapply(dd$correct, as.character(dd$item_id), mean)

pr <- do.call(rbind, lapply(levels(d$model), function(m) {
  x <- subset(d, model == m)
  cm <- subset(x, committed == 1)
  a1 <- lapply(CONDS, function(cc) item_mean(subset(x, condition == cc)))
  a2 <- lapply(CONDS, function(cc) item_mean(subset(cm, condition == cc)))
  names(a1) <- names(a2) <- CONDS
  nc <- sapply(CONDS, function(cc) mean(1 - x$committed[x$condition == cc]))
  na3 <- c(diff = NA_real_, lo = NA_real_, hi = NA_real_)
  d1BA <- pair_diff(a1$A, a1$B)
  d2BA <- pair_diff(a2$A, a2$B)
  d1CA <- if (HAS_C) pair_diff(a1$A, a1$C) else na3
  d2CA <- if (HAS_C) pair_diff(a2$A, a2$C) else na3
  data.frame(model = m,
             accA = mean(a1$A), accB = mean(a1$B),
             accC = if (HAS_C) mean(a1$C) else NA_real_,
             ncA = nc["A"], ncB = nc["B"],
             ncC = if (HAS_C) nc["C"] else NA_real_,
             BA1 = d1BA["diff"], BA1lo = d1BA["lo"], BA1hi = d1BA["hi"],
             CA1 = d1CA["diff"], CA1lo = d1CA["lo"], CA1hi = d1CA["hi"],
             BA2 = d2BA["diff"], CA2 = d2CA["diff"],
             fmtB = d1BA["diff"] - d2BA["diff"],
             fmtC = d1CA["diff"] - d2CA["diff"])
}))
write.csv(pr, file.path(OUT, "C2d_prompt_response_by_model.csv"), row.names = FALSE)

cat("\n【分母一】正確率與 system prompt 的效果（個百分點，95% 配對區間）\n")
t1 <- data.frame(模型 = pr$model,
                 A = sprintf("%.1f", pr$accA * 100),
                 B = sprintf("%.1f", pr$accB * 100),
                 check.names = FALSE)
if (HAS_C) t1$C <- sprintf("%.1f", pr$accC * 100)
t1$`B−A` <- sprintf("%+.1f [%+.1f,%+.1f]", pr$BA1 * 100,
                    pr$BA1lo * 100, pr$BA1hi * 100)
if (HAS_C) t1$`C−A` <- sprintf("%+.1f [%+.1f,%+.1f]", pr$CA1 * 100,
                               pr$CA1lo * 100, pr$CA1hi * 100)
print(t1, row.names = FALSE)

cat("\n【拆解】提升有多少只是「肯好好作答」而非判斷變準\n")
t2 <- data.frame(模型 = pr$model,
                 `未承諾 A` = sprintf("%.2f%%", pr$ncA * 100),
                 `未承諾 B` = sprintf("%.2f%%", pr$ncB * 100),
                 `B−A 分母一` = sprintf("%+.1f", pr$BA1 * 100),
                 `B−A 分母二` = sprintf("%+.1f", pr$BA2 * 100),
                 `格式效應` = sprintf("%+.1f", pr$fmtB * 100),
                 check.names = FALSE)
print(t2, row.names = FALSE)
cat("格式效應 = 分母一的差 − 分母二的差，即「純粹因為肯作答而多拿的分」。\n")
cat("\n**統計警語：分母二是對後處理變項條件化。** 是否承諾單選本身就受條件影響\n")
cat(if (ALL_CONDS)
      "（條件 A 的未承諾率是 B/C 的 8–13 倍），所以分母二比較的兩組不是同一批\n"
    else sprintf("（條件 %s 的未承諾率是 %s 的 %.0f 倍），所以分母二比較的兩組不是同一批\n",
                 PRIMARY_COND, paste(setdiff(CONDS, PRIMARY_COND), collapse = "/"),
                 mean(1 - d$committed[d$condition == PRIMARY_COND]) /
                   mean(1 - d$committed[d$condition %in% setdiff(CONDS, PRIMARY_COND)])))
cat("作答機會，嚴格說不是「判斷品質」的無偏估計，可能有選擇偏誤。\n")
cat("本拆解只作**描述性上下界**用：格式效應的量級不會超過未承諾率，\n")
cat("實測也確實如此（最大 1.9 點 vs 未承諾率 2.3%）。不可寫成因果中介分析。\n")

cat(if (HAS_C) "\n【方向】以分母一的 B−A 與 C−A 判讀\n"
    else "\n【方向】以分母一的 B−A 判讀（本選擇組無條件 C）\n")
dir <- ifelse(pr$BA1lo > 0, "中文有益",
       ifelse(pr$BA1hi < 0, "中文有害", "中文無定論"))
dirdf <- data.frame(模型 = pr$model, B = dir)
if (HAS_C) {
  dirdf$C <- ifelse(pr$CA1lo > 0, "英文有益",
             ifelse(pr$CA1hi < 0, "英文有害", "英文無定論"))
}
print(dirdf, row.names = FALSE)
cat("\n區間不含 0 者才算有方向。此處未做多重比較校正（描述性），\n")
cat("正式推論以 2b 的 Holm 校正結果為準。\n")

sub("2c. B vs C 單獨列出（語言效應）")
if (all(c("B", "C") %in% CONDS)) {
bc <- p2[p2$contrast == "B / C", c("model", "odds.ratio", "SE", "p.value")]
print(bc, digits = 3, row.names = FALSE)
cat("\nHolm 校正後仍顯著者:", sum(bc$p.value < .05), "／", nrow(bc), "\n")
cat("提醒：claude-opus-5 在 C-v2 曾 960 筆全數 refusal 而語意等價的 B-v2 正常，\n")
cat("      v2 資料（out/archive/responses_BC_v2_20260903.jsonl）須與本結果並陳。\n")
} else {
# 少了 B 或 C 就沒有語言對比。這裡必須明說跳過，否則空表會被誤讀成
# 「語言沒有效應」——那是沒測，不是測了沒差。
cat("選擇組只有條件 ", paste(CONDS, collapse = "/"),
    "，沒有 B 對 C 的對比可做，本小節跳過。\n",
    "（語言效應是 D4 的驗證性對比；捨棄條件 C 等於放棄這個研究問題。）\n", sep = "")
}

}   # if (MULTI_COND)：第 2 節結束

# ---------------------------------------------------------------------------
hr("3. 家族與層級")

fit3 <- geeglm(correct ~ family * tier, id = item_id, data = A,
               family = binomial, corstr = "exchangeable")
print(anova(fit3))
em3 <- emmeans(fit3, ~ tier | family, type = "response")
s3 <- summary(em3)
write.csv(s3, file.path(OUT, "T1_family_tier.csv"), row.names = FALSE)
print(s3, digits = 3)
cat("\n**層級是各家自己的產品定位，不是共同尺度。**\n")
cat("實測 Google 的 mid 勝過 OpenAI 的 frontier，故交互項必須保留，\n")
cat("不可只報 tier 的主效果。每個家族只有 3 個模型，家族層級以描述為主。\n")

# ---------------------------------------------------------------------------
hr("4. 未承諾單選率（次要結果指標；原研究未報告此量）")

d$noncommit <- 1 - d$committed
nc <- do.call(rbind, lapply(levels(d$model), function(m) {
  do.call(rbind, lapply(levels(d$condition), function(cc) {
    x <- subset(d, model == m & condition == cc)
    data.frame(model = m, condition = cc, n = nrow(x),
               noncommit = mean(x$noncommit))
  }))
}))
write.csv(nc, file.path(OUT, "C3_noncommit.csv"), row.names = FALSE)
print(reshape(nc[, c("model", "condition", "noncommit")], idvar = "model",
              timevar = "condition", direction = "wide"), digits = 3, row.names = FALSE)

if (MULTI_COND) {
fit4 <- geeglm(noncommit ~ condition, id = item_id, data = d,
               family = binomial, corstr = "exchangeable")
cat("\n條件對未承諾率的效應（合併九個模型）\n")
print(summary(pairs(emmeans(fit4, ~ condition, type = "response"),
                    adjust = ADJUST)), digits = 3)
}   # if (MULTI_COND)

# ---------------------------------------------------------------------------
hr("5. 回合間穩定度")

st <- do.call(rbind, lapply(levels(d$model), function(m) {
  do.call(rbind, lapply(levels(d$condition), function(cc) {
    x <- subset(d, model == m & condition == cc)
    sp <- split(x, droplevels(x$item_id))
    unan <- mean(sapply(sp, function(z) {
      a <- z$answer[z$committed == 1]
      length(a) == nrow(z) && length(unique(a)) == 1
    }))
    data.frame(model = m, condition = cc, single = mean(x$correct), unanimity = unan)
  }))
}))
write.csv(st, file.path(OUT, "R2_stability.csv"), row.names = FALSE)
print(st, digits = 3, row.names = FALSE)
cat("\nunanimity = 5 回合都作答且都選同一個選項的題目比例（不論對錯）\n")

sub("5b. 作答一致性的分佈（每題 5 回合的票數集中度）")
# unanimity 只有「全一致／不全一致」兩格，把 4:1 和 2:2:1 壓成同一類。
# 這裡改看每題的最大票數 k：5 回合中最常出現的那個作答標籤出現幾次。
#   k=5 完全一致；k=1 五回合五個不同答案。
# 未承諾（MULTI/NONE/UNCLEAR）以其類別當成一種標籤，因為「反覆不肯作答」
# 本身就是一種穩定行為，硬把它算成缺值會讓不穩定的模型看起來比較穩。
cons <- do.call(rbind, lapply(levels(d$model), function(m) {
  do.call(rbind, lapply(CONDS, function(cc) {
    x <- subset(d, model == m & condition == cc)
    if (!nrow(x)) return(NULL)
    sp <- split(x, droplevels(x$item_id))
    do.call(rbind, lapply(names(sp), function(iid) {
      w  <- sp[[iid]]
      tb <- sort(table(w$answer), decreasing = TRUE)
      tie <- length(tb) > 1 && tb[[1]] == tb[[2]]
      win <- names(tb)[1]
      data.frame(model = m, condition = cc, item_id = iid,
                 n_round = nrow(w), k_mode = as.integer(tb[[1]]),
                 n_distinct = length(tb),
                 all_committed = all(w$committed == 1),
                 mode_label = win, tie = tie,
                 # 眾數標籤是否正確；平手時不判定（與 P1 的多數決同一規則）。
                 mode_correct = if (tie) NA_integer_ else
                   as.integer(any(w$correct == 1 & w$answer == win)),
                 single_acc = mean(w$correct),
                 stringsAsFactors = FALSE)
    }))
  }))
}))
write.csv(cons, file.path(OUT, "S0_consistency_by_item.csv"), row.names = FALSE)

if (any(cons$n_round != 5))
  cat("**注意：有格子不是 5 回合（", paste(sort(unique(cons$n_round)),
      collapse = "/"), "），k 的尺度因此不可直接跨格比較。**\n", sep = "")

S1 <- do.call(rbind, lapply(
  split(cons, list(cons$model, cons$condition), drop = TRUE), function(z) {
    ni <- nrow(z)
    cnt <- sapply(5:1, function(k) sum(z$k_mode == k))
    data.frame(model = z$model[1], condition = z$condition[1], n_item = ni,
               k5 = cnt[1], k4 = cnt[2], k3 = cnt[3], k2 = cnt[4], k1 = cnt[5],
               pct_k5 = 100 * cnt[1] / ni,
               pct_k4up = 100 * (cnt[1] + cnt[2]) / ni,
               mean_k = mean(z$k_mode), mean_distinct = mean(z$n_distinct),
               stringsAsFactors = FALSE)
  }))
S1 <- S1[order(S1$condition, -S1$pct_k5), ]
write.csv(S1, file.path(OUT, "S1_consistency_dist.csv"), row.names = FALSE)
cat("\n每題最大票數 k 的分佈（題數；k5＝五回合同一答案）\n")
print(S1[, c("model", "condition", "k5", "k4", "k3", "k2", "k1",
             "pct_k5", "mean_k", "mean_distinct")],
      digits = 3, row.names = FALSE)

cat("\n k5 比例（每格 192 題）\n")
for (i in seq_len(nrow(S1))) {
  cat(sprintf("  %-28s %s %5.1f%% %s\n", S1$model[i], S1$condition[i],
              S1$pct_k5[i], strrep("#", round(S1$pct_k5[i] / 2))))
}

sub("5c. 一致性 × 正確性（一致但答錯＝系統性錯誤，不是取樣雜訊）")
S2 <- do.call(rbind, lapply(
  split(cons, list(cons$model, cons$condition), drop = TRUE), function(z) {
    u  <- z$k_mode == 5 & z$all_committed
    ok <- !is.na(z$mode_correct) & z$mode_correct == 1
    data.frame(model = z$model[1], condition = z$condition[1], n_item = nrow(z),
               一致正確 = sum(u & ok), 一致答錯 = sum(u & !ok),
               分歧正確 = sum(!u & ok), 分歧答錯 = sum(!u & !ok),
               pct_一致答錯 = 100 * sum(u & !ok) / nrow(z),
               check.names = FALSE, stringsAsFactors = FALSE)
  }))
S2 <- S2[order(S2$condition, S2$model), ]
write.csv(S2, file.path(OUT, "S2_consistency_outcome.csv"), row.names = FALSE)
print(S2, digits = 3, row.names = FALSE)
cat("一致＝5 回合都作答且同一選項；正確＝眾數標籤正確（平手不算正確）。\n")
cat("「一致答錯」是模型穩定地選錯，重複施測救不了；「分歧」才是取樣雜訊，\n")
cat("多數決對它有用。兩者的比例決定了『多跑幾次』能不能提高分數。\n")

sub("5d. 單次正確率依一致性分層（合併模型）")
S3 <- do.call(rbind, lapply(split(cons, list(cons$condition, cons$k_mode),
                                  drop = TRUE), function(z)
  data.frame(condition = z$condition[1], k_mode = z$k_mode[1],
             n_cell = nrow(z), single_acc = 100 * mean(z$single_acc),
             stringsAsFactors = FALSE)))
S3 <- S3[order(S3$condition, -S3$k_mode), ]
write.csv(S3, file.path(OUT, "S3_acc_by_consistency.csv"), row.names = FALSE)
print(S3, digits = 3, row.names = FALSE)
cat("n_cell＝題目×模型的格數（非題數）。這是描述性關聯，不是因果：\n")
cat("難題同時造成低一致與低正確，兩者共因。\n")

sub(sprintf("5e. 一致率的模型間對比（條件 %s，題目為叢集，%s 校正）",
            PRIMARY_COND, if (identical(ADJUST, "holm")) "Holm" else ADJUST))
cu <- subset(cons, condition == PRIMARY_COND)
cu$unan <- as.integer(cu$k_mode == 5 & cu$all_committed)
cu <- cu[order(cu$item_id, cu$model), ]
cu$item_id <- factor(cu$item_id); cu$model <- factor(cu$model)
fitU <- geeglm(unan ~ model, id = item_id, data = cu,
               family = binomial, corstr = "exchangeable")
cat("收斂:", conv(fitU), "  叢集數:", nlevels(cu$item_id), "\n")
print(anova(fitU))
emU <- emmeans(fitU, ~ model, type = "response")
write.csv(summary(emU), file.path(OUT, "S4_unanimity_marginal.csv"),
          row.names = FALSE)
print(summary(emU), digits = 3)
pU <- as.data.frame(pairs(emU, adjust = ADJUST))
write.csv(pU, file.path(OUT, "S4_unanimity_pairwise.csv"), row.names = FALSE)
cat("校正後顯著的模型對比:", sum(pU$p.value < .05), "／", nrow(pU), "\n")

if (MULTI_COND) {
  cu2 <- cons
  cu2$unan <- as.integer(cu2$k_mode == 5 & cu2$all_committed)
  cu2 <- cu2[order(cu2$item_id, cu2$model, cu2$condition), ]
  cu2$item_id <- factor(cu2$item_id)
  fitU2 <- geeglm(unan ~ condition, id = item_id, data = cu2,
                  family = binomial, corstr = "exchangeable")
  cat("\n條件對一致率的效應（合併模型）\n")
  print(summary(pairs(emmeans(fitU2, ~ condition, type = "response"),
                      adjust = ADJUST)), digits = 3)
}
cat("\n**尺度警語：** 每題只有 5 次抽樣，k 是一個很粗的穩定度估計，\n")
cat("單一題目的 k 不可解讀；只能看跨 192 題的分佈。擾動輪是 3 回合，\n")
cat("尺度不同，未併入本節。\n")

# ---------------------------------------------------------------------------
# 115 年獨立驗證只有第 0–5 節適用：沒有擾動輪，稽核與污染分析另由
# src/5b_validate_115.R 處理。不帶 --stop_after 時行為不變。
if (identical(STOP_AFTER, "5")) {
  hr("完成（--stop_after=5：只跑第 0–5 節）")
  cat("輸出目錄:", normalizePath(OUT), "\n")
  sink(); close(con)
  quit(save = "no", status = 0)
}

hr(sprintf("6. 選項擾動輪：等價性檢定（D2，等價界 ±%g 個百分點）",
           MARGIN * 100))

shuf_path <- INPUT_SHUF
if (!file.exists(shuf_path)) {
  cat("找不到", shuf_path, "，跳過。\n")
} else {
  sh <- load_scored(shuf_path)
  # 回應為空者人是判不了的，不算「待覆核」（與第 0 節一致）。
  pending <- sum(sh$source == "none" & sh$status != "empty")
  if (pending > 0) {
    cat("**警告：擾動輪尚有", pending, "則未經人工覆核。**\n")
    cat("未覆核者在分母一計為答錯，會低估擾動輪的正確率。\n")
    cat("以下改用分母二（有承諾單一選項者）比較，屬**初步結果**；\n")
    cat("覆核完成後重跑本節，改以分母一為準。\n\n")
    useA  <- subset(A,  committed == 1)
    useS  <- subset(sh, committed == 1)
    dn <- "分母二（初步）"
  } else {
    useA <- A; useS <- sh; dn <- "分母一"
  }
  ia <- tapply(useA$correct, list(as.character(useA$item_id),
                                  as.character(useA$model)), mean)
  is <- tapply(useS$correct, list(as.character(useS$item_id),
                                  as.character(useS$model)), mean)
  common <- intersect(rownames(ia), rownames(is))
  tost <- do.call(rbind, lapply(colnames(ia), function(m) {
    x <- ia[common, m]; y <- is[common, m]
    ok <- !is.na(x) & !is.na(y)
    dd <- y[ok] - x[ok]
    n <- length(dd); se <- sd(dd) / sqrt(n)
    # TOST：兩個單尾檢定，取較大的 p；等價 ⇔ 90% 區間落在 ±MARGIN 內
    t_lo <- (mean(dd) + MARGIN) / se; t_hi <- (mean(dd) - MARGIN) / se
    p <- max(pt(t_lo, n - 1, lower.tail = FALSE), pt(t_hi, n - 1))
    q <- qt(0.95, n - 1)
    data.frame(model = m, n_item = n, diff = mean(dd),
               lo90 = mean(dd) - q * se, hi90 = mean(dd) + q * se,
               p_tost = p, equivalent = p < .05)
  }))
  # 合併九個模型時**必須先壓成題目層級**。同一題在九個模型裡各出現一次，
  # 把 1,684 個「題目×模型」配對當成獨立觀測會把有效樣本數灌水約 9 倍，
  # 區間過窄、等價性 p 值過度樂觀。分析單位是題目，n = 192。
  dmat <- is[common, ] - ia[common, ]
  dd <- rowMeans(dmat, na.rm = TRUE)
  dd <- dd[is.finite(dd)]
  n <- length(dd); se <- sd(dd) / sqrt(n); q <- qt(0.95, n - 1)
  p <- max(pt((mean(dd) + MARGIN) / se, n - 1, lower.tail = FALSE),
           pt((mean(dd) - MARGIN) / se, n - 1))
  tost <- rbind(tost, data.frame(model = "（九模型合計）", n_item = n,
                                 diff = mean(dd), lo90 = mean(dd) - q * se,
                                 hi90 = mean(dd) + q * se, p_tost = p,
                                 equivalent = p < .05))
  write.csv(tost, file.path(OUT, "R1_shuffle_TOST.csv"), row.names = FALSE)
  cat("分母:", dn, "  等價界 ±", MARGIN * 100, "個百分點\n", sep = "")
  print(tost, digits = 3, row.names = FALSE)
  cat("\ndiff = 擾動後 − 原始順序。equivalent = TRUE 表示可正面主張等價，\n")
  cat("不是「檢定不顯著」而已。F3 家族的 Holm 校正對 TOST 從嚴，另附:\n")
  tost$p_holm <- p.adjust(tost$p_tost, method = ADJUST)
  print(tost[, c("model", "p_tost", "p_holm")], digits = 3, row.names = FALSE)
}

# ---------------------------------------------------------------------------
hr("7. 信度與測量品質")

sub("7a. 判讀者間信度（Cohen's κ）")
vd <- list.files("out/manual_review/verdicts", pattern = "\\.csv$", full.names = TRUE)
vd <- vd[!grepl("/_", vd)]
if (length(vd) < 2) {
  cat("目前只有", length(vd), "位評分者，κ 無法計算。\n")
  cat("協定要求兩位獨立判讀。第二位判完後，其匯出檔會存成\n")
  cat("verdicts/<另一個名字>.csv，屆時本節自動生效。\n")
  cat("注意：兩位評分者用 **Cohen's κ**；Fleiss 是三位以上才用。\n")
} else {
  a <- read.csv(vd[1], fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  b <- read.csv(vd[2], fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  key <- function(z) paste(z$item_id, z$model, z$condition, z$round, sep = "|")
  m <- merge(data.frame(k = key(a), va = a$verdict),
             data.frame(k = key(b), vb = b$verdict), by = "k")
  cat("共同判讀", nrow(m), "件\n")
  print(kappa2(m[, c("va", "vb")]))
  cat("原始一致率:", sprintf("%.1f%%", 100 * mean(m$va == m$vb)), "\n")
}

sub("7b. 重測信度：gemini 兩次獨立施測")
rt_path <- "out/gemini_retest.csv"
if (!file.exists(rt_path)) {
  cat("找不到", rt_path, "，跳過。\n")
} else {
  rt <- read.csv(rt_path, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  rt <- subset(rt, comparable == 1)
  if (!ALL_CONDS) {
    n0 <- nrow(rt); rt <- in_conds(rt)
    cat("依選擇組只保留條件", paste(CONDS, collapse = "/"), "：",
        n0, "→", nrow(rt), "列\n")
  }
  agg <- aggregate(same ~ model + condition, data = rt, FUN = function(z)
    c(n = length(z), agree = mean(z)))
  out <- data.frame(model = agg$model, condition = agg$condition,
                    n = agg$same[, "n"], agreement = agg$same[, "agree"])
  out$kappa <- mapply(function(m, cc) {
    x <- subset(rt, model == m & condition == cc)
    tryCatch(kappa2(x[, c("rerun", "recovered")])$value, error = function(e) NA)
  }, out$model, out$condition)
  write.csv(out, file.path(OUT, "R3_retest.csv"), row.names = FALSE)
  print(out, digits = 3, row.names = FALSE)
  cat("\n**此為事後機遇取得的資料**（gemini 併檔時把被換下的重跑資料留作重測），\n")
  cat("非預先登錄，報告時須標明。κ 的類別是模型選的選項，不是對錯。\n")
}

sub("7c. 自動萃取正確率（無偏盲判稽核，四批）")
# D5（2026-09-13 使用者定案）：稽核發現的不一致「照實報告，不回頭修正資料」。
#   9 件／25,920 = 0.035%，修了不改變任何結論，卻會讓被稽核的子集與未稽核的
#   部分產生差別性準確度。本節因此描述的是「產生研究結果的那條管線」本身。
# 本節從稽核目錄重算，**不寫死數字**。舊版是一行寫死的
#   cat("盲判稽核抽樣 200/200 …")，2026-09-12 補判 503 件之後它就停在舊數字上，
#   而且不會報錯——這正是要避免的失效模式。
wilson_ci <- function(k, n, z = 1.959964) {
  if (n == 0) return(c(NA_real_, NA_real_))
  p <- k / n; d <- 1 + z^2 / n
  h <- z * sqrt(p * (1 - p) / n + z^2 / (4 * n^2))
  c(((p + z^2 / (2 * n)) - h) / d, ((p + z^2 / (2 * n)) + h) / d)
}

audit_meta <- data.frame(
  batch = c("main_sample", "main_fallback", "shuffled_sample", "shuffled_fallback"),
  arm   = c("主施測", "主施測", "擾動輪", "擾動輪"),
  frame = c("隨機 種子20260904", "普查（全部退路）",
            "隨機 種子20260912", "普查（全部退路）"),
  stringsAsFactors = FALSE)

read_audit <- function(b) {
  d  <- file.path("out/review/audit", b)
  hp <- file.path(d, "extractor_hidden.csv")
  if (!file.exists(hp)) return(NULL)
  h  <- read.csv(hp, fileEncoding = "UTF-8-BOM", colClasses = "character")
  # 判定檔的命名與 7_audit_sample.py::score 的 glob 一致（*_*.csv），
  # 兩個已知的非判定檔要排除；sheet.csv 沒有底線故本來就不會中。
  vf <- setdiff(list.files(d, pattern = "_.*\\.csv$", full.names = TRUE),
                file.path(d, c("extractor_hidden.csv", "sheet.csv")))
  if (!length(vf)) return(NULL)
  v <- do.call(rbind, lapply(vf, function(f)
    read.csv(f, fileEncoding = "UTF-8-BOM", colClasses = "character")))
  v <- v[nzchar(trimws(v$verdict)), c("case_id", "verdict")]
  v <- v[!duplicated(v$case_id), ]
  m <- merge(h[, c("case_id", "item_id", "model", "condition", "round",
                   "auto", "method")], v, by = "case_id")
  m$batch <- b
  m$ok <- toupper(trimws(m$verdict)) == toupper(trimws(m$auto))
  m
}

aud <- do.call(rbind, lapply(audit_meta$batch, read_audit))
if (!is.null(aud) && nrow(aud) && !ALL_CONDS) {
  n0 <- nrow(aud); aud <- in_conds(aud)
  cat("稽核案件依選擇組只保留條件 ", paste(CONDS, collapse = "/"), "：",
      n0, " → ", nrow(aud), " 件\n",
      "（被排除的是未選條件的案件；判定本身早已完成，無須重新人工判讀）\n",
      sep = "")
}
if (is.null(aud) || !nrow(aud)) {
  cat("找不到任何稽核判定，跳過。重跑：python src/7_audit_sample.py --score --dir <目錄>\n")
} else {
  aud <- merge(aud, audit_meta, by = "batch")

  cat("四批稽核，合計", nrow(aud), "件，判讀者看不到萃取器的答案。\n")
  cat("**四批不可合併成單一正確率**——兩批隨機抽樣、兩批普查，抽樣框不同；\n")
  cat("  合併會把普查的退路案件當成隨機樣本，高估退路在母體中的權重。\n\n")

  b1 <- do.call(rbind, lapply(audit_meta$batch, function(b) {
    x <- aud[aud$batch == b, ]
    if (!nrow(x)) return(NULL)
    ci <- wilson_ci(sum(x$ok), nrow(x))
    data.frame(batch = b, arm = x$arm[1], frame = x$frame[1],
               n = nrow(x), agree = sum(x$ok),
               pct = 100 * mean(x$ok), lo = 100 * ci[1], hi = 100 * ci[2])
  }))
  print(b1, digits = 4, row.names = FALSE)

  # 母體的路徑組成（萃取器自動判定者），用來標示每一層的稽核涵蓋率。
  # R 端沒裝 jsonlite，故以 regex 掃 jsonl；欄位是固定序列化的，夠穩。
  pop_methods <- function(path) {
    if (!file.exists(path)) return(NULL)
    ln <- readLines(path, warn = FALSE)
    ln <- ln[grepl('"status"[[:space:]]*:[[:space:]]*"auto"', ln)]
    if (!ALL_CONDS) ln <- ln[grepl(COND_RE, ln)]   # 母體也只算選到的條件
    mm <- regmatches(ln, regexpr('"method"[[:space:]]*:[[:space:]]*"[^"]+"', ln))
    table(gsub('.*"([^"]+)"$', "\\1", mm))
  }
  pop <- list("主施測" = pop_methods("out/extracted.jsonl"),
              "擾動輪" = pop_methods("out/extracted_shuffled.jsonl"))

  cat("\n  按萃取路徑分層（論文放這張；主路徑與兩條退路的證據力差很多）\n")
  # 每一層只能用「抽樣框對得上」的那一批：declaration 取隨機樣本，
  # 兩條退路取普查。隨機樣本裡碰巧抽到的退路案件**不併進普查那一列**——
  # 併了就是把兩個抽樣框混在一起，分母會超過母體（普查已經是全部了）。
  b2 <- do.call(rbind, lapply(names(pop), function(a) {
    do.call(rbind, lapply(names(pop[[a]]), function(me) {
      census <- me != "declaration"
      keep <- aud$arm == a & aud$method == me &
        grepl(if (census) "_fallback$" else "_sample$", aud$batch)
      x  <- aud[keep, ]
      np <- as.integer(pop[[a]][[me]])
      fr <- if (census) "普查" else "隨機抽樣"
      if (!nrow(x)) return(data.frame(arm = a, method = me, frame = fr,
        n_pop = np, n_audit = 0L, agree = NA_integer_, pct = NA_real_,
        lo = NA_real_, hi = NA_real_, cover = 0))
      ci <- wilson_ci(sum(x$ok), nrow(x))
      data.frame(arm = a, method = me, frame = fr, n_pop = np,
                 n_audit = nrow(x), agree = sum(x$ok), pct = 100 * mean(x$ok),
                 lo = 100 * ci[1], hi = 100 * ci[2],
                 cover = 100 * nrow(x) / np)
    }))
  }))
  b2 <- b2[order(b2$arm, b2$method), ]
  print(b2, digits = 4, row.names = FALSE)
  cat("  cover = 稽核涵蓋率（%）。兩條退路是普查故為 100；declaration 是隨機抽樣。
")
  inc <- aud[aud$method != "declaration" & grepl("_sample$", aud$batch), ]
  if (nrow(inc)) {
    cat(sprintf(
      "  （隨機樣本另碰巧抽到退路案件 %d 件，%d 件一致；為抽樣框一致故未併入上表。）
",
      nrow(inc), sum(inc$ok)))
  }

  dis <- aud[!aud$ok, c("batch", "case_id", "item_id", "model", "condition",
                        "round", "auto", "verdict", "method")]
  dis <- dis[order(dis$batch, dis$case_id), ]
  cat(sprintf("\n  不一致 %d 件（逐件列出；D5 決定不回頭修正）\n", nrow(dis)))
  if (nrow(dis)) {
    print(dis, row.names = FALSE)
    nl <- sum(!toupper(dis$verdict) %in% c("MULTI", "NONE", "UNCLEAR"))
    cat(sprintf(
      "\n  %d 件是「萃取器給了字母、判讀者看不出來」（→ UNCLEAR／NONE），\n",
      nrow(dis) - nl))
    cat(sprintf("  只有 %d 件是真的選錯字母。方向是萃取器過度自信，不是系統性偏誤——\n", nl))
    cat("  這種錯誤會讓正確率往兩邊亂跑，不會固定替某個模型加分。\n")
  }

  write.csv(b1,  file.path(OUT, "A1_audit_by_batch.csv"),     row.names = FALSE)
  write.csv(b2,  file.path(OUT, "A2_audit_by_method.csv"),    row.names = FALSE)
  write.csv(dis, file.path(OUT, "A3_audit_disagreements.csv"), row.names = FALSE)
}
cat("\n重跑稽核本身: python src/7_audit_sample.py --score --dir out/review/audit/<批次>\n")
cat("**不可改引用人工覆核佇列的一致率**——那些全是萃取器失敗的案件，是有偏樣本。\n")

# ---------------------------------------------------------------------------
hr("8. 污染分析（D3：描述性敏感度檢查，不做推論性宣稱）")

cutoffs <- c("claude-opus-5" = "2026-05", "gpt-5.6-sol" = "2026-02-16",
             "gemini-3.1-pro-preview" = "2025-01", "claude-sonnet-5" = "2026-01",
             "gpt-5.6-terra" = "2026-02-16", "gemini-3.7-flash" = "2026-03",
             "claude-haiku-4-5-20251001" = "2025-07", "gpt-5.6-luna" = "2026-02-16",
             "gemini-3.1-flash-lite" = "2025-01")
EXAM113 <- "2024-10-06"; EXAM114 <- "2025-10-05"
crossing <- names(cutoffs)[cutoffs > EXAM113 & cutoffs < EXAM114]
cat("跨界組（可能見過 113、不可能見過 114）:\n  ", paste(crossing, collapse = "\n  "), "\n")

A$group <- ifelse(as.character(A$model) %in% crossing, "跨界", "對照")
cells <- aggregate(correct ~ model + group + year, data = A, FUN = mean)
w <- reshape(cells, idvar = c("model", "group"), timevar = "year", direction = "wide")
w$diff <- w$correct.113 - w$correct.114
write.csv(w, file.path(OUT, "D1_contamination_cells.csv"), row.names = FALSE)
print(w, digits = 3, row.names = FALSE)

did <- mean(w$diff[w$group == "跨界"]) - mean(w$diff[w$group == "對照"])
cat("\nDiD 點估計 =", sprintf("%+.1f 個百分點", did * 100),
    "（跨界組的 113−114 差 減去 對照組的）\n")

# 置換檢定：組別是模型層級的變項，只有 9 個模型。把標籤在模型間重新分派。
combs <- combn(9, length(crossing))
null <- apply(combs, 2, function(idx) {
  g <- rep("對照", 9); g[idx] <- "跨界"
  mean(w$diff[g == "跨界"]) - mean(w$diff[g == "對照"])
})
p_perm <- mean(abs(null) >= abs(did))
cat("跨模型置換檢定 p =", sprintf("%.3f", p_perm),
    " （", ncol(combs), " 種分派，解析度上限 p =",
    sprintf("%.3f", 1 / ncol(combs)), "）\n", sep = "")

sub("敏感度：剔除 gemini-3.1-flash-lite（訓練截止日為推定值）")
w2 <- subset(w, model != "gemini-3.1-flash-lite")
did2 <- mean(w2$diff[w2$group == "跨界"]) - mean(w2$diff[w2$group == "對照"])
nk2 <- sum(w2$group == "跨界")
combs2 <- combn(nrow(w2), nk2)
null2 <- apply(combs2, 2, function(idx) {
  g <- rep("對照", nrow(w2)); g[idx] <- "跨界"
  mean(w2$diff[g == "跨界"]) - mean(w2$diff[g == "對照"])
})
cat("DiD =", sprintf("%+.1f 個百分點", did2 * 100),
    "  置換檢定 p =", sprintf("%.3f", mean(abs(null2) >= abs(did2))),
    sprintf("（%d 種分派，解析度上限 p = %.3f）", ncol(combs2), 1 / ncol(combs2)), "\n")

cat("\n**本節不作因果宣稱。四項限制:**\n")
cat("  1. 跨界組僅 3 個模型，且與家族、層級共線（3 個裡 2 個是 Google、2 個是 economy）\n")
cat("  2. 平行趨勢假設不可檢驗（只有兩個時點）\n")
cat("  3. gemini-3.1-flash-lite 的訓練截止日為推定值\n")
cat("  4. 置換檢定的解析度上限為 p =", sprintf("%.3f", 1 / ncol(combs)),
    "，不可能得到 p < 0.01\n")
cat("結論措辭應為「未見污染優勢的證據」，不可寫成「證實無污染」。\n")

# ---------------------------------------------------------------------------
hr("完成")
cat("輸出目錄:", normalizePath(OUT), "\n")
print(data.frame(file = list.files(OUT)), row.names = FALSE)
