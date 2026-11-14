# 自 src/5_analyze.R 移出（2026-10-31 使用者決定取消認知層次分析）。不再執行，留作可重現性紀錄。
# §7d 判讀者間信度與 §9 子群分析；依賴主檔的 A、prep、conv、sub、hr、OUT、ADJUST 等物件。

sub("7d. 認知層次分類的判讀者間信度（五位評分者）")
# 與 7a 的 κ 是兩回事：7a 的類別是「模型選了哪個選項」、鍵是回應；
# 這裡的類別是「這題要不要記憶以外的能力」、鍵是題目，共 192 列。
#
# D6（2026-09-13 使用者決定改為五位評分者；以下分析計畫寫於任何判讀之前）
#   主要指標  Fleiss' κ（多位評分者、名目、每題評分人數相同）。
#             95% CI 以**題目為單位的 bootstrap**（B = 2000）——irr::kappam.fleiss
#             給的 SE 是「κ = 0」虛無假設下的，不能拿來做信賴區間。
#   並列報告  Gwet AC1：二分類的盛行率若偏斜（例如 recall 佔七成），κ 會在高一致率
#             下仍偏低（kappa paradox）。AC1 不受此影響，兩者一起報才看得出是
#             「真的不一致」還是「盛行率造成的低 κ」。
#             Krippendorff α（名目）：容許缺值，期中結果（有人還沒判完）也能算。
#   評分者層  兩兩 Cohen κ（五人 10 對）、每位評分者的 recall 比例與 Cochran's Q
#             （同一批題目的相關樣本，檢定評分者間是否有系統性偏向某一類）、
#             留一評分者的 Fleiss' κ（找出拉低一致性的單一評分者）。
#   票數分佈  5:0／4:1／3:2 的題數。3:2 題由 §9e 做敏感度分析。
#   多數決只決定分析用類別，**不改動**本節讀的原始判讀檔，故本節前後跑都相同；
#   但論文要報的是這裡的原始一致性，不是多數決後的資料。
COG_EXPECT <- 5
COG_BOOT   <- 2000

# counts：題目 × 2 的矩陣（每題投 recall、non_recall 的人數），每列總和相同。
fleiss_k <- function(counts) {
  n  <- sum(counts[1, ])
  pa <- mean(rowSums(counts * (counts - 1)) / (n * (n - 1)))
  pk <- colSums(counts) / sum(counts)
  pe <- sum(pk^2)
  c(pa = pa, pe = pe, kappa = (pa - pe) / (1 - pe))
}
gwet_ac1 <- function(counts) {
  n  <- sum(counts[1, ])
  pa <- mean(rowSums(counts * (counts - 1)) / (n * (n - 1)))
  pk <- colSums(counts) / sum(counts)
  pe <- sum(pk * (1 - pk)) / (ncol(counts) - 1)
  (pa - pe) / (1 - pe)
}

