# LLMs on the Taiwan Anesthesiology Specialist Board Written Examination

Code and data for a comparative evaluation of 9 large language models (3 vendors × 3 product tiers) on the
Taiwan Anesthesiology Specialist Board written examination: the 2024 and 2025 examinations (main item bank,
192 items) and the 2026 examination, held after the models' training cutoffs (validation, 99 items).

## What is and is not included

**Included:** all analysis code, the system prompts (`out/prompt_spec.json`), every raw model response,
the extracted answers, the scored data, the analysis outputs, and the manual adjudication and blinded audit verdicts.

**Not included:** the examination items and answer keys. They are published by the Taiwan Society of
Anesthesiologists and can be downloaded from its official website. Files in this repository identify items
only by ID (`113-001` = 2024 examination item 1, `114-` = 2025, `115-` = 2026; years follow the ROC calendar).
The HTML review pages and API batch request files are left out for the same reason, because they contain item text.

## Layout

| Path | Contents |
|---|---|
| `config.yaml` | Models, API settings, conditions, scoring and selection settings |
| `src/` | Pipeline scripts (see below) |
| `data/excluded.csv`, `data/y115/excluded.csv` | Items excluded because they contain images, with reasons |
| `out/responses*.jsonl` | Raw responses. `responses.jsonl`: 2024–2025 main runs; `responses_shuffled.jsonl`: option-order run; `responses_gemini_recovered.jsonl`: recovered Google batch; `responses_115.jsonl`: 2026; `responses_g38.jsonl`: gemini-3.8-flash, all years |
| `out/extracted*.jsonl` | Answers extracted by the rule-based parser |
| `out/scored_ABT*.csv`, `out/score_by_cell_ABT*.csv` | Scored data, main analysis (ABT: conditions A and B, with truncated responses reviewed) |
| `out/scored_AB*.csv`, `out/score_by_cell_AB*.csv` | Same, without the truncation review (earlier comparison) |
| `out/gemini_retest.csv` | Test-retest data for the gemini models |
| `out/analysis_ABT/` | Main analysis, 2024–2025 (`5_analyze.R --selection=ABT`) |
| `out/analysis_ABT_v115/` | 2026 validation (`5_analyze.R --selection=ABT_v115 --stop_after=5`, `5b_validate_115.R`, `14_item_reuse.py`) |
| `out/analysis_AB/` | Analysis without the truncation review |
| `out/review/adjudication/*/` | Manual adjudication: `review_sheet.csv` (cases) and `verdicts/rater.csv` (verdicts) |
| `out/review/truncation/` | Review of responses cut off by the output limit |
| `out/review/audit/*/` | Blinded audit of automatic extraction: sampling spec, cases, rater verdicts, hidden extractor output |

Each verdict carries `text_sha8`, the first 8 hex digits of the SHA-256 of the response text it applies to.

## Pipeline

```
0_extract.py / 0_extract_pdf.py   items from the examination files     (needs the items)
1_corpus.py                       inclusion/exclusion, item bank       (needs the items and keys)
2_prompt.py                       prompts and hashes
3_run.py / 3_batch.py             API calls  -> out/responses*.jsonl   (needs API keys, see .env.example)
4_extract.py                      rule-based answer extraction -> out/extracted*.jsonl
6_review_html.py, 7_audit_sample.py, 8_truncated_queue.py
                                  manual adjudication, audit and truncation review queues
4_score.py                        scoring -> out/scored_*.csv          (needs the answer keys)
5_analyze.R, 5b_validate_115.R    statistical analysis -> out/analysis_*/
14_item_reuse.py                  2026 items reusing earlier text -> out/analysis_ABT_v115/V0_item_reuse.csv
10_figures.py, 11_appendices.py   figures and appendix tables from the analysis outputs
```

Steps that need the items or keys can be rerun after downloading them from the Taiwan Society of
Anesthesiologists. The statistical analysis (`5_analyze.R`, `5b_validate_115.R`) runs from the scored files
in `out/` alone. `test_extract.py` contains the regression tests for the parser.

Examples:

```
python src/4_score.py                                   # main analysis -> out/scored_ABT.csv
Rscript src/5_analyze.R --selection=ABT
Rscript src/5_analyze.R --selection=ABT_v115 --stop_after=5
Rscript src/5b_validate_115.R
python src/14_item_reuse.py --check                     # byte-for-byte check against V0_item_reuse.csv
```

Code comments and some file contents are in Traditional Chinese.
