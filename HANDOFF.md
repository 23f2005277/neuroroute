# NeuroRoute — handoff (2 Dec 2026, evening)

Hackathon: SNH'26 AI track, problem NeuroRoute (SNH-AI-02). Build window 1–6 Dec; submit early on 6 Dec.
Stack: FastAPI + Vue 3/Vite. Groq free tier only (gpt-oss-20b small, gpt-oss-120b large, qwen3.8-27b second opinion — Qwen never tested with real calls).

## What exists
- Backend: strict-JSON solver client with SQLite cache, router (small → large → second), verifiers (format, dimensions via pint, recompute via safe AST evaluator, bounds), calculator repair (off at reliability target >= 0.9), quota tracking.
- Frontend: answer, status badges, route graph, token / latency / estimated cost.
- Scripts (run from `backend`): `smoke`, `verify`, `evaluate`, `check_data`, `routing_study` (all accept `--split dev|test|calibration|all`).
- Tests: 78 pass (`python -m pytest -q`).

## Data (data/questions.jsonl + answers.jsonl, 185 questions)
- dev Q01–Q20, test Q21–Q45, calibration Q46–Q195 minus 10 removed repeats (140).
- Q21–Q45 were used for tuning after being seen, so they are development data, not a clean test.
- Calibration is 10 templated problem types x ~15 variations. It is NOT 140 independent questions.
- The "final test" file (Q196–Q245) is NOT unseen: 30 of 50 repeat calibration questions with identical numbers; the rest reuse the same templates. Do not use it as the final result. Not added to the repo data.
- A real unseen set must use new problem types (about 30 are enough). Never tune on it.

## Results so far (honest)
Calibration, from replayed logs (small 126/140, large 138/140 correct):
| policy | correct | cost vs always-large |
|---|---|---|
| always small | 126/140 | 28% |
| always large | 138/140 | 100% |
| adaptive (start small, verify) | 140/140* | 67% |
| perfect pre-router (upper bound) | 140/140 | 58% |
| perfect verifier (escalate only if small wrong) | 140/140 | 39% |
*adaptive scores 140/140 partly because when the large model returns nothing usable (Q92 rejected, Q98 truncated) the study falls back to the small answer.

Findings:
- A learned "skip small" pre-router saves almost nothing (kNN pre-router 68%, generic-feature pre-router 74% vs adaptive 67%). Starting with small pays whenever P(small passes) > ~0.28. Not worth building as the headline.
- The waste is verifier coverage: 37 of 51 escalations were questions the small model already got right.
- Calibrated "reliability dial" (accept the small answer when a lower confidence bound on its verdict class meets the target; tested leaving each problem type out): targets 0.80–0.85 -> 50% cost, 0.90–0.95 -> 67%, 0.99 -> 128% (worse than always-large, so the router should go straight to large). Evidence for the not_applicable class is only 24/24 correct, so the low-target rows are not trustworthy yet.
- Calculator repair was net harmful on calibration (126 -> 122 correct) — report as a negative finding, keep it off at >= 0.9.
- Verifier blind spot: a wrong input value with consistent arithmetic passes (Q66). Only a second model catches this.

## Just fixed (verifier, in the repo)
1. "magnitude of the average braking force" now detected as a magnitude.
2. Model-side unit conversion inside the formula (x0.2778, 1e-3, /1000, "per" units) was converted twice by pint -> false fails. Now checked as plain numbers, dimension check reported not_applicable, never repaired.
Large model after the fix: pass 111, fail 3 (Q92 and Q98 have no usable answer, Q160 genuine inconsistency), not_applicable 26; right answers flagged 1.

## Known open items / next steps
1. REGENERATE BOTH logs with the fixed verifier, then rerun the study (the last study output was identical to the previous one, i.e. it used stale logs):
   `(python -m scripts.smoke --model small --split calibration; python -m scripts.verify --model small --split calibration) | tee results/calib-small.txt`
   same for `--model large` -> `results/calib-large.txt`, then
   `python -m scripts.routing_study --small results/calib-small.txt --large results/calib-large.txt`
   Expect small Q66 to now pass verification while wrong (wrong-answers-passed becomes 1).
2. The fix turns many "fail" into "not_applicable", which still escalates at target 0.9. The gain only appears once the evidence-based accept rule exists (planned, not built): per-model evidence classes (verified / numeric-only / unchecked / fail), Wilson lower bound vs the reliability target, calibration table from labelled runs, go straight to large when no small answer can reach the target.
3. 10 small-model outputs were rejected by Groq as invalid JSON (7 circuits, 3 acceleration), likely because the model uses numbers as variable names ("2", "6"). Not yet diagnosed — inspect the raw rejected text in the SQLite cache (`result` containing `invalid_output_rejected`) then consider prompt v3. A prompt change re-keys the cache (~100k small-model tokens to re-run).
5. Large-model output cap (max_completion_tokens 2048) truncated Q98. Raising it changes the cache key. Better: retry only truncated results with a bigger cap and store under the original key.
6. Test Qwen with real calls; simulate outages for failure-recovery metrics; add evaluation view to the UI; write fresh unseen test set; deploy; demo video; update DISCLOSURES.md (FastAPI, Uvicorn, Vue, Vite, AI-assisted question writing and code); submit by 6 Dec.

## Quotas (Groq free tier, per model per day)
200,000 tokens, 1,000 requests, 8,000 tokens/min. The large model was at ~190k tokens used on 2 Dec afternoon; do not call it live until the rolling 24h window clears. Replays from cache cost nothing.

## Standing rules
- Unseen-test discipline: do not change prompts or rules after seeing results on a set and still call it unseen.
- Report limitations honestly; disclose AI tools in DISCLOSURES.md.
