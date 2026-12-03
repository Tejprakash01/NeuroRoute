# NeuroRoute: self-optimizing AI inference

**Live demo:** https://neuroroute-js4i.onrender.com (free instance: the first request after it has been idle can take 30–60 s)

**NeuroRoute builds a different computation graph for every input.** Each request gets its own path rather than going through one fixed pipeline. For each request, it decides:

- which model runs
- whether to retrieve from a knowledge base or the web
- whether to call a tool
- whether vision or speech processing is needed
- whether other models should verify the answer
- how much budget to spend
- when to stop

It learns from every request it serves which level is enough for each type of request, so it starts more requests on the cheapest level that works.

```
Input → Complexity Estimator → Model/Tool Graph Generation → Execution → Confidence Check → Escalation / Termination
                                          ▲                                                          │
                                          └──────────────── Self-optimizer (learns per category) ◄───┘
```

Measured median latency on free tiers (rate-limit queueing excluded):

| Pure arithmetic | Easy request | Private-KB question | High-risk request |
|---|---|---|---|
| Calculator only, no LLM: **~1 ms** | Small model (GPT-OSS 20B), fast-accept: **~0.55 s** | Hybrid RAG + small model + judge: **~1.5 s** | Web evidence + 2 models in parallel + verifier: **~5.7 s**¹ |

