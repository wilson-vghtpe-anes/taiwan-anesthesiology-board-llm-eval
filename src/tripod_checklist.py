"""Multimedia Appendix 6：TRIPOD-LLM 檢核表（由 src/11_appendices.py 呼叫）。

項目文字逐字取自 Gallifant J 等人, Nat Med 2025;31(1):60-69（PMC12104976 的 Table 2、Table 3）。
本研究的類別：研究設計 E（LLM evaluation），任務 C（classification；指引 Table 1 註明
選擇題問答歸入 classification）。適用規則：設計欄為 All 或含 E，且任務欄為 All 或含 C。
位置欄用英文稿的章節名稱；改稿後若章節名稱或內容變動，要同步改這裡。
"""

DESIGN, TASK = "E", "C"

# (section, item, verbatim text, design codes, task codes, location / response)
ITEMS = [
    ("Title", "1", "Identify the study as developing, fine-tuning, and/or evaluating the performance of an LLM, specifying the task, the target population, and the outcome to be predicted.", "All", "All",
     "Title (declarative: 9 LLMs evaluated on the Taiwan Anesthesiology Specialist Board written examination; accuracy against the passing mark, including after the training cutoffs)"),
    ("Abstract", "2", "See TRIPOD-LLM for Abstracts", "All", "All", "Abstract; see Table 2 of this appendix"),
    ("Background", "3a", "Explain the healthcare context / use case (e.g., administrative, diagnostic, therapeutic, clinical workflow) and rationale for developing or evaluating the LLM, including references to existing approaches and models.", "All", "All",
     "Introduction, paragraphs 1-2"),
    ("Background", "3b", "Describe the target population and the intended use of the LLM in the context of the care pathway, including its intended users in current gold standard practices (e.g., healthcare professionals, patients, public, or administrators).", "EH", "All",
     "Introduction, paragraph 1 (specialty board examination); Discussion, Principal Findings, paragraph on product tiers (departments choosing models); Discussion, Limitations (intended use)"),
    ("Objectives", "4", "Specify the study objectives, including whether the study describes the initial development, fine-tuning, or validation of an LLM (or multiple stages).", "All", "All",
     "Introduction, final paragraph (study questions); Methods, Study Design (evaluation of existing models; no development or fine-tuning)"),
    ("Data", "5a", "Describe the sources of data separately for the training, tuning, and/or evaluation datasets and the rationale for using these data (e.g., web corpora, clinical research/trial data, EHR data, or unknown).", "All", "All",
     "Methods, Examinations and Items (evaluation data: released examination items and answer keys). Training data of the commercial models are not disclosed by the vendors (unknown); training cutoffs in Table 2"),
    ("Data", "5b", "Describe the relevant data points and provide a quantitative and qualitative description of their distribution and other relevant descriptors of the dataset (e.g., source, languages, countries of origin)", "All", "All",
     "Methods, Examinations and Items; Table 1 (items, options, negatively worded stems, case scenarios, numeric content, stem length; Traditional Chinese; Taiwan)"),
    ("Data", "5c", "Specifically state the date of the oldest and newest item of text used in the development process (training, fine-tuning, reward modeling) and in the evaluation datasets.", "All", "All",
     "Methods, Examinations and Items (examinations of October 6, 2024; October 5, 2025; and October 4, 2026); Table 2 (training cutoffs as the newest training data; earliest training data not disclosed by the vendors)"),
    ("Data", "5d", "Describe any data pre-processing and quality checking, including whether this was similar across text corpora, institutions, and relevant socio-demographic groups.", "All", "All",
     "Methods, Examinations and Items (parser extraction of items; items with more than one accepted answer); Methods, Prompting Conditions (items sent verbatim, without item numbers)"),
    ("Data", "5e", "Describe how missing and imbalanced data were handled and provide reasons for omitting any data.", "All", "All",
     "Methods, Examinations and Items (image items excluded); Multimedia Appendix 1; Results, Data Completeness (all requested responses obtained; empty responses scored as noncommittal)"),
    ("Analytical methods", "6a", "Report the LLM name, version, and last date of training.", "All", "All",
     "Methods, Models; Table 2 (names, API identifiers, training cutoffs); Methods, Testing Procedure (unchanged version strings in the validation run)"),
    ("Analytical methods", "6b", "Report details of LLM development process, such as LLM architecture, training, fine-tuning procedures, and alignment strategy (e.g., reinforcement learning, direct preference optimization, etc.) and alignment goals (e.g., helpfulness, honesty, harmlessness, etc.).", "MD", "All", None),
    ("Analytical methods", "6c", "Report details of how text was generated using the LLM, including any prompt engineering (including consistency of outputs), and inference settings (e.g., seed, temperature, max token length, penalties), as relevant.", "MDE", "All",
     "Methods, Models (default temperature, top-p, and reasoning settings; no seed; output limit 8192 tokens); Methods, Prompting Conditions; Methods, Testing Procedure (5 attempts per item); Multimedia Appendix 2"),
    ("Analytical methods", "6d", "Specify the initial and post-processed output of the LLM (e.g., probabilities, classification, unstructured text).", "All", "All",
     "Methods, Answer Extraction and Manual Adjudication (free text converted to an option letter, MULTI, NONE, or UNCLEAR)"),
    ("Analytical methods", "6e", "Provide details and rationale for any classification and, if applicable, how the probabilities were determined and thresholds identified.", "All", "COF",
     "Methods, Answer Extraction and Manual Adjudication; Methods, Outcomes (noncommittal responses scored as incorrect; majority vote with ties incorrect); Multimedia Appendix 5"),
    ("LLM output", "7a", "Include metrics that capture the quality of generative outputs, such as consistency, relevance, accuracy, and , and presence/type of errors compared to gold standards.", "All", "QAIRDGSSMT", None),
    ("LLM output", "7b", "Report the outcome metrics' relevance to downstream task at deployment time and, where applicable, correlation of metric to human evaluation of the text for the intended use.", "EH", "All",
     "Methods, Examinations and Items and Results, Accuracy, Vendors, and Product Tiers (accuracy against the 60% passing standard); Methods, Outcomes (single attempt mirrors one sitting)"),
    ("LLM output", "7c", "Clearly define the outcome, how the LLM predictions were calculated (e.g., formula, code, object, API), the date of inference for closed-source LLMs, and evaluation metrics.", "EH", "All",
     "Methods, Outcomes; Methods, Testing Procedure (vendor APIs; September 1-5 and October 25, 2026); Methods, Statistical Analysis"),
    ("LLM output", "7d", "If outcome assessment requires subjective interpretation, describe the qualifications of the assessors, any instructions provided, relevant information on demographics of the assessors, and inter-assessor agreement.", "All", "All",
     "Methods, Answer Extraction and Manual Adjudication (1 adjudicator blinded to the answer key; rules for MULTI and truncated responses); Results, Option Order and Answer Extraction and Multimedia Appendix 4 (blinded audit); Discussion, Limitations (no interrater agreement)"),
    ("LLM output", "7e", "Specify how performance was compared to other LLMs, humans, and other benchmarks or standards.", "All", "All",
     "Methods, Statistical Analysis (GEE comparisons among models); Methods, Examinations and Items (guessing baseline); Results, Accuracy, Vendors, and Product Tiers (passing mark); Discussion, Principal Findings, paragraph comparing scores with prior anesthesiology studies; Discussion, Limitations (no examinee data)"),
    ("Annotation", "8a", "If annotation was done, report how text was labeled, including providing specific annotation guidelines with examples.", "All", "All",
     "Reference labels: official answer keys (Methods, Examinations and Items). Manual reading of responses: Methods, Answer Extraction and Manual Adjudication; Multimedia Appendix 5 (rule with examples)"),
    ("Annotation", "8b", "If annotation was done, report how many annotators labeled the dataset(s), including the proportion of data in each dataset that were annotated by more than 1 annotator, and the inter-annotator agreement.", "All", "All",
     "Methods, Answer Extraction and Manual Adjudication (1 adjudicator); Results, Data Completeness (proportion read manually); Discussion, Limitations"),
    ("Annotation", "8c", "If annotation was done, provide information on the background and experience of the annotators or characteristics of any models involved in labelling.", "All", "All",
     "Methods, Answer Extraction and Manual Adjudication (rule-based parser, no model used in labeling)"),
    ("Prompting", "9a", "If research involved prompting LLMs, provide details on the processes used during prompt design, curation, and selection.", "All", "All",
     "Methods, Prompting Conditions (prompt written before testing; revision during data collection); Discussion, Principal Findings, paragraph on the prompt; Multimedia Appendices 2 and 3"),
    ("Prompting", "9b", "If research involved prompting LLMs, report what data were used to develop the prompts.", "All", "All",
     "Methods, Prompting Conditions (no item data or accuracy results used); Multimedia Appendix 3 (revision checked for normal termination on 25 items)"),
    ("Summarization", "10", "Describe any preprocessing of the data before summarization.", "All", "SS", None),
    ("Instruction tuning/alignment", "11", "If instruction tuning/alignment strategies were used, what were the instructions, data, and interface used for evaluation, and what were the characteristics of the populations doing evaluation?", "MD", "All", None),
    ("Compute", "12", "Report compute, or proxies thereof (e.g., time on what and how many machines, cost on what and how many machines, inference time, floating-point operations per second (FLOPs)), required to carry out methods.", "MDE", "All",
     "Methods, Testing Procedure (number of requests, batch or synchronous endpoints, collection dates). Cost and inference time are not reported"),
    ("Ethical approval", "13", "Name the institutional research board or ethics committee that approved the study and describe the participant-informed consent or the ethics committee waiver of informed consent.", "All", "All",
     "Methods, Ethical Considerations (no human participants; not submitted for review)"),
    ("Open science", "14a", "Give the source of funding and the role of the funders for the present study.", "All", "All", "Declarations, Funding"),
    ("Open science", "14b", "Declare any conflicts of interest and financial disclosures for all authors.", "All", "All", "Declarations, Conflicts of Interest"),
    ("Open science", "14c", "Indicate where the study protocol can be accessed or state that a protocol was not prepared.", "H", "All", None),
    ("Open science", "14d", "Provide registration information for the study, including register name and registration number, or state that the study was not registered.", "H", "All", None),
    ("Open science", "14e", "Provide details of the availability of the study data.", "All", "All", "Declarations, Data Availability"),
    ("Open science", "14f", "Provide details of the availability of the code to reproduce the study results.", "All", "All", "Declarations, Data Availability"),
    ("Public involvement", "15", "Provide details of any patient and public involvement during the design, conduct, reporting, interpretation, or dissemination of the study or state no involvement.", "H", "All", None),
    ("Participants", "16a", "When using patient/EHR data, describe the flow of text/EHR/patient data through the study, including the number of documents/questions/participants with and without the outcome/label and follow-up time as applicable.", "EH", "All",
     "No patient or EHR data. Flow of items and responses: Figure 1, Table 1, Results, Data Completeness"),
    ("Participants", "16b", "When using patient/EHR data, report the characteristics overall and, for each data source or setting, and for development/evaluation splits, including the key dates, key characteristics, and sample size.", "EH", "All",
     "No patient or EHR data. Characteristics of each examination: Table 1"),
    ("Participants", "16c", "For LLM evaluation that include clinical outcomes, show a comparison of the distribution of important clinical variables that may be associated with the outcome between development and evaluation data, if available.", "EH", "All",
     "No clinical outcomes. Differences in item composition between periods: Table 1; Discussion, Principal Findings, paragraph on validation after the training cutoffs"),
    ("Participants", "16d", "When using patient/EHR data, specify the number of participants and outcome events in each analysis (e.g., for LLM development, hyperparameter tuning, LLM evaluation).", "EH", "All",
     "No patient or EHR data. Numbers of items and responses in each analysis: Methods, Testing Procedure; Table 3; Multimedia Appendix 7"),
    ("Performance", "17", "Report LLM performance according to pre-specified metrics (see item 7a) and/or human evaluation (see item 7d).", "All", "All",
     "Results; Table 3; Figures 2-4; Table 4 (replication); Multimedia Appendices 4, 7, and 8. Which analyses were specified after data collection: Methods, Study Design"),
    ("LLM updating", "18", "If applicable, report the results from any LLM updating, including the updated LLM and subsequent performance.", "All", "All",
     "Methods, Testing Procedure (gemini-3.7-flash redirected to gemini-3.8-flash); Results, Table 3 (same-day comparison)"),
    ("Interpretation", "19a", "Give an overall interpretation of the main results, including issues of fairness in the context of the objectives and previous studies.", "All", "All",
     "Discussion, Principal Findings (first paragraph and Table 4); Discussion, Principal Findings, paragraph comparing scores with prior anesthesiology studies (including the non-English examination setting)"),
    ("Limitations", "19b", "Discuss any limitations of the study and their effects on any biases, statistical uncertainty, and generalizability.", "All", "All", "Discussion, Limitations"),
    ("Usability of the LLM in context", "19c", "Describe any known challenges in using data for the specified task and domain context with reference to representation, missingness, harmonization, and bias.", "EH", "All",
     "Discussion, Principal Findings, paragraph on validation after the training cutoffs (item reuse, item composition); Discussion, Limitations (image items excluded; validation examination)"),
    ("Usability of the LLM in context", "19d", "Define the intended use for the implementation under evaluation, including the intended input, end-user, level of autonomy/human oversight.", "EH", "All",
     "Discussion, Limitations (written examination items only; not evaluated for clinical decision support)"),
    ("Usability of the LLM in context", "19e", "If applicable, describe how poor quality or unavailable input data should be assessed and handled when implementing the LLM, i.e., what is the usability of the LLM in the context of current clinical care.", "EH", "All",
     "Discussion, Limitations (not evaluated for clinical care; image items excluded)"),
    ("Usability of the LLM in context", "19f", "If applicable, specify whether users will be required to interact in the handling of the input data or use of the LLM, and what level of expertise is required of users.", "EH", "All",
     "Discussion, Limitations (clinician oversight)"),
    ("Usability of the LLM in context", "19g", "Discuss any next steps for future research, with a specific view to applicability and generalizability of the LLM.", "All", "All",
     "Discussion, Principal Findings (Table 5, proposed minimum methodology); Discussion, Conclusions (future directions)"),
]

