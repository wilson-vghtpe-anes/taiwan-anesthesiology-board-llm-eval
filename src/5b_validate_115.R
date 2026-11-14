#!/usr/bin/env Rscript
# ---------------------------------------------------------------------------
# 5b_validate_115.R — 115 年獨立驗證的跨年度比較（2026-10-31 使用者決定）
#
# 115 年單獨列為獨立驗證，不併入主要分析。115 年本身的正確率、條件效應、
# 一致性由 5_analyze.R 以相同規格產生：
#   Rscript src/5_analyze.R --selection=ABT_v115 --stop_after=5
# 本檔只做跨年度比較：
#   V1 共同 8 個模型 115 年 − 113／114 年
#   V2 同上，排除重用舊題內容的 115 年題目（V0_item_reuse.csv）
#   V3 模型排序的一致性
#   V4 污染：114 年 − 115 年的差異中差異（描述性，同 D3）
#   V5 gemini-3.8-flash 三個年度（同日施測，無施測時間差）
#
# 輸入：out/scored_ABT.csv、out/scored_ABT_v115.csv、out/scored_ABT_g38.csv、
#       out/analysis_ABT_v115/V0_item_reuse.csv
# 輸出：out/analysis_ABT_v115/V*.csv、validation_log.txt
#
# 兩個時期的題目不同，差值的單位是題目：先把每題壓成平均，再做不配對的
# Welch 區間（題目層級，與主分析的條件差同一理由）。差值同時反映模型與
# 試題難度，不能解讀成模型能力的變化。
# ---------------------------------------------------------------------------
OUT <- "out/analysis_ABT_v115"
COND <- "A"
MARGIN <- 0.05
con <- file(file.path(OUT, "validation_log.txt"), open = "wt", encoding = "UTF-8")
sink(con, split = TRUE)
hr <- function(t) cat("\n", strrep("=", 78), "\n", t, "\n", strrep("=", 78), "\n", sep = "")