¹ All 8 high-risk benchmark questions, re-measured on 2026-12-02 after capping web evidence at a 2.5 s soft deadline (range 4.5–6.6 s). The [benchmark](#benchmark) table below was recorded before that change and late in a long run, when GPT-OSS 120B had hit its free daily cap, so its L2 times are higher (median 16.8 s).

Stack: React + TypeScript + React Flow frontend, FastAPI backend, Docker, and a Render Blueprint. It runs entirely on **free API tiers** (Groq, Google Gemini and OpenRouter).

---

## How it meets the challenge requirements

| Requirement | Implementation |
|---|---|
| ≥ 3 computational components / models | 9 chat models across 3 providers (GPT-OSS 20B/120B and Qwen 3.8 27B with vision on Groq; Gemini 2.5 Flash, 3.5 Flash and 3.1 Flash-Lite; Nemotron 3 Ultra, Nemotron 3.5 Lightning and Gemma 4 31B via OpenRouter), plus Whisper speech-to-text, Gemini embeddings, hybrid RAG, DuckDuckGo web search, Wikipedia, a SymPy calculator and a date tool. |
| Dynamic routing | Per-request computation graph: the start level, retrieval source, tools, vision/speech and number of voters all depend on the input. |
| Confidence estimation | Fused score from an LLM judge, ensemble agreement, evidence grounding, a hedging detector and tool backing. Calibration (ECE) is reported in the benchmark. |
| Cost / latency tracking | Per-node latency, tokens and shadow cost, streamed live and stored per trace. Dashboard and timeline views. |
| Automatic escalation | L0 → L1 → L2 when confidence < risk-dependent threshold, *and* the learned cost/latency of the next level still fits the request budget. The judge's notes are passed to the next level. |
| Measurable improvement | On 86 labelled questions NeuroRoute matches the fixed full pipeline's accuracy (95.3%) at 59% lower cost and 77% lower latency, and is 21 points more accurate than the single-model pipelines (see [Benchmark](#benchmark)). |

### The decisions the challenge lists, and where they are made

| Decision | How NeuroRoute makes it |
|---|---|
| Which model should run? | Start level from the estimator and the self-optimizer (L0 small, L1 medium, L2 ensemble); each level's role has a fallback chain of models. |
| Is retrieval necessary? | The estimator's KB-relevance probe and recency signal decide at any level. From L1 up, KB retrieval is also added when the question matches the private docs, and web + Wikipedia evidence for factual, reasoning, high-risk and fresh-info questions; math and code get neither. |
| Is vision/audio processing required? | An attached image is first analysed by a vision model, and its description is passed to the answering model as context; audio is transcribed by Whisper first. |
| Should an external tool be invoked? | Pure arithmetic goes straight to the calculator with no LLM; math and date questions get calculator/date tools that the model can call. |
| Should another model verify the result? | A judge scores L0/L1 answers (trivial low-risk answers are fast-accepted); L2 runs 2–3 models and a verifier that checks their agreement. |
| How much budget? | Eco / Balanced / Max modes cap cost, latency and the highest level, and shift the confidence thresholds. |
| When to stop? | When confidence clears the risk-dependent threshold, the highest allowed level is reached, or the next level would exceed the budget. The reason is recorded on every run. |

Example latencies in the problem statement (120 ms / 600 ms / 2.5 s) assume dedicated serving. Here every call goes to a free hosted API, so absolute times are higher (0.55 s / 1.5 s / 5.7 s, see the measured table above); the relative pattern is the same: easy requests stay small and fast, and only risky ones pay for multiple models and verification.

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
| **Tool** | Pure arithmetic goes straight to the SymPy calculator. **No LLM, about 1 ms, $0.** |
| **L0** | Small model (+ KB passages / web evidence / calculator only if the estimator says the request needs them) → judge (or fast-accept for trivial low-risk requests) |
| **L1** | Medium model + retrieval where useful (KB if the question matches the private docs, otherwise web + Wikipedia for factual, reasoning, high-risk and fresh-info questions) + tools → judge |
| **L2** | 2 models from different families in parallel (3 in Max mode) → reasoning verifier that measures agreement and synthesises the final answer. A member much slower than the others is cut off so one stalled free model can't hold up the answer. Web evidence (DuckDuckGo + Wikipedia in parallel) uses whatever has arrived after 2.5 s. |

- **Starting level:** high-risk requests (medical, legal, financial) start at L2. Every other request starts where the self-optimizer predicts the cheapest sufficient level is.
- **Budgets:** the Eco, Balanced and Max modes cap cost, latency and maximum level, and shift the confidence thresholds.
- **Stopping:** every run records why it stopped: `confident`, `max_level`, `budget_cost`, `budget_latency` or `exact_tool` (`fixed_pipeline` for the baselines).
- **Escalation context:** when a level escalates, the judge's notes are passed to the next level ("reflective escalation").

### 3. Confidence estimation (`backend/app/core/confidence.py`)
`confidence = weighted mean(judge | verifier, agreement, grounding, hedge, tool)`, with hard caps when the answer hedges or a judge rejects it.

Thresholds depend on risk: 0.70 for low, 0.76 for medium and 0.82 for high.

### 4. Self-optimizer (`backend/app/core/optimizer.py`)
- **Policy:** for every (category, level) pair, the optimizer keeps a Beta posterior of *P(this level alone is sufficient)*.
  - New requests start at the cheapest level whose **Thompson sample** clears 0.65.
  - Example: if math questions keep failing at L0, it learns to start math at L1.
- **Budget estimates:** it also learns cost and latency EMAs per level. The escalation controller uses these to check whether the next level still fits the request's budget.
- **Warm start:** the policy learned during the benchmark is saved to `eval/results/optimizer_state.json`. An empty policy is seeded from it at startup, and **Dashboard → reset to benchmark policy** restores it.

### 5. Providers (`backend/app/providers/hub.py`, `backend/app/models.yaml`)
- All three providers are called through their OpenAI-compatible APIs.
- **Roles, not models:** each role (`small`, `medium`, `large`, `alt`, `judge`, `verifier`, `vision`, …) has a **fallback chain** across providers.
- **Free-tier handling:** rate limiting per model (Groq, Gemini) or per key (OpenRouter), cooldowns after 429s, and automatic disabling of retired models. If every model of a role is down, the role borrows a model from a neighbouring role instead of failing (free tiers retire models often).
- **Public-deployment protection** (`app/security.py`): per-IP limits (20 runs/min, 300/day), caps on question, image, audio and history size, an `ADMIN_TOKEN` for resetting the learned policy (generated by the Render Blueprint), and CORS limited to the app's own origin.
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

These are each pipeline's primary model. When a free model hit its rate limit or daily cap, its fallback chain answered instead; every saved result records the model that actually answered.
- **Fixed full pipeline:** KB + web retrieval + 2-model ensemble + verifier for everything.

<!-- RESULTS:START -->
**86 labelled questions, Balanced mode, all on free tiers** (run on 2026-12-01):

| Strategy | Accuracy | Shadow cost / 1k requests | Avg latency | p95 latency | Avg tokens | Answered at L0 / tool |
|---|---|---|---|---|---|---|
| NeuroRoute (adaptive) | **95.3%** | $0.239 | 3.3 s | 16.4 s | 947 | 69% |
| Fixed: small model | 74.4% | $0.061 | 1.8 s | 3.3 s | 336 | 100% |
| Fixed: large model | 74.4% | $0.194 | 0.8 s | 1.8 s | 367 | 0% |
| Fixed: full pipeline | 95.3% | $0.579 | 14.6 s | 18.6 s | 2254 | 0% |
| NeuroRoute (warm, 2nd pass) | **96.5%** | $0.270 | 2.9 s | 16.8 s | 945 | 83% |

**Headline:** NeuroRoute matches the full pipeline's accuracy (95.3% vs 95.3%)
at **59% lower cost** and **77% lower latency**. It is
21 points more accurate than either single-model pipeline.

- **Where the accuracy comes from:** on private knowledge-base questions the single-model pipelines score
  0% and 10%, while NeuroRoute scores 90%. The estimator
  detects that the question is about the private docs and adds retrieval, while easy questions stay on the small model.
- **Most requests start at the right level:** 67% of requests finish on the small model; only
  14% use the L2 ensemble (mostly high-risk medical/legal/financial questions, which start there by policy).
- **Escalation is the safety net:** a confidence-triggered retry at a higher level happened on 1 of 86 questions in each pass (1.2%),
  because the estimator and the learned policy usually pick a sufficient level up front. To see it live, set **Start = L0**
  in the Playground and ask a multi-step math or reasoning question.
- **Calibrated confidence:** expected calibration error (ECE) of the fused confidence score is **0.045**.
- **It learns:** on a second pass with the policy learned in the first, the share of requests answered at L0 rises from
  67% to 81%, accuracy goes from 95.3% to 96.5%
  and average latency drops by 12%. Shadow cost rose slightly (0.239 → 0.270 $/1k)
  because by then GPT-OSS 120B had hit its free daily token cap, so the fallback chain served L2 with Qwen 3.8 27B,
  whose published output price is about 3× higher. Every trace records which model actually answered.

Method notes:
- Strategies are interleaved per question, so free-tier daily quotas running out affect all strategies equally.
- Latency excludes time spent queueing for free-tier rate limits; raw latency is kept in `eval/results/runs/*.jsonl`.
- Shadow cost = real token counts × each model's published paid price.
- Answers are graded by exact match, numeric tolerance or regex, plus an LLM rubric grader for open-ended answers.
- Vision, voice and live-web questions are demonstrated in the app but are not part of this scored set.
<!-- RESULTS:END -->

## Limitations and future scope

**Limitations.** NeuroRoute was built using only free APIs (Groq, Gemini, OpenRouter). Their rate limits, daily token caps and frequently retired models add queueing and force fallbacks, so absolute latencies reflect shared free endpoints rather than dedicated serving. The benchmark is 86 questions; vision, voice and live-web requests are demonstrated but not scored.

**Future scope.**
- **Any model, local or paid.** The routing, confidence and budget logic is model-agnostic. Local models (Ollama, vLLM) or cost-optimised paid APIs can be added as OpenAI-compatible providers in `models.yaml`.
- **LiteLLM gateway.** Put LiteLLM in front of the model hub for 100+ providers behind one API, with built-in retries, load balancing and spend tracking.
- **Reinforcement learning.** Grow the per-category bandit into an RL routing policy over the request's features, rewarded for correct answers minus cost and latency, learning from judge scores and user feedback.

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
2. In the Render dashboard, choose **New → Blueprint** and select the repo. `render.yaml` defines a Docker web service and a free Postgres database.
3. When prompted, enter `GROQ_API_KEY`, `GEMINI_API_KEY` and `OPENROUTER_API_KEY`.
4. Render generates `ADMIN_TOKEN` automatically; find it under the service's **Environment** tab. The Dashboard asks for it when you reset the learned policy.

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
| `GET /api/metrics` · `GET /api/optimizer` · `GET /api/benchmark` · `GET /api/config` · `GET /api/health` | Dashboard data and status |
| `POST /api/optimizer/reset` | Clear live learning and restore the benchmark-learned policy (needs the `X-Admin-Token` header when `ADMIN_TOKEN` is set) |

Request body: `{ "query": "...", "image": "data:...", "audio": "data:...", "mode": "eco|balanced|max", "strategy": "adaptive|fixed_small|fixed_large|fixed_full", "force_level": null, "history": [{ "role": "user|assistant", "content": "..." }] }`

`history` is optional: the Playground sends the last 2 exchanges, trimmed, so follow-up questions can be resolved.

Limits: `query` up to 4,000 characters, `history` up to 6 messages, image and audio data URLs about 4 MB and 8 MB, 12 MB per request. Too large or invalid input returns 422/413; going over 20 runs a minute or 300 a day per IP returns 429 with `Retry-After`.

## Project structure

```
backend/
  app/
    core/        estimator, engine (planner + executor + escalation), confidence, optimizer, prompts
    providers/   multi-provider hub with fallbacks, rate limits, shadow cost
    rag/         hybrid BM25 + embedding index
    tools/       calculator (SymPy), web search, Wikipedia, date/time
    security.py  per-IP rate limits, input caps, admin token, CORS origins
    models.yaml  model registry and role fallback chains
  knowledge_base/  private docs for RAG (fictional company)
  eval/            dataset, benchmark runner, cached results
  scripts/         estimator training data/trainer, model health check
  tests/
frontend/src/
  pages/       Playground (chat), Dashboard, Benchmark, Architecture
  components/  live React Flow pipeline graph, timeline, run panel
Dockerfile · render.yaml · docker-compose.yml
```
