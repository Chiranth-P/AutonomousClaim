"""
AutonomousClaim — LLM Gateway (Groq)
Centralized LLM access using Groq API:
  - Model: llama-3.1-8b-instant (free, very fast ~200 tok/s)
  - Redis response caching
  - Token usage tracking per claim
  - Cost estimation (Groq is free on free tier)
  - Automatic fallback if Groq unavailable

Get your free API key at: https://console.groq.com
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Optional

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI
from pydantic import BaseModel

REDIS_URL  = os.getenv("REDIS_URL",      "redis://redis:6379")
GROQ_KEY   = os.getenv("GROQ_API_KEY",   "")
LLM_MODEL  = os.getenv("GROQ_MODEL",     "llama-3.1-8b-instant")   # fast + free
CACHE_TTL  = 3600   # 1 hour cache
MAX_TOKENS = 512

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

app    = FastAPI(title="LLM Gateway (Groq)")
_redis: Optional[aioredis.Redis] = None


@app.on_event("startup")
async def startup():
    global _redis
    _redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
    mode   = "LIVE" if GROQ_KEY else "FALLBACK"
    print(f"[llm_gateway] started — model={LLM_MODEL} mode={mode}")


@app.on_event("shutdown")
async def shutdown():
    if _redis:
        await _redis.aclose()


class LLMRequest(BaseModel):
    prompt:     str
    claim_id:   str
    use_case:   str        # "policy_rag" | "fraud_explain" | "decision_reason"
    max_tokens: int = MAX_TOKENS


class LLMResponse(BaseModel):
    text:        str
    cached:      bool
    tokens_used: int
    cost_usd:    float
    fallback:    bool
    model:       str


def _cache_key(prompt: str) -> str:
    return f"llm:cache:{hashlib.sha256(prompt.encode()).hexdigest()[:16]}"


def _estimate_cost(tokens: int) -> float:
    # Groq free tier = $0. Paid: ~$0.05/1M tokens for llama-3.1-8b
    return round(tokens * 0.00000005, 8)


async def _track_usage(claim_id: str, use_case: str, tokens: int, cost: float, cached: bool):
    if not _redis:
        return
    key   = f"llm:usage:{claim_id}"
    data  = await _redis.get(key)
    usage = json.loads(data) if data else {"total_tokens": 0, "total_cost_usd": 0.0, "calls": []}
    usage["total_tokens"]   += tokens
    usage["total_cost_usd"]  = round(usage["total_cost_usd"] + cost, 8)
    usage["calls"].append({
        "use_case":  use_case,
        "tokens":    tokens,
        "cost_usd":  cost,
        "cached":    cached,
        "timestamp": datetime.utcnow().isoformat(),
    })
    await _redis.setex(key, 86400, json.dumps(usage))


async def _call_groq(prompt: str, max_tokens: int) -> tuple[str, int]:
    """
    Call Groq API using OpenAI-compatible endpoint.
    Returns (text, tokens_used).
    """
    if not GROQ_KEY:
        raise ValueError("GROQ_API_KEY not set")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {GROQ_KEY}",
                "Content-Type":  "application/json",
            },
            json={
                "model":       LLM_MODEL,
                "max_tokens":  max_tokens,
                "temperature": 0.1,   # low temperature for consistent JSON output
                "messages": [
                    {
                        "role":    "system",
                        "content": (
                            "You are an insurance policy expert AI. "
                            "Always respond with valid JSON when asked. "
                            "Be concise and precise."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
            },
        )
        resp.raise_for_status()
        data        = resp.json()
        text        = data["choices"][0]["message"]["content"]
        tokens_used = data["usage"]["total_tokens"]
        return text, tokens_used


def _fallback_response(use_case: str) -> str:
    """Deterministic fallback when Groq is unavailable."""
    if use_case == "policy_rag":
        return json.dumps({
            "eligible":      True,
            "approved_amount": None,
            "reasoning":     "LLM unavailable. Decision based on Tier 1 rules and Tier 2 ML model only.",
            "cited_clauses": ["Clause 4.1 - Hospitalization Coverage"],
            "confidence":    0.75,
            "fallback":      True,
        })
    elif use_case == "fraud_explain":
        return "LLM unavailable — ML fraud score used directly. Review recommended for high-risk claims."
    elif use_case == "decision_reason":
        return "LLM unavailable — rule engine and ML model outputs used for final decision."
    return "LLM unavailable. Rule-based fallback applied."


@app.post("/llm/generate", response_model=LLMResponse)
async def generate(req: LLMRequest):
    cache_key = _cache_key(req.prompt)

    # 1. Cache check
    if _redis:
        cached = await _redis.get(cache_key)
        if cached:
            data = json.loads(cached)
            await _track_usage(req.claim_id, req.use_case, 0, 0.0, cached=True)
            return LLMResponse(
                text=data["text"], cached=True,
                tokens_used=0, cost_usd=0.0,
                fallback=False, model=LLM_MODEL,
            )

    # 2. Call Groq
    fallback = False
    try:
        text, tokens = await _call_groq(req.prompt, req.max_tokens)
        cost = _estimate_cost(tokens)
        print(f"[llm_gateway] groq response: {tokens} tokens, use_case={req.use_case}")
    except Exception as e:
        print(f"[llm_gateway] Groq call failed: {e} — using fallback")
        text     = _fallback_response(req.use_case)
        tokens   = 0
        cost     = 0.0
        fallback = True

    # 3. Cache successful responses
    if not fallback and _redis:
        await _redis.setex(cache_key, CACHE_TTL, json.dumps({"text": text}))

    await _track_usage(req.claim_id, req.use_case, tokens, cost, cached=False)

    return LLMResponse(
        text=text, cached=False,
        tokens_used=tokens, cost_usd=cost,
        fallback=fallback, model=LLM_MODEL,
    )


@app.get("/llm/usage/{claim_id}")
async def get_usage(claim_id: str):
    if not _redis:
        return {"error": "Redis unavailable"}
    data = await _redis.get(f"llm:usage:{claim_id}")
    return json.loads(data) if data else {"total_tokens": 0, "total_cost_usd": 0.0, "calls": []}


@app.get("/health")
async def health():
    return {
        "status":             "ok",
        "service":            "llm_gateway",
        "provider":           "groq",
        "llm_model":          LLM_MODEL,
        "api_key_configured": bool(GROQ_KEY),
        "fallback_mode":      not bool(GROQ_KEY),
    }
