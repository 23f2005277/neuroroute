# NeuroRoute — handoff (updated 7 Dec 2026)

Hackathon: SNH'26 AI track, problem NeuroRoute (SNH-AI-02). Deadline extended to 8 Dec 2026, 11:59 pm IST.
Stack: FastAPI + Vue 3/Vite. Groq free tier only (gpt-oss-20b small, gpt-oss-120b large, qwen3.8-27b optional second opinion, tested only on a small dev sample and not used in any reported result).
STATUS (7 Dec): rules frozen; unseen set run once; Evaluation page, image input, deployment (Render + Vercel, URLs in README) and the demo cache are done. Remaining: demo video, final README links, submit. The run procedures kept under "Open items" are historical records of how each step was done.

## What exists
- Backend: strict-JSON solver client with SQLite cache, router (small → large → second), verifiers (format, dimensions via pint, recompute via safe AST evaluator, bounds), calculator repair (off at every target), quota tracking.
- Frontend: answer, status badges, route graph, token / latency / estimated cost.
- Scripts (run from `backend`): `smoke`, `verify`, `evaluate`, `check_data`, `routing_study` (all accept `--split dev|test|calibration|all`).
- Tests: 163 pass (`cd backend && python -m pytest -q`, 7 Dec). Also run `python -m scripts.freeze`: it must print OK.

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
- Calibration is 10 templated types, not 140 independent questions. The gate's Wilson bound counts questions, so it is too optimistic for a NEW problem type: `python -m scripts.cluster_check` (results/cluster-check-calibration.txt) shows small/verified at 0.952 by question but 0.623 by problem type (8 of 9 types had no wrong answer), and every class falls below 0.9 by type. Describe the target as a routing setting, never as a guarantee. Changing the gate to use the family-level bound would change a frozen file, so it is future work, not part of the reported results.
- Freeze check now also hashes the unseen datasets and verifies the rules and data against git tags (`rules-frozen-v1`, `unseen-set-v1`). Tags are local until you run `git push --tags`. The unseen questions were run once (tag `unseen-run-v1`); later commits only changed how results are reported (group costs are normalised within each group), not any answer or rule.
- A learned "skip small" pre-router is not worth building (best 65% vs adaptive 66%; a perfect one 57%).

## Open items / next steps
DONE: logs regenerated; evidence gate; repair off; salvage of duplicate-"value" replies (+ scripts.salvage_cache); truncation retry (+ scripts.retry_truncated, Q98 done); duplicate-variable false alarm fixed; gate_study; freeze check; .gitignore repaired.
1. DONE (run once, results in backend/results/unseen-*.txt). UNSEEN SET procedure as it was (data/unseen_questions.jsonl, unseen_answers.jsonl, unseen_groups.json; 30 questions U01-U30). Drafted outside the dev workflow; two fixes before any model run: U18 key 315.5 -> 315 (the sum is 315) and U19 numbers changed (it reused dev Q18's 0.5 kg and 200 N/m).
   HONEST LABEL: only 11 of 30 are new topics (Doppler U07-09, mixtures U13-15, geometric series U17-18, circle sector U22-24). The other 19 reuse topics already in dev/test/calibration with new numbers and an extra step. Grouping is fixed in unseen_groups.json before the run; report both groups and the total, and do not call the whole set "new problem types".
   Run order (nothing may change after step 2; `--split unseen` refuses to run if `python -m scripts.freeze` is not OK):
   a. `git tag unseen-set-v1` on the commit holding these files (proof they were fixed before the run).
   b. `python -m scripts.smoke --model small --split unseen | tee results/unseen-small.txt` (about 25k tokens)
   c. Check the large model's 24-hour tokens (`python -m scripts.retry_truncated --model large --split unseen` prints them), then `python -m scripts.smoke --model large --split unseen | tee results/unseen-large.txt` (about 50k tokens)
   d. `python -m scripts.gate_study --split unseen | tee results/unseen-gate-study.txt`. Uses the FROZEN calibration table as it is; never rebuild calibration.json from unseen rows.
   Salvage and the truncation retry are part of the frozen client; if a reply is truncated, `scripts.retry_truncated --split unseen --apply` is allowed. Report whatever comes out. Run once.
2. DONE, Qwen dropped from the claims. qwen/qwen3.8-27b (Groq Preview) gave usable JSON on only about 70% of a 15-question dev sample under the best settings (reasoning low: 10/15; schema not strict: 11/15), with looping or YAML-style output (`python -m scripts.qwen_probe`). It is not used in any reported result and never ran on the unseen set. The image-reading feature uses it separately and is not part of the routing rules.
   OUTAGES: `python -m scripts.outage_sim` (cache only) replays the router with small down, large down, large quota ending, both down, 30% random failures. Read `wrong+sure` (wrong answers labelled checked/likely); it should be 0. Limits: replays recorded answers, so it tests routing and fallback logic, not real network timing; the second model has no recorded answers, so it counts as unavailable. Real checks still worth doing once by hand: wrong API key (expect a 503 with a clear message) and no network.
3. DONE: Evaluation view, deploy config (render.yaml, vercel.json), image input (`/extract`, "From image" button). TO DO: fill the demo cache, then record the demo video.
   DEMO CACHE (data/demo_cache.jsonl is committed empty, so the examples are not instant yet). It needs live replies for the example questions, which only your Groq key can create:
   a. Terminal 1, backend (key in .env): `cd backend && source ../.venv/bin/activate && uvicorn app.main:app --reload --port 8000`
   b. Terminal 2, frontend: `cd frontend && npm install && npm run dev` (opens http://localhost:5173)
   c. Click each example chip once and press Solve at the default 90%. Wait for each answer. The large model is only called when small is not accepted, so only those examples will have a large reply.
   d. Stop the servers, then `cd backend && python -m scripts.export_demo_cache`. A "no cached large reply" line is fine for an example that small answered. A missing small reply means that example was not run: repeat step c for it.
   e. `git add data/demo_cache.jsonl && git commit -m "Seed the demo cache" && git push`.
4. DISCLOSURES.md: FastAPI, Uvicorn, Vue, Vite, AI-assisted question writing and code.
5. Submit before the extended deadline: 8 Dec 2026, 11:59 pm IST.

## Quotas (Groq free tier, per model per day)
200,000 tokens, 1,000 requests, 8,000 tokens/min. The large model was at ~190k tokens used on 2 Dec afternoon; do not call it live until the rolling 24h window clears. Replays from cache cost nothing.

## Standing rules
- Unseen-test discipline: do not change prompts or rules after seeing results on a set and still call it unseen.
- Report limitations honestly; disclose AI tools in DISCLOSURES.md.

Qwen3.8-27B is a Groq preview model, and the router supports it as an optional second opinion.
It was tested on a dev sample under several settings. Its best usable rate was about 70% (10–11 of 15), with degenerate or off-format output.
It is not used in any reported result, and the router runs fine without it.
Small and large were the only models behind every reported number. The outage simulation shows what happens when a model fails: the answer is labelled unverified and no extra wrong answer gets through it.
