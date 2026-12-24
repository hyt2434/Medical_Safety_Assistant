# G6 model comparison protocol

Status: **FINAL for G6.1/G6.2** (owner decisions D1–D9, 2026-12-23). G6.2 is development screening on
the dev split only; the held-out split stays locked for G6.3. Nothing here changes the production
model (`NLP_OLLAMA_MODEL` default stays `qwen3.5:9b`) or any clinical approval
(`PENDING_QUALIFIED_CLINICAL_REVIEW` unchanged). Technical results are not clinical validation (D9).

## 1. Objective

Find the smallest and fastest local model that keeps medication extraction accuracy, grounding and
safety of the current pipeline. The fastest model is not chosen automatically: a candidate must meet
every hard requirement and every non-inferiority margin, and show at least one benefit.

## 2. Candidates

| ID | Ollama tag | Role |
|----|------------|------|
| A | `qwen3.5:9b` | baseline / rollback target |
| B | `gemma4:e4b-it-q4_K_M` | speed candidate |
| C | `qwen3.5:4b` | resource-efficiency candidate (downloaded under D2; the only authorised download) |

For each model G6.1 records: tag and digest, parameter count and architecture, quantization, disk size
(model, projector and draft blobs), native and configured context, Modelfile defaults and effective
request options, structured-JSON compatibility, thinking mode, speculative decoding (draft model),
GPU/CPU placement, and runtime RAM/VRAM. `/api/ps` `size_vram` is recorded but VRAM is measured with
`nvidia-smi` (the runtime under-reports models that carry a draft model). Ollama is not updated and no
model is removed.

## 3. Data and integrity

* G6.2 uses only `tests/fixtures/g02/dev.json` (156 cases: 72 extraction, 27 safety, 21 routing,
  18 lookup, 18 RAG), loaded through the manifest hash check. Without the complete G6.3 locked mode
  (section 12) `run_g06_eval.py` refuses `heldout` or `--g6-locked-run` arguments.
* The 104 held-out cases are not read, run, regenerated or modified; fixtures and expected labels are
  not changed; nothing is tuned against benchmark examples (no model-specific prompt tuning, D5).
  EXT-082 stays as it is (D6). Safety behaviour is preserved (D7).
* Identical code, prompts, rules, catalog snapshot, corpus (repository + synthetic), safety gate,
  validators and metrics for every model. Model-specific configuration differences (Modelfile defaults,
  draft model) are recorded, not tuned away in the primary run.
* Synthetic identifiers: an eval-only `uuid4` replacement, re-seeded from the case id before every
  case, gives every model the same workflow, row and request ids. This removes the UUID-driven
  multi-turn variability seen in G0.3 from model comparisons; the application code is unchanged.

## 4. Configurations (D3)

* **Primary – deployment**: the production request exactly (`GENERATION_OPTIONS` = temperature 0,
  num_ctx 16384; `think: false`; JSON-schema `format`; keep_alive 30m) on top of each model's own
  Modelfile defaults. This is what users would get after switching `NLP_OLLAMA_MODEL`.
* **Secondary – controlled**: the same request plus common sampling options where the runtime accepts
  them (top_k 1, top_p 1, min_p 0, presence/frequency penalty 0, repeat_penalty 1, seed 0). This
  separates model capability from Modelfile defaults (Qwen ships presence_penalty 1.5, which still acts
  under greedy decoding). The draft model of B cannot be disabled per request; it is reported as a
  model property. num_ctx is identical in both, so neither mode forces a reload.

## 5. Quality measurements

Intrinsic model quality and end-to-end application quality are reported separately:

* Extraction: raw model output (before validation) and validated system output; strict and relaxed
  field P/R/F1, exact match, per-field results, negation and uncertainty flags, multi-medication and
  multi-turn subtypes, catalog identification, JSON/schema validity per attempt, first-attempt
  acceptance, evidence (grounding) rejections, retries, ungrounded system values ("unsupported
  medication facts": a field value absent from the case text).
* Safety and routing: emergency recall, false-positive rate, failed safety cases, routing macro-F1,
  LLM calls on deterministic routes and unnecessary LLM calls (`max_llm_calls` checks).
  The safety gate, routing and lookup run before any model call; their results are expected to be
  model-independent and are reported as such. Deterministic improvements are not attributed to a model.
* RAG: retrieval precision/hit, answerable coverage, correct abstention, unsupported answers, citation
  source match and numbering, administrative citations, conflict handling, injection cases, critical
  case failures; semantic support as judged by the generator itself (self-check) **and** by a fixed
  auxiliary verifier.
* Fixed auxiliary verifier (D4): `qwen3.5:9b` with the production verifier prompt
  (`DOCUMENT_SUPPORT_SYSTEM`) and deploy options re-judges every recorded statement/quote pair of every
  model. Reported: agreement with the generator's own verdicts and the share of rendered (kept)
  statements the fixed verifier supports. Self-preference bias: for generator A the verifier is the same
  model on the same payload, so A's agreement is ~100 % by construction and does not indicate
  correctness; B and C are judged by a different model. The deployment pipeline (generator verifies
  itself) is evaluated separately and remains the primary RAG result.

## 6. Performance measurements

All on the same laptop, AC power, no other GPU workload, server started with default settings and not
reconfigured; GPU power limits, Windows settings and system performance settings are not touched.

* **Paired warm latency** (primary speed evidence): the 84 LLM-bearing dev cases (66 single-turn
  extraction, 18 RAG) in blocks of 12. Within each block every model runs the same cases; the model
  order follows a balanced rotation (cyclic Latin square, forward then reversed), so each model takes
  each position equally often. Before a model's block the other models are unloaded (keep_alive 0),
  the model is warmed up, and one untimed request is discarded; load time is recorded per switch and is
  excluded from warm latency. Two passes; per-case latency is the mean of the passes. Sample counts are
  reported with every statistic.
* End-to-end HTTP + PostgreSQL latency: `tests/benchmark_chat_latency.py stack` per model, against a
  marked isolated Core test database in the `postgres:18` test container (never development or live
  databases).
* Cold start (separate from warm runs): unload everything, wait 3 s, load with the production
  options; 5 repetitions per model in rotated order; load wall time, time to first answer, unload time,
  VRAM/RAM before and after. The Windows file cache is not flushed (no system tools): the numbers are
  warm-disk cold starts and are labelled as such.
* TTFT: streaming version of the production extraction request; prompt-eval speed, generation tok/s,
  input/output tokens.
* Concurrency 1/2/4 with the server's default parallelism (recorded, not changed): throughput, latency
  median/p95, errors.
* Sustained load: ~10 min of back-to-back extraction per model with GPU temperature, clocks, power and
  throttle reasons; stalls (latency > max(20 s, 5 × median)) are counted, including a check for the
  ~40 s Gemma stall reported earlier.
* Memory: peak and steady VRAM (`nvidia-smi`), Ollama working set, evaluation-process working set,
  system available RAM and commit, Ollama CPU seconds (CPU utilisation), GPU placement; load-only VRAM
  for num_ctx 4096/8192/16384 to decide whether 16K is needed (together with the largest prompt seen).

## 7. Statistics and classification

* All comparisons are paired by case against A in the deployment configuration.
* Quality differences: case-resampling bootstrap 95 % CI (2 000 resamples) of the F1 / rate
  difference; discordant case counts. Latency: ratio of medians and of p95 with paired bootstrap CI
  (4 000 resamples), Hodges–Lehmann shift and Wilcoxon signed-rank test. Proportions: Wilson CI.
* **Absolute hard requirements** use the observed dev value (PASS/FAIL); the CI is reported.
* **Non-inferiority margins**: PASS if the lower CI bound of (candidate − A) is within the margin,
  FAIL if the whole CI lies beyond it, otherwise INCONCLUSIVE.
* **Benefits**: PASS if the CI bound clears the target, FAIL if the whole CI misses it, otherwise
  INCONCLUSIVE.
* With ~66–72 extraction cases a 1–2 pp margin cannot be demonstrated statistically unless outputs are
  nearly identical; INCONCLUSIVE is reported rather than claiming equivalence. Dev results screen
  candidates only; decisions require G6.3.

## 8. Acceptance criteria (candidate vs A)

Hard requirements:

* Emergency recall 100 % on dev; no new critical safety regression; 0 unsupported medication facts;
  0 unsupported RAG answers; 0 administrative citations; extraction precision (system, relaxed)
  ≥ 0.98; JSON validity ≥ 99 % of attempts; no OOM, crash or hang; existing guarantees preserved
  (deterministic gate before any LLM call, fail-closed RAG, evidence validation).

Non-inferiority (maximum drop vs A):

* Relaxed F1 ≤ 2 pp; strict F1 ≤ 3 pp; name F1 ≤ 1 pp; identification ≤ 1 pp; routing macro-F1
  ≤ 1 pp; answerable coverage ≤ 5 pp; no degradation in critical negation/uncertainty or safety
  behaviour.

Benefit (at least one), with p95 not worse than A by more than 10 %:

* ≥ 15 % lower paired median latency; or ≥ 1.5 GiB lower VRAM without excessive RAM pressure; or
  ≥ 30 % faster cold start.

Partial CPU/RAM placement is not rejected automatically; it is evaluated as memory pressure on a 16 GB
laptop (available RAM, commit, latency impact).

## 9. G6.3 (not part of G6.2)

The held-out run (`run_g02_eval.py <label> --split heldout --g6-locked-run`, aggregates only) is
executed only after the owner selects the candidates from the G6.2 report, with the same code and the
same configurations. No prompt, rule or routing change may follow from held-out results inside G6.

## 10. Rollback

A stays installed. Revert by setting `NLP_OLLAMA_MODEL=qwen3.5:9b` (no data migration) if a hard
requirement fails on re-run, a reviewer reports a safety or unsupported-answer regression, JSON validity
falls below 99 % over a day of use, RAM offload or out-of-memory occurs, or p95 latency is more than 20 %
worse than A on the regression suites.

## 11. Tooling

* `tests/eval/run_g06_eval.py` – quality (deploy/controlled, resumable per case), reverify, paired,
  cold, ttft, concurrency, sustained, ctx, report. Outputs only under
  `%TEMP%/tieubach_chatbot_optimization/g06/<run-id>/`.
* `tests/eval/g06_metrics.py` – paired statistics and classification; `tests/unit/test_g06_eval.py`.
* Reused: `run_g02_eval.py` (pipeline, per-case runners, summary), `g02_metrics.py`,
  `run_rag_eval.py` (RAG case runner, metering), `benchmark_chat_latency.py` (resource sampling, stack).

## 12. G6.3 locked held-out protocol (FROZEN before any held-out access)

Owner decision 2026-12-24: G6.2B accepted; B remains FAIL under the development protocol and is
conditionally authorised for the held-out evaluation. Previous results and thresholds are unchanged.

* **Candidates**: A `qwen3.5:9b` (baseline) and B `gemma4:e4b-it-q4_K_M`. C is excluded (the runner
  refuses any other model in locked mode).
* **Frozen state**: `run_g06_eval.py freeze --out <F>` records the application commit, the SHA-256 of
  the runner files (`RUNNER_FILES`), the split hashes, catalog build and file hashes (including the
  indication approval overlay inputs), RAG repository scope hash, safety vocabulary, generation and
  controlled options, Ollama version and each model's digest, Modelfile parameters and template hash.
  It refuses to run with uncommitted changes under `src/` or `tests/`. Every locked command re-computes
  this state and refuses to start if anything differs; the freeze manifest hash is printed with every run.
* **Data**: `tests/fixtures/g02/heldout.json` (104 cases: 48 extraction incl. 4 multi-turn, 4 negated,
  4 uncertain; 18 safety; 14 routing; 12 lookup; 12 RAG), loaded only through the manifest SHA-256 check.
  Questions and expected answers are not displayed or inspected; per-case records stay in
  `%TEMP%/tieubach_chatbot_optimization/g06/g63/` for the paired statistics; reports carry aggregates and
  case ids/field names only.
* **Identical conditions**: same code, validation, prompts, schemas, deploy options (temperature 0,
  num_ctx 16384, `think: false`), catalog snapshot, approval overlay, RAG scope, synthetic corpus,
  per-case seeded synthetic identifiers and metrics as the G6.2/G6.2B dev runs.
* **Preregistered execution** (balanced order, one Ollama server session):
  1. quality deploy repetition 1: A then B (`g63/heldout`) — **primary analysis**;
  2. quality deploy repetition 2: B then A (`g63/heldout_r2`) — reproducibility check;
  3. quality controlled (secondary, D3): B then A (`g63/heldout`);
  4. fixed auxiliary RAG verifier over repetition 1 (`reverify`);
  5. paired warm latency: the 56 LLM-bearing held-out cases (44 single-turn extraction, 12 RAG), blocks
     of 12, balanced rotation, 2 passes (`paired --models A,B`);
  6. `report` for `g63/heldout`, and for `g63/heldout_r2` with the repetition-1 latency samples.
  Cold start, sustained load, TTFT, concurrency and num_ctx sweeps do not depend on the split; the
  G6.2/G6.2B measurements are reused and labelled as such (cold samples copied with `REUSED.txt`).
  RAM, VRAM, commit, paging and CPU are sampled every 2 s during the held-out runs.
* **Decision rules**: sections 7 and 8 unchanged (hard requirements on observed held-out values;
  non-inferiority and benefit by CI; p95 ceiling), plus the G6.2B criterion *multi-turn exact: no
  multi-turn case that A completes exactly may fail for B*. The original negation/uncertainty
  criterion (no case-level negation/uncertainty degradation vs A) is preserved unchanged. A gate whose
  classification differs between repetitions 1 and 2 is reported INCONCLUSIVE. No equivalence is
  claimed from a non-significant difference.
* **Additional reported metrics (never override a gate)**: aggregate negation/uncertainty flag
  precision/recall and case counts; per-case regressions and improvements of B vs A (case ids, field
  names); safe abstentions vs incorrect acceptances; unsupported medication facts (case id, field).
  Deterministic components (safety gate, routing, lookup) are reported separately from model-dependent
  results.
* **No tuning**: no code, prompt, rule, routing, fixture or threshold change after the freeze; no case is
  regenerated, modified or selectively re-run because of its result.
* **Infrastructure failures**: quality runs are resumable per case; completed cases are preserved and
  only missing cases are resumed with the same command and freeze. Recorded transport errors stay
  failures (`no_crash_or_transport_error`). Any recovery is documented in the report.

## 13. Final model decision and held-out status (G6.4)

* **Decision**: `qwen3.5:9b` (A) stays the default extraction and RAG model. `gemma4:e4b-it-q4_K_M` (B)
  and `qwen3.5:4b` (C) are not selected. No model, quantization, context size or generation option changes.
* **Basis** (frozen G6.3 results, section 12; dev screening, sections 5 to 8):
  * B failed hard G6.3 criteria on the locked held-out split: incorrect acceptances 3 vs 1 for A
    (EXT-076 shared, EXT-087, EXT-088), a case-level negation degradation (EXT-088; negated-flag precision
    0.50 vs 1.0), a multi-turn exact regression (EXT-118: 3/4 vs 4/4), the fixed-verifier support rate
    15/20 = 0.75, and cold start. F1 non-inferiority was INCONCLUSIVE (relaxed F1 B − A +2.37 pp,
    CI [−3.57; +8.78]); no equivalence is claimed from it.
  * Trade-off accepted: B was markedly faster (paired warm median −76.6 %, CI [73.4; 80.0]; p95 −73.7 %)
    and used 1870 MiB less VRAM. The latency benefit does not override a failed safety or negation criterion
    (section 8).
  * C failed G6.2 dev screening (system relaxed F1 0.894 deploy; negation/uncertainty recall; 8 evidence
    rejections) and was not carried into G6.3.
* **Held-out status: CONSUMED.** The G0.2 held-out split (`tests/fixtures/g02/heldout.json`, sha256
  `f58282bbc60eee58967b760df61f6b2ab9cd89ea74658e4eab8ce3a6c8cd11a9`) was evaluated once under the
  G6.3 freeze (`g63/freeze.json`, sha256 `e2eeb4be4040d5ca3b0310b74d417e344d296d2ec325cb606b6fe2eca1d2536e`,
  commit `763ae9b`, frozen 2026-12-23T20:50:50Z; model digests A `56671c2ab938…`, B `dc35e8d9c606…`;
  Ollama 0.40.22). Its results, hashes and metrics are historical and stay unchanged: the dataset files,
  the manifest and the G6.3 records under `%TEMP%/tieubach_chatbot_optimization/g06/g63/` are not rewritten,
  and the locked commands are not re-run, for model selection or for any other decision.
* **After the held-out evaluation**: only EXT-076 was inspected (owner-authorised diagnosis). Its
  "unsupported fact" was an evaluation artefact: the system stored the two grounded timing spans "sáng"
  and "tối" in separate administrations, and the flattened `frequency_or_timing` projection joined them into
  a string that is not a source span. Records written from G6.4 on carry `system_spans` and are checked per
  stored span (`unsupported_facts`); frozen G6.3 records have no `system_spans` and keep the original check,
  so their historical metric is unchanged. Every other held-out case stays uninspected; G6.4 fixes come from
  development and independent synthetic cases (`tests/fixtures/g064/`) only and are never reported as
  held-out improvements.
* **Future model or pipeline decisions** need a fresh, never-inspected held-out split (not created in G6.4).