cv <- list.files("out/classify/verdicts", pattern = "\\.csv$", full.names = TRUE)
cv <- cv[!grepl("/_", basename(cv))]
if (length(cv) < 2) {
  cat("目前只有", length(cv), "位評分者的分類，一致性無法計算。\n")
  cat("流程：五位各自用 out/classify/classify.html 判完 192 題 → 匯出 →\n")
  cat("      python src/9_classify_ingest.py ingest → 本節自動生效。\n")
} else {
  rl <- lapply(cv, function(f) {
    z <- read.csv(f, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE,
                  colClasses = "character")
    z <- z[nzchar(trimws(z$cog_level)), ]
    setNames(trimws(z$cog_level), z$item_id)
  })
  names(rl) <- tools::file_path_sans_ext(basename(cv))
  ids <- sort(unique(unlist(lapply(rl, names))))
  RM  <- sapply(rl, function(v) unname(v[ids]))        # 題目 × 評分者，NA = 未判
  rownames(RM) <- ids
  nr <- ncol(RM)
  full <- RM[complete.cases(RM), , drop = FALSE]
  cat("評分者", nr, "位:", paste(colnames(RM), collapse = "、"),
      "  至少一人判過", nrow(RM), "題  全員判過", nrow(full), "題\n")
  if (nr != COG_EXPECT)
    cat("**注意：協定為", COG_EXPECT, "位，目前", nr,
        "位。以下為期中結果，不可寫進論文。**\n")

  cnt <- cbind(recall = rowSums(full == "recall"),
               non_recall = rowSums(full == "non_recall"))
  fk  <- fleiss_k(cnt)
  ac1 <- gwet_ac1(cnt)
  set.seed(20260913)
  bt <- replicate(COG_BOOT, {
    b <- cnt[sample.int(nrow(cnt), replace = TRUE), , drop = FALSE]
    c(fleiss_k(b)["kappa"], ac1 = gwet_ac1(b))
  })
  ci_k   <- quantile(bt[1, ], c(.025, .975), na.rm = TRUE)
  ci_ac1 <- quantile(bt[2, ], c(.025, .975), na.rm = TRUE)
  num <- ifelse(RM == "recall", 1, ifelse(RM == "non_recall", 2, NA))
  # 評分者 × 題目，容許 NA。全部題目只出現一類時 α 無定義，irr 會報錯。
  ka  <- tryCatch(kripp.alpha(t(num), method = "nominal"),
                  error = function(e) list(value = NA_real_))

  # Cochran's Q：評分者間的 recall 比例是否不同（題目為區組）
  X  <- (full == "recall") * 1
  Gj <- colSums(X); Li <- rowSums(X); k <- ncol(X)
  den <- k * sum(Li) - sum(Li^2)
  Qr <- if (den > 0) (k - 1) * (k * sum(Gj^2) - sum(Gj)^2) / den else NA
  pQ <- if (is.na(Qr)) NA else pchisq(Qr, k - 1, lower.tail = FALSE)

  k1 <- data.frame(n_items = nrow(full), n_raters = nr,
                   pct_agree_pairs = fk[["pa"]], pe = fk[["pe"]],
                   fleiss_kappa = fk[["kappa"]], fk_lo = ci_k[[1]], fk_hi = ci_k[[2]],
                   gwet_ac1 = ac1, ac1_lo = ci_ac1[[1]], ac1_hi = ci_ac1[[2]],
                   kripp_alpha = ka$value, kripp_n_items = nrow(RM),
                   unanimous_pct = mean(cnt[, 1] %in% c(0, nr)),
                   cochran_q = Qr, cochran_df = k - 1, cochran_p = pQ)
  write.csv(k1, file.path(OUT, "K1_cog_agreement.csv"), row.names = FALSE)
  cat(sprintf("\nFleiss' κ     = %.3f（95%% CI %.3f–%.3f，題目 bootstrap B=%d）\n",
              fk[["kappa"]], ci_k[[1]], ci_k[[2]], COG_BOOT))
  cat(sprintf("Gwet AC1      = %.3f（95%% CI %.3f–%.3f）\n", ac1, ci_ac1[[1]], ci_ac1[[2]]))
  cat(sprintf("Krippendorff α = %.3f（名目；含未全員判完的題，共 %d 題）\n",
              ka$value, nrow(RM)))
  cat(sprintf("兩兩配對一致率 %.1f%%   全體一致的題目 %.1f%%   機遇一致 pe = %.3f\n",
              100 * fk[["pa"]], 100 * k1$unanimous_pct, fk[["pe"]]))

  sub("7d-1. 票數分佈")
  vt <- as.data.frame(table(n_non_recall = factor(cnt[, "non_recall"], levels = 0:nr)))
  vt$split <- sprintf("%d:%d", nr - as.integer(as.character(vt$n_non_recall)),
                      as.integer(as.character(vt$n_non_recall)))
  vt$pct <- 100 * vt$Freq / nrow(full)
  write.csv(vt, file.path(OUT, "K4_cog_votes.csv"), row.names = FALSE)
  print(vt[, c("split", "Freq", "pct")], digits = 3, row.names = FALSE)
  cat("split = recall:non_recall 的票數。最小多數（五人時 3:2）的題目在 §9e 做敏感度分析。\n")

  sub("7d-2. 評分者層級：recall 比例、看過答案、留一評分者 Fleiss' κ")
  saw <- sapply(cv, function(f) {
    z <- read.csv(f, fileEncoding = "UTF-8-BOM", colClasses = "character")
    z <- z[nzchar(trimws(z$cog_level)), ]
    mean(trimws(z$saw_answer) %in% c("1", "true", "TRUE", "yes"))
  })
  k3 <- data.frame(rater = colnames(RM), n_rated = colSums(!is.na(RM)),
                   recall_pct = 100 * colMeans(full == "recall"),
                   saw_answer_pct = 100 * unname(saw),
                   fleiss_without = if (nr >= 3) sapply(seq_len(nr), function(j) {
                     s <- full[, -j, drop = FALSE]
                     fleiss_k(cbind(rowSums(s == "recall"),
                                    rowSums(s == "non_recall")))[["kappa"]]
                   }) else NA)
  write.csv(k3, file.path(OUT, "K3_cog_raters.csv"), row.names = FALSE)
  print(k3, digits = 3, row.names = FALSE)
  cat(sprintf("\nCochran's Q = %.2f，df = %d，p = %s（評分者間 recall 比例是否不同）\n",
              Qr, k - 1, format.pval(pQ, digits = 3)))
  cat("fleiss_without = 拿掉該評分者後其餘人的 Fleiss' κ；明顯高於整體者＝此人拉低一致性。\n")
  cat("若 Cochran's Q 顯著，代表有評分者系統性偏向某一類，是判定準則的閾值\n")
  cat("理解不同，而非隨機誤差——應在論文中說明，不可剔除該評分者重算後只報較高的數字。\n")

  sub("7d-3. 兩兩 Cohen κ")
  pr_ <- combn(colnames(RM), 2)
  k2 <- do.call(rbind, lapply(seq_len(ncol(pr_)), function(j) {
    a <- pr_[1, j]; b <- pr_[2, j]
    ok <- !is.na(RM[, a]) & !is.na(RM[, b])
    kv <- tryCatch(kappa2(data.frame(RM[ok, a], RM[ok, b]))$value,
                   error = function(e) NA_real_)
    data.frame(rater_a = a, rater_b = b, n = sum(ok),
               agree_pct = 100 * mean(RM[ok, a] == RM[ok, b]), cohen_kappa = kv)
  }))
  write.csv(k2, file.path(OUT, "K2_cog_pairwise.csv"), row.names = FALSE)
  print(k2, digits = 3, row.names = FALSE)
  cat(sprintf("兩兩 κ 中位數 %.3f（範圍 %.3f–%.3f）\n",
              median(k2$cohen_kappa, na.rm = TRUE),
              min(k2$cohen_kappa, na.rm = TRUE), max(k2$cohen_kappa, na.rm = TRUE)))

  cat("\n（一致率不是 κ：兩類分佈越不均，同樣的 κ 會對應越高的一致率。）\n")
  if (!is.na(fk[["kappa"]]) && fk[["kappa"]] < 0.5) {
    cat("\n** Fleiss' κ < 0.5。HANDOFF §17：認知層次的 κ 落在 0.5–0.7 是正常水準；\n")
    cat("   偏低時那是「認知層次難以可靠分類」這個發現本身，要誠實報告，\n")
    cat("   不可靜靜以多數決蓋掉。子群分析的解讀必須連同這個 κ 與 §9e 一起寫。**\n")
    if (ac1 - fk[["kappa"]] > 0.2)
      cat("   AC1 明顯高於 κ：低 κ 至少部分來自類別盛行率偏斜（kappa paradox），\n",
          "  兩者並陳並說明。\n", sep = "")
  }
}


