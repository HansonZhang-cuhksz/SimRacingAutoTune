# ADR-0080 — NVIDIA NIM Model Benchmark and Streaming Output

## Context

1. **API Timeout and Model Viability**:
   The previous default downgrade chain (`stepfun-ai/step-5-preview`, `deepseek-ai/deepseek-v4.1-flash`, `z-ai/glm-5.3-flash`, `minimaxai/minimax-m3.1-flash`) suffered from continuous hanging and timeouts on NVIDIA NIM (`https://integrate.api.nvidia.com/v1`).
   To identify which models in the NIM catalog are actually operational, we executed a comprehensive benchmark across all models exposed by the endpoint under a 90-second timeout.
2. **Streaming Output Capability**:
   Non-streaming HTTP requests hold idle connections while the LLM generates tokens, often triggering 504 Gateway Timeouts from intermediate load balancers and CDNs on long turns. Streaming (`stream: true`) with Server-Sent Events (SSE) returns the first token immediately (low TTFT) and allows live display in the UI.

## Empirical Findings

All 84 models returned by `GET /v1/models` on NVIDIA NIM were evaluated with streaming enabled (`stream: True`), a 90-second timeout, and subsequent stability and tool-calling validation passes.

### 1. Stably Responding Models (< 90s, Verified in Consecutive Runs)

Exactly **17 models** stably responded within 90 seconds across multiple passes:

#### General-Purpose Models Supporting Function / Tool Calling (9 models)

| Model | Pass 1 Latency | Pass 2 Latency | TTFT | Tool Calling | Tool Call Latency |
|---|---|---|---|---|---|
| `nvidia/nemotron-3.5-bolt-e4b` | 1.31s | 2.47s | 0.94s | Yes | 2.36s |
| `google/diffusiongemma-26b-a4b-it` | 1.38s | 2.32s | 1.38s | Yes | 1.28s |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | 2.01s | 3.22s | - | Yes | 6.94s |
| `google/gemma-4-31b-it` (Default) | 2.31s | 3.92s | 1.25s | Yes | 3.68s |
| `mistralai/mistral-large-4-1t-a52b` | 3.00s | 16.22s | - | Yes | 7.43s |
| `poolside/laguna-xs-2.1` | 3.40s | 8.33s | 0.83s | Yes | 1.60s |
| `nvidia/nemotron-3-ultra-550b-a55b` | 3.56s | 4.16s | 2.90s | Yes | 4.39s |
| `minimaxai/minimax-m3.1-flash` | 7.43s | 6.97s | - | Yes | 3.74s |
| `meta/muse-glimmer-30b` | 11.96s | 3.43s | - | Yes | 10.60s |

#### Domain-Specialized Models Without Tool Calling (8 models)

- `nvidia/llama-3.1-nemoguard-8b-topic-control` (Guard: 0.89s, 2.32s)
- `meta/llama-guard-4-12b` (Guard: 0.95s, 2.94s, TTFT 0.92s)
- `nvidia/nemotron-parse-2.0` (Parsing: 1.10s, 2.07s)
- `nvidia/llama-3.1-nemotron-safety-guard-8b-v3` (Guard: 1.12s, 2.31s, TTFT 0.95s)
- `nvidia/riva-translate-4b-instruct-v2` (Translation: 1.26s, 2.06s, TTFT 0.91s)
- `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (1.64s, 3.88s; tools unsupported)
- `nvidia/nemotron-3.5-lightning-30b-a3b` (2.23s, 3.22s; no tool call generated)
- `meta/llama-3.2-90b-vision-instruct` (Vision: 12.83s, 10.81s, TTFT 0.95s)

### 2. Models Timing Out (> 90s)

6 models exceeded the 90.0s threshold and timed out:
- `stepfun-ai/step-5-preview` (> 90s timeout)
- `deepseek-ai/deepseek-v4.1-flash` (> 90s timeout)
- `z-ai/glm-5.3-flash` (> 90s timeout)
- `openai/gpt-oss-20b` (> 90s timeout)
- `nvidia/ising-calibration-1.5-31b` (> 90s timeout)
- `nvidia/llama-3.1-nemoguard-8b-content-safety` (> 90s timeout)

This accounts for the earlier hangs observed with the 4-model chain, where three of the four models hang on the NIM infrastructure.

### 3. Unsupported or Non-Chat Models (61 models)

- 60 models returned HTTP 404 (functions not deployed or account not provisioned on `/chat/completions`).
- 1 model (`nvidia/nemotron-parse`) returned an error requiring structured document input rather than text strings.

## Decision

1. **Enable Stream Output by Default**:
   - `NvidiaClient` defaults to `stream=True`.
   - `_handle_stream_response` parses Server-Sent Events (`data: ...`), streaming tokens to an optional `on_chunk` callback while accumulating tokens and tool calls.
   - For non-SSE responses (e.g. test transports), it transparently falls back to JSON decoding.
2. **Propagate Streaming to UI**:
   - `drive_turn`, `run`, and `Conversation.say` accept `on_chunk`.
   - In `worker.py`, tokens append directly to `state.chat.said[-1]["text"]`.
   - In `page.html`, polling accelerates to 250ms during active generation and dynamically updates the message bubble as tokens stream in.
3. **Model Selection**:
   - Retain `google/gemma-4-31b-it` as the default model due to its high reasoning quality, prompt responsiveness (2–4s), and reliable tool calling.
   - Verified backup candidates: `nvidia/nemotron-3.5-bolt-e4b`, `poolside/laguna-xs-2.1`, `nvidia/nemotron-3-ultra-550b-a55b`.

## Consequences

- Reverse-proxy connection drops and gateway timeouts are prevented.
- Time To First Token drops to under 1.5 seconds, providing immediate feedback in chat.
- All 91 automated tests across agent, preflight, and GUI pass.
