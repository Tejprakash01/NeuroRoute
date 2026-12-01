# NeuroRoute: self-optimizing AI inference

**NeuroRoute builds a different computation graph for every input.** Each request gets its own path rather than going through one fixed pipeline. For each request, it decides:

- which model runs
- whether to retrieve from a knowledge base or the web
- whether to call a tool
- whether vision or speech processing is needed
- whether other models should verify the answer
- how much budget to spend
- when to stop

It learns from every request it serves, so routing gets cheaper over time.

```
Input → Complexity Estimator → Graph Planner → Async Execution → Confidence Check → Escalate / Stop
                                    ▲                                                   │
                                    └──────────── Self-optimizer (learns per category) ◄┘
```

| Easy request | KB question | High-risk request |
|---|---|---|
| Small 20B model, fast-accept, **~0.5 s** | Hybrid RAG + small model + judge, **~1–2 s** | KB/web evidence + 2 models in parallel + verifier, **~4–6 s** |

Stack: React + TypeScript + React Flow frontend, FastAPI backend, Docker, and a Render Blueprint. It runs entirely on **free API tiers** (Groq, Google Gemini and OpenRouter).

---

## How it meets the challenge requirements

| Requirement | Implementation |
|---|---|
| ≥ 3 computational components / models | 9 models across 3 providers (GPT-OSS 20B/120B and Qwen 3.8 27B vision on Groq; Gemini 3.5 Flash / 3.1 Flash-Lite; Nemotron 3 Ultra, Nemotron 3.5 Lightning and Gemma 4 31B via OpenRouter), plus Whisper, hybrid RAG, web search, Wikipedia, a calculator and a date tool. |
| Dynamic routing | Per-request computation graph: the start level, retrieval source, tools, vision/speech and number of voters all depend on the input. |
| Confidence estimation | Fused score from an LLM judge, ensemble agreement, evidence grounding, a hedging detector and tool backing. Calibration (ECE) is reported in the benchmark. |
| Cost / latency tracking | Per-node latency, tokens and shadow cost, streamed live and stored per trace. Dashboard and timeline views. |
| Automatic escalation | L0 → L1 → L2 when confidence < risk-dependent threshold, *and* the learned cost/latency of the next level still fits the request budget. |
| Measurable improvement | `eval/run.py` compares against 3 fixed pipelines on 86 labelled questions; results appear on the **Benchmark** page. |

## Architecture

### 1. Complexity & risk estimator (`backend/app/core/estimator.py`)
- **Stage 1 (~1 ms):** a softmax-regression classifier over n-grams plus 19 hand-crafted features.
  - Features include math/code/risk lexicons, a recency signal, and a **knowledge-base relevance probe** (BM25 against the private docs).
  - It outputs a category (9 classes), complexity ∈ [0,1], risk (low/medium/high) and required capabilities.
  - It's trained offline in pure numpy (`scripts/train_estimator.py`), so there are no ML dependencies at runtime.
- **Stage 2:** used only when the classifier is unsure (p < 0.45). A small LLM router call returns JSON, and its result is blended with the classifier's.

### 2. Graph planner and escalation ladder (`backend/app/core/engine.py`)

| Level | Graph |
|---|---|
| **Tool** | Pure arithmetic goes straight to the SymPy calculator. **No LLM, about 5 ms, $0.** |
| **L0** | Small model (+ KB passages / web evidence / calculator only if the estimator says the request needs them) → judge (or fast-accept for trivial low-risk requests) |
| **L1** | Medium model + retrieval added automatically (KB if relevant, otherwise web + Wikipedia) + tools → judge |
| **L2** | 2–3 models from different families in parallel → reasoning verifier that measures agreement and synthesises the final answer |

- **Starting level:** high-risk requests (medical, legal, financial) start at L2. Every other request starts where the self-optimizer predicts the cheapest sufficient level is.
- **Budgets:** the Eco, Balanced and Max modes cap cost, latency and maximum level, and shift the confidence thresholds.
- **Stopping:** every run records why it stopped: `confident`, `max_level`, `budget_cost`, `budget_latency` or `exact_tool`.
- **Escalation context:** when a level escalates, the judge's notes are passed to the next level ("reflective escalation").

### 3. Confidence estimation (`backend/app/core/confidence.py`)
`confidence = weighted mean(judge | verifier, agreement, grounding, hedge, tool)`, with hard caps when the answer hedges or a judge rejects it.

Thresholds depend on risk: 0.70 for low, 0.76 for medium and 0.82 for high.

### 4. Self-optimizer (`backend/app/core/optimizer.py`)
- **Policy:** for every (category, level) pair, the optimizer keeps a Beta posterior of *P(this level alone is sufficient)*.
  - New requests start at the cheapest level whose **Thompson sample** clears 0.65.
  - Example: if math questions keep failing at L0, it learns to start math at L1.
- **Budget estimates:** it also learns cost and latency EMAs per level. The escalation controller uses these to check whether the next level still fits the request's budget.
- **Warm start:** the policy learned during the benchmark is saved and loaded when the deployed app starts.

