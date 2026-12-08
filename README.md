# NeuroRoute

**Live demo:** https://neuroroute-indol.vercel.app (frontend) · API: https://neuroroute-jgdt.onrender.com/health
**Demo video:** https://drive.google.com/file/d/14jPcv0_T9luQhtMpCqYx6xjYIfdN_f-c/view?usp=sharing
**Presentation:** https://docs.google.com/presentation/d/1W12EbJU7QnKcL-uJsARbb7qgUewQ5JhT/edit?usp=sharing
The four example questions answer instantly from a saved cache. New questions call Groq and use its
free daily quota. If a first request is slow, the free-tier server may be waking up; wait a minute and retry.

Adaptive AI inference for scientific and mathematical problem solving.
Starts with a small model, verifies its answer (units, recomputation, bounds), and escalates to a
larger model only when the evidence is too weak for the chosen reliability target.
Stack: FastAPI backend, Vue 3 + Vite frontend, Groq free tier (gpt-oss-20b and gpt-oss-120b).
Scope: questions with a numeric answer and a unit. Multiple-choice, proof and figure-only questions are outside what the checks can verify.
See HANDOFF.md for results and limitations, DISCLOSURES.md for AI and tool disclosures.

## Setup
Run from the project folder (macOS/Linux):

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r backend/requirements.txt
    cp .env.example .env      # then paste your Groq key into .env

## Check it works
    cd backend
    pytest                                   # no API key or tokens needed
    python -m scripts.smoke --model small --limit 3