ABSTRACT = [
    ("Title", "2a", "Identify the study as developing, fine-tuning, and/or evaluating the performance of an LLM, specifying the task, the target population, and the outcome to be predicted.", "All", "All", "Title"),
    ("Background", "2b", "Provide a brief explanation of the healthcare context, use case and rationale for developing or evaluating the performance of an LLM.", "EH", "All", "Abstract, Background"),
    ("Objectives", "2c", "Specify the study objectives, including whether the study describes LLMs development, tuning, and/or evaluation", "All", "All", "Abstract, Objective"),
    ("Methods", "2d", "Describe the key elements of the study setting.", "All", "All", "Abstract, Methods"),
    ("Methods", "2e", "Detail all data used in the study, specify data splits and any selective use of data.", "MDE", "All", "Abstract, Methods (192 items from 2024-2025; 99 items from 2026, analyzed separately; text-based items only)"),
    ("Methods", "2f", "Specify the name and version of LLM(s) used.", "All", "All", "Abstract, Methods (3 tiers from each of 3 vendors; gemini-3.8-flash and gemini-3.7-flash named); full names in Table 2 because of the abstract word limit"),
    ("Methods", "2g", "Briefly summarize the LLM-building steps, including any fine-tuning, reward modeling, reinforcement learning with human feedback (RLHF), etc.", "MD", "All", None),
    ("Methods", "2h", "Describe the specific tasks performed by the LLMs (e.g., medical QA, summarization, extraction), highlighting key inputs and outputs used in the final LLM.", "All", "All", "Abstract, Methods (board examination items answered through the API; single-attempt accuracy)"),
    ("Methods", "2i", "Specify the evaluation datasets/populations used, including the endpoint evaluated, and detail whether this information was held out during training/tuning where relevant, and what measure(s) were used to evaluate LLM performance.", "All", "All", "Abstract, Methods (2026 examination held after every model's training cutoff; primary outcome and analysis)"),
    ("Results", "2j", "Give an overall report and interpretation of the main results.", "All", "All", "Abstract, Results"),
    ("Discussion", "2k", "Explicitly state any broader implications or concerns that have arisen in light of these results.", "All", "All", "Abstract, Conclusions"),
    ("Other", "2l", "Give the registration number and name of the registry or repository (if relevant).", "H", "All", None),
]