rd <- function(p) read.csv(p, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
prior <- subset(rd("out/scored_ABT.csv"), condition == COND)
v115  <- subset(rd("out/scored_ABT_v115.csv"), condition == COND)
g38   <- subset(rd("out/scored_ABT_g38.csv"), condition == COND)
reuse <- rd(file.path(OUT, "V0_item_reuse.csv"))
models <- intersect(unique(prior$model), unique(v115$model))
cat("條件", COND, "；共同模型", length(models), "個：", paste(models, collapse = "、"), "\n")
cat("113／114 年", length(unique(prior$item_id)), "題；115 年",
    length(unique(v115$item_id)), "題；重用舊題內容者", sum(reuse$reused), "題\n")

item_mean <- function(x) tapply(x$correct, x$item_id, mean)

# 題目層級的不配對差（b − a），可指定信賴水準
welch <- function(a, b, conf = .95) {
  r <- t.test(b, a, var.equal = FALSE, conf.level = conf)
  c(diff = unname(mean(b) - mean(a)), lo = r$conf.int[1], hi = r$conf.int[2],
    p = r$p.value, df = unname(r$parameter),
    se = unname((mean(b) - mean(a)) / r$statistic))
}
tost <- function(est, se, df, m = MARGIN)
  max(pt((est + m) / se, df, lower.tail = FALSE), pt((est - m) / se, df))

compare <- function(p115) {
  rows <- do.call(rbind, lapply(models, function(m) {
    a <- item_mean(subset(prior, model == m)); b <- item_mean(subset(p115, model == m))
    w <- welch(a, b)
    data.frame(model = m, acc_prior = mean(a), acc_115 = mean(b), diff = w[["diff"]],
               lo = w[["lo"]], hi = w[["hi"]], p = w[["p"]])
  }))
  rows$p_holm <- p.adjust(rows$p, "holm")
  a <- item_mean(subset(prior, model %in% models)); b <- item_mean(subset(p115, model %in% models))
  w <- welch(a, b); w90 <- welch(a, b, .90)
  pool <- data.frame(model = "（8 模型合計）", acc_prior = mean(a), acc_115 = mean(b),
                     diff = w[["diff"]], lo = w[["lo"]], hi = w[["hi"]], p = w[["p"]],
                     p_holm = NA, lo90 = w90[["lo"]], hi90 = w90[["hi"]],
                     p_tost = tost(w[["diff"]], w[["se"]], w[["df"]]))
  rows$lo90 <- rows$hi90 <- rows$p_tost <- NA
  rbind(rows, pool[, names(rows)])
}

hr("V1. 共同 8 個模型：115 年 − 113／114 年（條件 A、單次作答、分母一）")
v1 <- compare(v115)
write.csv(v1, file.path(OUT, "V1_prior_vs_115.csv"), row.names = FALSE)
print(v1, digits = 3, row.names = FALSE)

hr("V2. 敏感度：排除重用舊題內容的 115 年題目")
keep <- reuse$item_id[reuse$reused == 0]
cat("保留", length(keep), "題\n")
v2 <- compare(subset(v115, item_id %in% keep))
write.csv(v2, file.path(OUT, "V2_prior_vs_115_noreuse.csv"), row.names = FALSE)
print(v2, digits = 3, row.names = FALSE)
rr <- item_mean(subset(v115, model %in% models & item_id %in% reuse$item_id[reuse$reused == 1]))
kk <- item_mean(subset(v115, model %in% models & item_id %in% keep))
cat(sprintf("\n115 年 8 模型：重用題 %.1f%%（%d 題）、其餘 %.1f%%（%d 題）\n",
            100 * mean(rr), length(rr), 100 * mean(kk), length(kk)))

hr("V3. 模型排序的一致性（共同 8 個模型）")
m8 <- v1[v1$model %in% models, ]
sp <- suppressWarnings(cor.test(m8$acc_prior, m8$acc_115, method = "spearman"))
cat(sprintf("Spearman rho = %.3f，p = %.4f\n", sp$estimate, sp$p.value))
write.csv(data.frame(rho = unname(sp$estimate), p = sp$p.value),
          file.path(OUT, "V3_rank.csv"), row.names = FALSE)

hr("V4. 污染：114 年 − 115 年的差異中差異（描述性，同 D3，不作因果宣稱）")
# 截止日與 5_analyze.R 第 8 節相同。截止日晚於 114 年筆試者可能見過 114 年；
# 沒有任何模型可能見過 115 年。
cutoffs <- c("claude-opus-5" = "2026-05", "gpt-5.6-sol" = "2026-02-16",
             "gemini-3.1-pro-preview" = "2025-01", "claude-sonnet-5" = "2026-01",
             "gpt-5.6-terra" = "2026-02-16",
             "claude-haiku-4-5-20251001" = "2025-07", "gpt-5.6-luna" = "2026-02-16",
             "gemini-3.1-flash-lite" = "2025-01")
EXAM114 <- "2025-10-05"
stopifnot(setequal(names(cutoffs), models))
seen <- names(cutoffs)[cutoffs > EXAM114]
cat("可能見過 114 年:", paste(seen, collapse = "、"), "\n")
cat("不可能見過 114 年:", paste(setdiff(models, seen), collapse = "、"), "\n")

did <- function(ms, p115) {
  d <- sapply(ms, function(m)
    mean(item_mean(subset(prior, model == m & year == 114))) -
      mean(item_mean(subset(p115, model == m))))
  g <- ms %in% seen
  obs <- mean(d[g]) - mean(d[!g])
  cb <- combn(length(ms), sum(g))
  nul <- apply(cb, 2, function(i) mean(d[i]) - mean(d[-i]))
  list(d = d, obs = obs, p = mean(abs(nul) >= abs(obs) - 1e-12), n = ncol(cb))
}
r1 <- did(models, v115)
r2 <- did(setdiff(models, "gemini-3.1-flash-lite"), v115)
r3 <- did(models, subset(v115, item_id %in% keep))
v4 <- data.frame(analysis = c("主要", "剔除 gemini-3.1-flash-lite", "排除重用題"),
                 did = c(r1$obs, r2$obs, r3$obs), p_perm = c(r1$p, r2$p, r3$p),
                 n_assign = c(r1$n, r2$n, r3$n))
v4$p_floor <- 1 / v4$n_assign
write.csv(v4, file.path(OUT, "V4_contamination_did.csv"), row.names = FALSE)
print(v4, digits = 3, row.names = FALSE)
cat("\n各模型 114 年 − 115 年（個百分點）\n")
print(round(r1$d * 100, 1))
cat("did > 0 表示可能見過 114 年的模型，由 114 到 115 年掉得比較多（污染假說的方向）。\n")

hr("V5. gemini-3.8-flash：三個年度同日施測（無施測時間差，僅描述）")
g <- item_mean(subset(g38, year %in% c(113, 114)))
gb <- item_mean(subset(g38, year == 115))
w <- welch(g, gb)
v5 <- data.frame(acc_prior = mean(g), acc_115 = mean(gb), diff = w[["diff"]],
                 lo = w[["lo"]], hi = w[["hi"]], p = w[["p"]])
write.csv(v5, file.path(OUT, "V5_g38_years.csv"), row.names = FALSE)
print(v5, digits = 3, row.names = FALSE)

sink(); close(con)
