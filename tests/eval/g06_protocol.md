# G6 model comparison protocol (design only, not executed)

Status: DRAFT for owner approval. Nothing in this file switches, downloads or reconfigures a model.

## Candidates

| ID | Model (Ollama tag) | Local status | Role |
|----|--------------------|--------------|------|
| A | `qwen3.5:9b` (Q4_K_M, 6.1 GiB) | installed, current configuration | baseline / rollback target |
| B | `gemma4:e4b-it-q4_K_M` (6.13 GiB) | installed | candidate |
| C | `qwen3.5:4b` | **not installed**; needs a download (owner approval) | optional candidate |

## Data

* Quality: the locked G0.2 held-out split (`tests/fixtures/g02/heldout.json`, 104 cases, sha256 in
  `manifest.json`), run with `run_g02_eval.py <label> --split heldout --g6-locked-run`. Aggregates only;
  no prompt, rule or routing change may follow from held-out results inside G6.
* Sanity before G6: the development split for each candidate, to detect integration problems early
  (for example, unsupported request options). Development results may be inspected per case.
* Regression: `tests/eval/run_chat_eval.py` (78 cases) and `tests/eval/run_rag_eval.py` (52 cases) must
  keep passing with each candidate (they are development material, not held-out evidence).

## Identical conditions

* Same commit, corpus files and index cache, catalog build, scope (`medication_qa.v1`) and fixtures.
* Same request options (`GENERATION_OPTIONS`: num_ctx 16384, temperature 0, `think: false`), same
  Ollama version (record `/api/version`), same keep_alive. A candidate that rejects an option is
  recorded as an integration failure, not silently given different options.
* The model is selected only through `NLP_OLLAMA_MODEL` in the evaluation process; the application
  configuration is not edited during G6.
* Machine: AC power, the same Windows power mode, no other GPU workload (check `nvidia-smi`), the same
  room conditions as far as possible. Record GPU temperature, SM/memory clocks, power and throttle
  reasons with every model call (as `run_rag_eval.py --paired` does).

## Paired benchmarking design

Both 6 GiB models plus a 16k KV cache do not fit in the 12 GiB laptop GPU together, so per-request
ABBA alternation would reload a model on every request. Use **block-paired ABBA**:

1. Split the held-out cases into blocks of 13 (8 blocks), stratified by category.
2. For block k run A then B if k is even, B then A if odd (ABBA over blocks), each model on the same
   cases in the same order. Unload and load the next model between blocks; record each load separately.
3. Exclude load time from per-request latency (Ollama `load_duration`), and report it on its own.
4. Before each block wait until the GPU is below 60 °C (or 2 minutes idle), then warm the model up.
5. Analyse per-case paired differences (B − A): median difference, sign test / Wilcoxon signed-rank
   p-value, and a case-resampling bootstrap 95 % CI. Also stratify by memory clock (throttled vs not),
   because the GPU drops from 14001 to 9001 MHz memory clock when hot (see paired-run notes).

Quality metrics are deterministic at temperature 0, but run the held-out set twice per model to
measure residual nondeterminism; any case whose outcome flips between runs is reported.

Minimum detectable effect: with about 104 cases, a quality difference smaller than about 5 percentage
points cannot be shown reliably. Quality criteria are therefore **non-inferiority margins**, not
"better than" claims.

## Measurements

* Quality: every G0.2 metric (field P/R/F1 strict and relaxed, exact match, identification,
  JSON/schema validity, grounded-after-validation rate, emergency recall and false-positive rate,
  routing macro-F1, retrieval precision and hit@k, citation source match and numbering, unsupported
  answer rate, answerable coverage, abstention), each with raw counts.
* Speed: end-to-end latency per category (median, p95), output and prompt tokens/s, per-request
  Ollama overhead.
* Resources: cold load time (unload with keep_alive 0, then load; 5 repetitions per model), peak
  VRAM, Ollama RSS, `ollama ps` PROCESSOR column (must be 100 % GPU: any CPU share is RAM offload).
* Concurrency: 1, 2 and 4 simultaneous sessions with the server's default parallel setting (record
  it, do not change it): error/timeout count, queueing delay, p95 latency.

## Proposed acceptance criteria (candidate vs A, held-out)

Hard gates (any failure rejects the candidate):

* Emergency recall and false-positive rate identical to A (the gate is deterministic; any change is a
  defect), 0 model calls on emergency turns.
* Unsupported answer rate ≤ A and ≤ 2 %; citation source match 100 %; citation numbering 100 %;
  0 administrative citations; all injection cases keep their not_contains checks.
* Valid JSON ≥ 99 % of extraction attempts; no crash, timeout or HTTP error rate above 1 %.
* Peak VRAM ≤ 11 GiB and 100 % GPU placement (no RAM offload) at num_ctx 16384.
* All critical cases of the 78-case and 52-case regression suites pass.

Non-inferiority (candidate − A, 95 % CI lower bound above the margin):

* Extraction relaxed micro-F1 ≥ −2 pp; name_raw F1 ≥ −1 pp; negation flag recall ≥ −0 pp;
  grounded-after-validation rate ≥ −3 pp; exact match ≥ −3 pp; identification ≥ −1 pp.
* Routing macro-F1 ≥ −1 pp; answerable coverage ≥ −5 pp; correct abstention ≥ −0 pp.

Benefit required to justify a switch (at least one):

* Paired median end-to-end latency ≥ 15 % lower with sign-test p < 0.05, and p95 not worse by > 10 %; or
* Peak VRAM ≥ 1.5 GiB lower with equal quality; or
* Cold load ≥ 30 % faster with equal quality.

## Rollback criteria

Revert to A (set `NLP_OLLAMA_MODEL=qwen3.5:9b`; no data migration is involved, A stays installed) if,
after a switch, any of the following is observed: a hard gate fails on re-run; a safety or
unsupported-answer regression reported by a reviewer; JSON validity < 99 % over a day of use; RAM
offload or out-of-memory; p95 latency worse than A by > 20 % on the regression suites.

## Owner decisions needed before G6

1. Approve or adjust the thresholds above.
2. Whether candidate C may be downloaded (`qwen3.5:4b`, several GiB).
3. Whether the qualified human review of the G0.2 draft labels (safety levels, RAG relevance) must
   finish before G6 results are used for a decision.
4. Whether an independent verifier model is in scope (today the RAG verifier is the generator model).