def applies(design, task):
    ok_d = design == "All" or DESIGN in design
    # 任務代碼可能是 QA、IR、DG、SS、MT、OF 的組合，C 只在單獨出現或 COF 時成立
    codes = [] if task == "All" else [task[i:i + 2] if task[i:i + 2] in
                                      ("QA", "IR", "DG", "SS", "MT", "OF") else task[i]
                                      for i in _split(task)]
    ok_t = task == "All" or TASK in codes
    return ok_d and ok_t


def _split(task):
    i, out = 0, []
    while i < len(task):
        out.append(i)
        i += 2 if task[i:i + 2] in ("QA", "IR", "DG", "SS", "MT", "OF") else 1
    return out


def rows_of(items):
    rows = []
    for sec, no, text, d, t, loc in items:
        if applies(d, t):
            rows.append([sec, no, text, "Yes", loc])
        else:
            why = []
            if not (d == "All" or DESIGN in d):
                why.append(f"design {d}")
            if not (t == "All" or applies("All", t)):
                why.append(f"task {t}")
            rows.append([sec, no, text, "No", "Not applicable (" + "; ".join(why) + ")"])
    return rows


def build(g):
    doc = g["new_doc"]("Multimedia Appendix 6. TRIPOD-LLM checklist", landscape=True)
    g["para"](doc, "Checklist items are reproduced verbatim from the TRIPOD-LLM reporting "
                   "guideline (Gallifant et al, Nat Med 2025;31(1):60-69). This study is an "
                   "LLM evaluation (E: assessing or testing existing LLMs) with a "
                   "classification task (C); the guideline states that multiple-choice "
                   "question answering is subsumed under classification. An item applies when "
                   "its research design column is All or includes E and its task column is "
                   "All or includes C. Locations refer to section headings of the manuscript "
                   "and, within the Principal Findings, to paragraph topics.")
    hdr = ["Section", "Item", "Checklist item", "Applies", "Where reported"]
    g["table"](doc, hdr, rows_of(ITEMS), caption="Table 1. TRIPOD-LLM checklist.",
               note="Design codes: M, LLM methods; D, de novo LLM development; E, LLM "
                    "evaluation; H, LLM evaluation in healthcare settings. Task codes: C, "
                    "classification; OF, outcome forecasting; QA, long-form question "
                    "answering; IR, information retrieval; DG, documentation generation; "
                    "SS, summarization and simplification; MT, machine translation. "
                    "EHR: electronic health record.", size=7.5)
    g["table"](doc, hdr, rows_of(ABSTRACT),
               caption="Table 2. TRIPOD-LLM for Abstracts.", size=7.5)
    g["save"](doc, 6)
