# Disclosures
Keep this current; SNH'26 rules require disclosing significant third-party tools.

## AI assistance
- Claude (Anthropic) helped with project planning, code drafting, test writing, checking the answer keys and drafting documentation. The author reviewed, ran and committed the code.
- Claude also helped draft the benchmark questions, including the 30 held-out "unseen" questions and their worked answer key. Answer keys were checked against an independent calculation (see `backend/tests/test_unseen_set.py`).

## Models and APIs (Groq free tier)
- openai/gpt-oss-20b (small model) and openai/gpt-oss-120b (large model) produce every reported result.
- qwen/qwen3.8-27b (a Groq preview model) is supported as an optional second opinion. It was tested on a development sample (about 70% usable replies at best), so it is **not used in any reported result**.

- The "From image" feature (`backend/app/vision.py`) sends an uploaded picture to qwen/qwen3.8-27b on Groq to copy the question text. It only fills in the form for the user to check; it does not solve anything, is not part of the routing rules, and no reported result uses it.

## Backend
- FastAPI, Uvicorn, httpx, Pydantic, python-dotenv, Pint (unit checks), SQLite (standard library; answer cache and usage log), pytest.

## Frontend
- Vue 3 and Vite.

## Datasets
- `data/questions.jsonl`: 185 questions in three splits (140 calibration, 20 development, 25 test), generated from templated problem types.
- `data/unseen_questions.jsonl`: 30 held-out questions, run once against rules frozen beforehand (git tag `rules-frozen-v1`). 11 are new topics and 19 are topics seen before.
- No external datasets are used.
