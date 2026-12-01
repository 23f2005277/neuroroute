# NeuroRoute
Adaptive AI inference for scientific and mathematical problem solving.
Status: foundation only (data formats, model client, smoke test).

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
