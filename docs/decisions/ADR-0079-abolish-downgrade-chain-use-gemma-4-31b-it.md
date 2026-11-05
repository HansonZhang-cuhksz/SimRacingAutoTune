# ADR-0079 — Abolish downgrade chain and use google/gemma-4-31b-it

## Context

1. **Cascading API timeouts**:
   The previous model chain defaulted to four models (`stepfun-ai/step-5-preview`, `deepseek-ai/deepseek-v4.1-flash`, `z-ai/glm-5.3-flash`, `minimaxai/minimax-m3.1-flash`). Live API endpoints on build.nvidia.com for these reasoning models frequently timed out or hung on real prompt and tool schemas, triggering multi-minute timeouts and probe delays.
2. **Downgrade chain latency and failure cascading**:
   When models timed out, the client executed a probe turn and walked through a downgrade chain across all four models. This resulted in cumulative latencies of several minutes per turn without producing a responsive answer for the driver.
3. **Availability of Google Gemma 4 31B IT**:
   The Google Gemma 4 31B instruction-tuned model (`google/gemma-4-31b-it`) is hosted directly on NVIDIA NIM (build.nvidia.com) with native function calling support, answering prompts and tool calls in 6–7 seconds rather than hundreds of seconds.

## Decision

1. **Set `google/gemma-4-31b-it` as default model**:
   - In `src/acautotune/agent/client.py`, set `DEFAULT_MODEL = "google/gemma-4-31b-it"` and `DEFAULT_CHAIN = (DEFAULT_MODEL,)`.
2. **Abolish downgrade chain by default**:
   - When running with the single default model, bypass the multi-model probe round and directly query `google/gemma-4-31b-it`.
   - On timeout or empty response, fail fast with a clear error rather than cascading through slow fallback models.
   - Retain optional support for multi-model chains only when explicitly configured via `ACAUTOTUNE_NVIDIA_MODELS`.
3. **Budget and preflight alignment**:
   - Update `preflight.py` to check for `google/gemma-4-31b-it` availability on the NIM endpoint.

## Consequences

- The mechanics agent answers promptly (typically within 6–10 seconds) rather than hanging or timing out.
- Unreliable reasoning model fallback cascading is eliminated.
- The sidebar displays `google/gemma-4-31b-it` as the active backend model.
