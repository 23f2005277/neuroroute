# NeuroRoute — handoff (2 Dec 2026, evening)

Hackathon: SNH'26 AI track, problem NeuroRoute (SNH-AI-02). Build window 1–6 Dec; submit early on 6 Dec.
Stack: FastAPI + Vue 3/Vite. Groq free tier only (gpt-oss-20b small, gpt-oss-120b large, qwen3.8-27b second opinion — Qwen never tested with real calls).

## What exists
- Backend: strict-JSON solver client with SQLite cache, router (small → large → second), verifiers (format, dimensions via pint, recompute via safe AST evaluator, bounds), calculator repair (off at every target), quota tracking.
- Frontend: answer, status badges, route graph, token / latency / estimated cost.
- Scripts (run from `backend`): `smoke`, `verify`, `evaluate`, `check_data`, `routing_study` (all accept `--split dev|test|calibration|all`).
- Tests: 78 pass (`python -m pytest -q`).

## Data (data/questions.jsonl + answers.jsonl, 185 questions)
- dev Q01–Q20, test Q21–Q45, calibration Q46–Q195 minus 10 removed repeats (140).
- Q21–Q45 were used for tuning after being seen, so they are development data, not a clean test.
- Calibration is 10 templated problem types x ~15 variations. It is NOT 140 independent questions.
- The "final test" file (Q196–Q245) is NOT unseen: 30 of 50 repeat calibration questions with identical numbers; the rest reuse the same templates. Do not use it as the final result. Not added to the repo data.
- A real unseen set must use new problem types (about 30 are enough). Never tune on it.

## Results (FROZEN 3 Dec 13:22 IST, tag rules-frozen-v1; `python -m scripts.freeze` must say OK)
Calibration set: 140 questions, 10 templated problem types. This is DEVELOPMENT data (rules were tuned on it), not a test.
Table: backend/results/gate-study-calibration.txt (`python -m scripts.gate_study`, cache only).
| policy | correct | cost vs always-large |
|---|---|---|
| always small | 135/140 | 28% |
| always large | 139/140 | 100% |
| evidence gate, target 0.90 (default) | 139/140 | 64% (93 small accepted, 47 escalations) |
| evidence gate, 0.85 / 0.88 | 139/140 | 56% |
| evidence gate, 0.80 | 139/140 | 45% |
| evidence gate, 0.95 | 139/140 | 92% (small skipped on 87 questions) |
| evidence gate, 0.99 | 140/140* | 100% (small never trusted) |
| old fixed thresholds, 0.85 / 0.90 | 139/140 | 39% / 65% |
*Q92 has no usable large answer, so the study falls back to the right small answer. Not evidence that the router beats the large model.
Leave-one-problem-type-out calibration: each type is judged by a table built from the other nine.
Calibration table (data/calibration.json): small verified 90/91, numeric_only 28/28, unchecked 7/7; large verified 112/112, numeric_only 26/26.

What changed the small model's raw score from 126 to 135: 9 replies Groq rejected for a duplicated "value" key were recovered (app/llm/salvage.py). They were harness errors, not model errors.

Findings to state in the write-up:
- Same accuracy as always-large at about 64% of the cost on this set. Cost rises smoothly with the target and never exceeds always-large.
- The evidence gate does NOT beat the old fixed thresholds on cost (old is cheaper at 0.85, same at 0.90). Its value is a stated bound per answer class and a cost cap.
- Reliability above about 0.95 cannot be certified from this sample (best bound 0.952 small, 0.976 large). A 0.99 target is not certifiable.
- Main limit is verifier coverage: 47 escalations at 0.90, small wrong on about 5. Right answers where the model converted units itself can only be checked as plain numbers.
- Verifier blind spot: Q66 (wrong input, self-consistent arithmetic) passes. A second model is the only fallback that catches it.
- Some right answers are flagged fail because the model's written working is inconsistent with its answer (Q48, Q49, Q57, Q96, Q153, Q160, Q162, Q164). The flag is correct; repair would have made them wrong.
- Calculator repair: net harmful (126 -> 122 correct). Off at every target.
- Not modelled in the study: large falling through to the second model; large's own evidence not gated. Token counts for rejected replies were never recorded, so small-model cost is slightly understated.
- Calibration is 10 templated types, not 140 independent questions.
- A learned "skip small" pre-router is not worth building (best 65% vs adaptive 66%; a perfect one 57%).

## Open items / next steps
DONE: logs regenerated; evidence gate; repair off; salvage of duplicate-"value" replies (+ scripts.salvage_cache); truncation retry (+ scripts.retry_truncated, Q98 done); duplicate-variable false alarm fixed; gate_study; freeze check; .gitignore repaired.
1. Write the unseen test set: about 30 questions, NEW problem types, own numbers, worked answer key. Write it all first, commit it, never edit after running. Run `python -m scripts.freeze` (must say OK) before running and before submitting. Run once.
2. Test Qwen with real calls; simulate outages for failure-recovery metrics.
3. Evaluation view in the UI; deploy; demo video.
4. DISCLOSURES.md: FastAPI, Uvicorn, Vue, Vite, AI-assisted question writing and code.
5. Submit early on 6 Dec.

## Quotas (Groq free tier, per model per day)
200,000 tokens, 1,000 requests, 8,000 tokens/min. The large model was at ~190k tokens used on 2 Dec afternoon; do not call it live until the rolling 24h window clears. Replays from cache cost nothing.

## Standing rules
- Unseen-test discipline: do not change prompts or rules after seeing results on a set and still call it unseen.
- Report limitations honestly; disclose AI tools in DISCLOSURES.md.