### 5. Providers (`backend/app/providers/hub.py`, `backend/app/models.yaml`)
- All three providers are called through their OpenAI-compatible APIs.
- **Roles, not models:** each role (`small`, `medium`, `large`, `alt`, `judge`, `verifier`, `vision`, …) has a **fallback chain** across providers.
- **Free-tier handling:** per-provider rate limiting, cooldowns after 429s, and automatic disabling of retired models. If every model of a role is down, the role borrows a model from a neighbouring role instead of failing (free tiers retire models often).
- **Shadow cost:** tokens × each model's published *paid* price, so strategies can be compared fairly even though every call is free.

### 6. Private knowledge base (`backend/knowledge_base/`)
- Six documents about a **fictional** company, Aerolark Systems: HR, expenses, drone specification, warranty, security and an overview.
- Because every fact is invented, a model can only answer correctly by retrieving it, so the benchmark measures whether RAG is used when it's needed.
- **Retrieval:** BM25 combined with Gemini embeddings through reciprocal-rank fusion. It falls back to BM25 alone if no embedding key is set.

## Benchmark

Run with `python -m eval.run`. The dataset is 86 questions: simple, factual, private-KB, math, reasoning, code, high-risk and creative. Answers are graded by exact match, numeric tolerance or regex, plus an LLM rubric grader for open-ended answers.

Baselines:
- **Fixed small:** GPT-OSS 20B for everything.
- **Fixed large:** GPT-OSS 120B for everything.
- **Fixed full pipeline:** KB + web retrieval + 2-model ensemble + verifier for everything.

<!-- RESULTS:START -->
_Results are produced by `python -m eval.run` and shown on the Benchmark page of the app._
<!-- RESULTS:END -->

## Run locally

```bash
# 1. keys (all free): Groq, Gemini, OpenRouter
cp .env.example .env   # fill in the keys

# 2. backend
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.check_models                    # verify which free models respond
uvicorn app.main:app --reload --port 8000

# 3. frontend (another terminal)
cd frontend && npm install && npm run dev         # http://localhost:5173
```

Or with Docker (app + Postgres): `docker compose up --build`, then open http://localhost:8000.

### Tests and benchmark
```bash
cd backend
pip install pytest && python -m pytest -q         # offline tests (no keys needed)
python -m eval.run                                # full benchmark (resumable; respects rate limits)
python -m eval.run --summary-only                 # rebuild summary.json from cached runs
python -m scripts.train_estimator                 # retrain the complexity estimator
```

## Deploy to Render (free)

1. Push this repo to GitHub.
2. In the Render dashboard, choose **New → Blueprint** and select the repo. `render.yaml` defines a single Docker web service.
3. When prompted, enter `GROQ_API_KEY`, `GEMINI_API_KEY` and `OPENROUTER_API_KEY`.

The multi-stage `Dockerfile` builds the React app, and FastAPI serves it alongside the API, so there's one URL and no CORS setup. Free Render instances sleep after 15 minutes idle; the first request after that takes about 30–60 s.

**Persistence.** The Blueprint also creates a free Render Postgres database and passes its URL to the app as `DATABASE_URL`. Request traces, dashboard history and the self-optimizer's learned policy therefore survive restarts and redeploys.
- Render's free Postgres expires after a limited period. For long-lived storage, set `DATABASE_URL` to any other Postgres, such as Neon's free tier.
- With no `DATABASE_URL`, the app falls back to a local SQLite file.
- `GET /api/health` reports which backend is in use.

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/route` | Run a request; streams graph events over Server-Sent Events (`node_start`, `node_end`, `analysis`, `route`, `confidence`, `escalate`, `final`) |
| `POST /api/route/sync` | Same, but returns only the final trace |
| `POST /api/estimate` | Classifier-only route prediction (used for the live hint while typing) |
| `GET /api/metrics` · `GET /api/optimizer` · `GET /api/benchmark` · `GET /api/config` | Dashboard data |

Request body: `{ "query": "...", "image": "data:...", "audio": "data:...", "mode": "eco|balanced|max", "strategy": "adaptive|fixed_small|fixed_large|fixed_full", "force_level": null }`

## Project structure

```
backend/
  app/
    core/        estimator, engine (planner + executor + escalation), confidence, optimizer, prompts
    providers/   multi-provider hub with fallbacks, rate limits, shadow cost
    rag/         hybrid BM25 + embedding index
    tools/       calculator (SymPy), web search, Wikipedia, date/time
    models.yaml  model registry and role fallback chains
  knowledge_base/  private docs for RAG (fictional company)
  eval/            dataset, benchmark runner, cached results
  scripts/         estimator training data/trainer, model health check
  tests/
frontend/src/
  pages/       Playground, Dashboard, Benchmark, Architecture
  components/  live React Flow pipeline graph, timeline, run panel
Dockerfile · render.yaml · docker-compose.yml
```