# ---------------------------------------------------------------------------
hr("9. 認知層次子群分析（recall vs non_recall）")

# 資料來源是 out/classify/consensus.csv（9_classify_ingest.py consensus 產生）。
# 不直接讀 corpus.jsonl 的 cog_type 是因為本機 R 沒裝 jsonlite；兩者內容相同，
# apply 只是把同一份裁決結果寫進 corpus 供 Python 端使用。
#
# **預先登錄的預期**（HANDOFF §17，寫於看到任何分類結果之前，2026-09-12）：
#   九個模型中有六個在 89–94%，天花板效應會壓縮 recall 與 non_recall 的差距。
#   若 model × cog_level 交互項顯著，效應預期主要由有作答空間的三個模型
#   （haiku 66.7%、flash-lite 80.0%、luna 86.4%）撐起。
# 事後若結果不同，要照這段原文對照報告，不可改寫這段。
cog_path <- "out/classify/consensus.csv"
if (!file.exists(cog_path)) {
  cat("找不到", cog_path, "，跳過本節。\n")
  cat("認知層次尚未分類完成，見 HANDOFF §17。流程：\n")
  cat("  五位評分者判讀 → 9_classify_ingest.py ingest → 本檔 7d 取一致性 →\n")
  cat("  consensus（多數決）→ 本節自動生效。\n")
} else {
  cg <- read.csv(cog_path, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  cg <- cg[, c("item_id", "cog_level")]
  cat("分類涵蓋", nrow(cg), "題　", paste(sprintf("%s %d",
      names(table(cg$cog_level)), table(cg$cog_level)), collapse = "　"), "\n")

  G <- merge(A, cg, by = "item_id")
  miss <- nlevels(A$item_id) - length(unique(G$item_id))
  if (miss > 0) cat("注意：", miss, "題沒有分類，本節分母以有分類者為準。\n")
  G$cog_level <- factor(G$cog_level, levels = c("recall", "non_recall"))
  G <- prep(G)   # 合併會打亂列序；GEE 要求同一叢集相鄰，這一步不可省

  ni <- unique(G[, c("item_id", "cog_level")])
  cat("題數 ", paste(sprintf("%s %d", levels(ni$cog_level),
      table(ni$cog_level)), collapse = "　"), "\n")
  print(table(年度 = unique(merge(unique(A[, c("item_id", "year")]), cg,
              by = "item_id"))$year,
              認知層次 = unique(merge(unique(A[, c("item_id", "year")]), cg,
              by = "item_id"))$cog_level))
  small <- min(table(ni$cog_level))
  if (small < 30) cat("\n注意：較少的一層只有", small,
      "題，題目層級的 CI 會很寬；解讀時以區間為準，不要只看點估計。\n")

  sub("9a. GEE：correct ~ model * cog_level（叢集＝題目，條件 A、分母一）")
  # 不對每個子群各跑一次卡方——那會丟掉叢集結構，也沒做多重比較校正。
  fit9 <- geeglm(correct ~ model * cog_level, id = item_id, data = G,
                 family = binomial, corstr = "exchangeable")
  cat("收斂:", conv(fit9), "  叢集數:", length(unique(G$item_id)), "\n")
  an9 <- anova(fit9)
  print(an9)

  sub("9b. 各模型 × 認知層次的邊際正確率")
  em9 <- emmeans(fit9, ~ cog_level | model, regrid = "response")
  s9 <- as.data.frame(summary(em9))
  write.csv(s9, file.path(OUT, "G1_cog_marginal.csv"), row.names = FALSE)
  print(s9, digits = 3, row.names = FALSE)

  sub("9c. 每個模型的 non_recall − recall 差距（Holm 校正，9 個對比）")
  p9 <- as.data.frame(pairs(em9, reverse = TRUE))   # non_recall − recall
  p9$p_holm <- p.adjust(p9$p.value, method = ADJUST)
  inter <- an9[grep(":", rownames(an9)), ]
  p9$interaction_p <- if (nrow(inter)) inter$`P(>|Chi|)`[1] else NA
  write.csv(p9, file.path(OUT, "G2_cog_interaction.csv"), row.names = FALSE)
  print(p9[, c("model", "estimate", "SE", "p.value", "p_holm")],
        digits = 3, row.names = FALSE)
  cat("\nestimate = non_recall 正確率 − recall 正確率（機率尺度，負值＝非記憶題較差）\n")
  if (nrow(inter)) {
    cat(sprintf("model × cog_level 交互項 Wald χ²(%g) = %.2f，p = %.4f\n",
        inter$Df[1], inter$X2[1], inter$`P(>|Chi|)`[1]))
    cat(if (inter$`P(>|Chi|)`[1] < .05)
      "→ 交互項顯著：各模型受認知層次影響的程度不同。對照 §17 的預先登錄預期檢視。\n"
      else
      "→ 交互項不顯著：沒有證據顯示各模型受認知層次影響的程度不同。\n  這不等於「各模型一樣」——天花板效應下本研究對交互項的檢定力有限。\n")
  }

  sub("9d. 合併所有模型的認知層次主效果（次要，僅描述）")
  em9b <- emmeans(fit9, ~ cog_level, regrid = "response")
  print(summary(em9b), digits = 3)
  print(pairs(em9b, reverse = TRUE), digits = 3)
  cat("\n此對比在模型間平均，模型組成一改就會變，僅供描述，不作主要宣稱。\n")

  # D6 的配套敏感度分析（2026-09-13，寫於任何判讀之前）。
  # 多數決把 3:2 與 5:0 當成一樣確定的類別；分類誤差會把兩層的差距往 0 拉
  # （非差別性誤分類的衰減偏誤），所以主分析若「不顯著」，可能只是類別不純。
  if (!all(c("strength", "n_non_recall", "n_raters") %in% names(read.csv(
      cog_path, fileEncoding = "UTF-8-BOM", nrows = 1)))) {
    cat("\nconsensus.csv 是舊格式（無票數欄），跳過 9e/9f。重跑 9_classify_ingest.py consensus。\n")
  } else {
    cg2 <- read.csv(cog_path, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)

    sub("9e. 敏感度：剔除最小多數（weak，五人時 3:2）的題目")
    keep <- cg2$item_id[cg2$strength != "weak"]
    cat("剔除", sum(cg2$strength == "weak"), "題，保留", length(keep), "題\n")
    Ge <- prep(droplevels(G[G$item_id %in% keep, ]))
    Ge$cog_level <- factor(Ge$cog_level, levels = c("recall", "non_recall"))
    if (min(table(unique(Ge[, c("item_id", "cog_level")])$cog_level)) < 10) {
      cat("剔除後有一層少於 10 題，GEE 不穩定，不跑。照實報告題數即可。\n")
    } else {
      fit9e <- geeglm(correct ~ model * cog_level, id = item_id, data = Ge,
                      family = binomial, corstr = "exchangeable")
      cat("收斂:", conv(fit9e), "  叢集數:", length(unique(Ge$item_id)), "\n")
      an9e <- anova(fit9e)
      print(an9e)
      p9e <- as.data.frame(pairs(emmeans(fit9e, ~ cog_level | model,
                                         regrid = "response"), reverse = TRUE))
      p9e$p_holm <- p.adjust(p9e$p.value, method = ADJUST)
      cmp <- merge(p9[, c("model", "estimate", "p_holm")],
                   p9e[, c("model", "estimate", "p_holm")],
                   by = "model", suffixes = c("_main", "_noweak"))
      write.csv(cmp, file.path(OUT, "G3_cog_sensitivity_noweak.csv"), row.names = FALSE)
      print(cmp, digits = 3, row.names = FALSE)
      cat("\n_main = 主分析（全部題目），_noweak = 剔除 3:2 題。\n")
      cat("差距在剔除後明顯變大 → 主分析被分類不確定性稀釋；方向相反 → 主分析結論不穩健。\n")
    }

    sub("9f. 敏感度：以票數比例取代二分類別（correct ~ model * p_non）")
    # p_non = 投 non_recall 的人數 / 評分者人數，保留 3:2 與 5:0 的差別。
    cg2$p_non <- cg2$n_non_recall / cg2$n_raters
    Gf <- merge(A, cg2[, c("item_id", "p_non")], by = "item_id")
    Gf <- prep(Gf)
    fit9f <- geeglm(correct ~ model * p_non, id = item_id, data = Gf,
                    family = binomial, corstr = "exchangeable")
    cat("收斂:", conv(fit9f), "\n")
    print(anova(fit9f))
    tr <- as.data.frame(summary(emtrends(fit9f, ~ model, var = "p_non")))
    write.csv(tr, file.path(OUT, "G4_cog_votes_trend.csv"), row.names = FALSE)
    print(tr, digits = 3, row.names = FALSE)
    cat("\np_non.trend = p_non 從 0（全體判 recall）到 1（全體判 non_recall）時的 log-odds 變化。\n")
    cat("本節為敏感度分析，主要宣稱仍以 9a–9c 為準。\n")
  }
}

