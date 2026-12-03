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

## Results so far (honest) — regenerated with the FIXED verifier
Calibration (140 questions, 10 problem types): small 126/140, large 138/140 correct.
| policy | correct | cost vs always-large |
|---|---|---|
| always small | 126/140 | 28% |
| always large | 138/140 | 100% |
| adaptive (start small, verify) | 139/140* | 66% (49 escalations) |
| kNN pre-router, seen types | 139/140 | 65% |
| generic-feature pre-router, new type | 139/140 | 73% |
| perfect pre-router (upper bound) | 139/140 | 57% |
| perfect verifier (escalate only if small wrong) | 140/140 | 39% |
*Adaptive's one miss is Q66, a wrong small answer that PASSES verification. When large returns nothing usable (Q92 rejected, Q98 truncated) the study falls back to the small answer, which is right, so adaptive can beat always-large.

Small-model evidence (verdict, correct): pass 90 right / 1 wrong, not_applicable 25 right / 0 wrong, fail 11 right / 13 wrong (10 of the 13 wrong are rejected outputs with no answer).
Large model after the fix: pass 111, not_applicable 26, fail 3 (Q92, Q98 no usable answer; Q160 genuine inconsistency).

Reliability dial (accept small when a 95% one-sided Wilson lower bound on its verdict class meets the target; each problem type judged using only the other types):
| target | correct | cost | small answers accepted |
|---|---|---|---|
| 0.80-0.85 | 139/140 | 48% | 116 |
| 0.90 | 139/140 | 66% | 91 |
| 0.95 | 139/140 | 110% | 23 |
| 0.99 | 140/140 | 128% | 0 |
At 0.95 and 0.99 the policy pays for small, rejects it, then pays for large, so cost exceeds always-large. The router must skip small when no small answer can reach the target (not yet built; the study does not model it).

Findings:
- A learned "skip small" pre-router is not worth building: best case 65% vs adaptive 66%; even a perfect one only reaches 57%. Starting with small pays whenever P(small passes) > ~0.28.
- The waste is verifier coverage: 36 of 49 escalations were questions small already got right. The unit-conversion fix cut large-model false alarms from 14 to 1 but turned them into not_applicable, which still escalates at target 0.9. The gain only shows up once the gate uses evidence per verdict class (planned).
- Verifier blind spot confirmed: Q66 (wrong input acceleration, self-consistent arithmetic) passes. Wrong-answers-passed is 1, not 0. Say this in the write-up; a second model is the only fallback that catches it.
- One wrong "pass" among 91 means a 0.95 target cannot be certified from this much data (the bound sits right at 0.95). Do not claim reliability above what the sample supports.
- Calculator repair was net harmful on calibration (126 -> 122 correct): report as a negative finding; keep it off at >= 0.9.
- The 0.80-0.85 rows rest on 25/25 not_applicable answers being right; thin evidence, and wrong n/a answers certainly exist on harder questions.

## Known open items / next steps
1. DONE: logs regenerated with the fixed verifier (results/calib-small.txt, results/calib-large.txt). Re-run `python -m scripts.routing_study --small results/calib-small.txt --large results/calib-large.txt` after any verifier or gate change.
2. DONE (code, needs calibration file): evidence-based accept rule is now in `app/router/gate.py`. Classes are verified (dimensions + recompute pass), numeric_only (recompute pass, dimensions skipped), unchecked (no fail, no evidence), fail (any failed check); a solution's class is the weakest of its answers'. The router loads `data/calibration.json` at startup, accepts when a 95% one-sided Wilson lower bound on (model, class) meets the user's target, and skips small entirely when no class for small can reach the target. Falls back to the old thresholds when no calibration file is present. 28 new unit tests in `tests/test_gate.py` + 3 router tests for the skip-small shortcut; 106 pass total.
   Next: build the calibration file on your machine (cache is there, no API calls):
   `python -m scripts.build_calibration --split calibration --out data/calibration.json`
   then rerun the reliability-dial check to confirm 0.9 target now accepts numeric_only (not just verified), and spot-check skip-small triggers at 0.99.
3. 10 small-model outputs were rejected by Groq as invalid JSON (7 circuits, 3 acceleration), likely because the model uses numbers as variable names ("2", "6"). Not yet diagnosed — inspect the raw rejected text in the SQLite cache (`result` containing `invalid_output_rejected`) then consider prompt v3. A prompt change re-keys the cache (~100k small-model tokens to re-run).
5. DONE (code): a reply cut off at the output cap is retried once with a larger cap (4096) and stored under the original cache key; `python -m scripts.retry_truncated --model large` lists the cached ones (dry run), `--apply` retries them. Needs large-model quota.
6. Test Qwen with real calls; simulate outages for failure-recovery metrics; add evaluation view to the UI; write fresh unseen test set; deploy; demo video; update DISCLOSURES.md (FastAPI, Uvicorn, Vue, Vite, AI-assisted question writing and code); submit by 6 Dec.

## Quotas (Groq free tier, per model per day)
200,000 tokens, 1,000 requests, 8,000 tokens/min. The large model was at ~190k tokens used on 2 Dec afternoon; do not call it live until the rolling 24h window clears. Replays from cache cost nothing.

## Standing rules
- Unseen-test discipline: do not change prompts or rules after seeing results on a set and still call it unseen.
- Report limitations honestly; disclose AI tools in DISCLOSURES.md.
