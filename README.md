# AutonomousClaim

> AI-powered health insurance claim processing — event-driven, multi-agent, 3 frontends.  
> Mac Apple Silicon optimised (~10 GB RAM total).

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│  FRONTENDS (run outside Docker)                          │
│  Patient PWA :5173  │  Hospital :5174  │  Admin :5175    │
└────────┬────────────────┬──────────────────┬─────────────┘
         │ Socket.IO      │ REST + WS        │ REST + WS
┌────────▼────────────────▼──────────────────▼─────────────┐
│  BFF LAYER (3 FastAPI + Socket.IO)                        │
│  bff-patient :8300  │  bff-hospital :8301  │ bff-admin :8302 │
└─────────────────────────┬────────────────────────────────┘
                          │ Kafka · Redis · PostgreSQL
┌─────────────────────────▼────────────────────────────────┐
│  AGENT LAYER (Kafka choreography — no orchestrator)      │
│  claim-agent → document-agent → policy-agent             │
│             → fraud-agent → decision-agent → payment-agent│
│  state-tracker  │  notification-service                  │
└─────────────────────────┬────────────────────────────────┘
                          │
┌─────────────────────────▼────────────────────────────────┐
│  INFRASTRUCTURE                                           │
│  PostgreSQL :5432  Redis :6379  Kafka :9092               │
│  MinIO :9000/:9001  Qdrant :6333                          │
└──────────────────────────────────────────────────────────┘
```

---

## Claim State Machine

```
SUBMITTED → DOCUMENT_PROCESSING → POLICY_EVALUATION
          → FRAUD_SCORING → DECISION → PAYMENT → SETTLED
          → REJECTED      (terminal, any stage)
          → MANUAL_REVIEW (human adjudicator required)
```

---

## Quick Start (Mac)

### Prerequisites
```bash
brew install --cask docker   # Docker Desktop for Mac
brew install node            # Node 20+
# Python 3.12 only needed for local dev outside Docker
```

### First run
```bash
git clone <repo>
cd autonomous_claim
cp .env.example .env

# 1. Start all backend services
make up

# 2. Open 3 terminal tabs for frontends
make patient-dev     # tab 1 → http://localhost:5173
make hospital-dev    # tab 2 → http://localhost:5174
make admin-dev       # tab 3 → http://localhost:5175
```

### Run a demo
```bash
# Submit a test claim — watch it flow through all agents (~20s)
make test-claim

# High-value claim → triggers MANUAL_REVIEW
make test-claim-high-risk

# Excluded procedure → immediately REJECTED
make test-claim-rejected
```

---

## Demo Credentials

| App | URL | Credentials |
|---|---|---|
| Patient PWA | http://localhost:5173 | Any phone + OTP `123456` |
| Hospital UI | http://localhost:5174 | hospital@demo.com / demo123 |
| Admin Console | http://localhost:5175 | admin@demo.com / admin123 |

---

## Kafka Topics

| Topic | Producer | Consumer |
|---|---|---|
| `claims.submitted` | BFF Hospital | Claim Agent |
| `claims.document.processing.requested` | Claim Agent | Document Agent |
| `claims.document.processed` | Document Agent | Claim Agent |
| `claims.policy.evaluation.requested` | Claim Agent | Policy Agent |
| `claims.policy.evaluated` | Policy Agent | Claim Agent |
| `claims.fraud.scoring.requested` | Claim Agent | Fraud Agent |
| `claims.fraud.scored` | Fraud Agent | Claim Agent |
| `claims.decision.requested` | Claim Agent | Decision Agent |
| `claims.decision.made` | Decision Agent | Claim Agent |
| `claims.payment.processing.requested` | Claim Agent | Payment Agent |
| `claims.payment.processed` | Payment Agent | Claim Agent |
| `claims.events.all` | All agents | State Tracker, BFFs → Socket.IO |

---

## Service URLs

| Service | URL |
|---|---|
| Claim Agent API | http://localhost:8100/docs |
| Document Agent API | http://localhost:8101/docs |
| Policy Agent API | http://localhost:8102/docs |
| Fraud Agent API | http://localhost:8103/docs |
| Patient BFF API | http://localhost:8300/docs |
| Hospital BFF API | http://localhost:8301/docs |
| Admin BFF API | http://localhost:8302/docs |
| State Tracker API | http://localhost:8200/docs |
| MinIO Console | http://localhost:9001 |
| Qdrant Dashboard | http://localhost:6333/dashboard |
| Kafka UI | `make observability` → http://localhost:8080 |

---

## Common Commands

```bash
make logs              # Tail all service logs
make logs s=fraud-agent  # Tail one service
make ps                  # Memory usage per container
make kafka-topics        # List all topics
make down                # Stop everything
make clean               # Remove all containers + volumes
```

---

## MVP vs Phase 2

| Feature | MVP | Phase 2 |
|---|---|---|
| Policy evaluation | Tier 1 rule engine | Tier 2 XGBoost + Tier 3 LLM+RAG |
| Fraud scoring | XGBoost tabular | GNN (PyTorch Geometric) |
| OCR | Simulated pipeline | Real PaddleOCR CPU |
| Patient auth | Mock OTP (always `123456`) | Aadhaar eKYC |
| Chatbot | Rule-based response | RAG → Claude Sonnet |
| Payments | Mock UTR | Real UPI gateway |
| Push notifications | WebSocket only | FCM |
| Feature store | PostgreSQL ad-hoc | Feast |

To enable LLM (Phase 2), set `ANTHROPIC_API_KEY` in `.env` and `POLICY_TIER=3` in docker-compose.

---

## Memory Envelope (Mac Apple Silicon)

| Service | RAM |
|---|---|
| PostgreSQL | 512 MB |
| Redis | 384 MB |
| Kafka (KRaft) | 768 MB |
| MinIO | 384 MB |
| Qdrant | 384 MB |
| 6× Agent services | ~3.1 GB |
| State Tracker + Notification | 640 MB |
| 3× BFF services | 1.5 GB |
| **Total Docker** | **~7.7 GB** |
| 3× Node dev servers | ~1.5 GB |
| **Grand total** | **~9.2 GB** ✅ |
