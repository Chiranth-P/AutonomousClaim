.PHONY: help up down infra agents bffs logs ps clean \
        patient-dev hospital-dev admin-dev \
        kafka-topics observability test-claim

# ── colours ───────────────────────────────────────────────────────────────────
BOLD  := \033[1m
GREEN := \033[0;32m
CYAN  := \033[0;36m
RESET := \033[0m

help: ## Show this help
	@echo ""
	@echo "$(BOLD)AutonomousClaim — Makefile$(RESET)"
	@echo ""
	@echo "$(CYAN)Backend$(RESET)"
	@echo "  make infra          Start infra only (postgres, redis, kafka, minio, qdrant)"
	@echo "  make agents         Start all AI agents"
	@echo "  make bffs           Start all BFF services"
	@echo "  make up             Start everything (infra + agents + bffs)"
	@echo "  make down           Stop all containers"
	@echo "  make logs           Tail all logs"
	@echo "  make logs s=NAME    Tail specific service logs"
	@echo "  make ps             Show container memory usage"
	@echo "  make clean          Remove containers + volumes (DESTRUCTIVE)"
	@echo ""
	@echo "$(CYAN)Frontends$(RESET)"
	@echo "  make patient-dev    Start Patient PWA  (port 5173)"
	@echo "  make hospital-dev   Start Hospital UI  (port 5174)"
	@echo "  make admin-dev      Start Admin UI     (port 5175)"
	@echo ""
	@echo "$(CYAN)Dev tools$(RESET)"
	@echo "  make observability  Start Kafka UI (port 8080)"
	@echo "  make kafka-topics   List all Kafka topics"
	@echo "  make test-claim     Submit a test claim end-to-end"
	@echo ""

# ── Backend targets ───────────────────────────────────────────────────────────

infra:
	@echo "$(GREEN)▶ Starting infrastructure...$(RESET)"
	docker compose up -d postgres redis kafka kafka-init minio qdrant
	@echo "$(GREEN)✓ Infra up. Waiting for Kafka to be ready...$(RESET)"
	@sleep 5

agents:
	@echo "$(GREEN)▶ Starting agents...$(RESET)"
	docker compose up -d --build claim-agent document-agent policy-agent fraud-agent decision-agent payment-agent state-tracker notification-service

bffs:
	@echo "$(GREEN)▶ Starting BFFs...$(RESET)"
	docker compose up -d --build bff-patient bff-hospital bff-admin

up:
	@echo "$(GREEN)▶ Starting full stack...$(RESET)"
	docker compose up -d --build
	@echo ""
	@echo "$(BOLD)Services$(RESET)"
	@echo "  Patient PWA      → run: make patient-dev"
	@echo "  Hospital UI      → run: make hospital-dev"
	@echo "  Admin UI         → run: make admin-dev"
	@echo "  Patient BFF      → http://localhost:8300/docs"
	@echo "  Hospital BFF     → http://localhost:8301/docs"
	@echo "  Admin BFF        → http://localhost:8302/docs"
	@echo "  Claim Agent      → http://localhost:8100/docs"
	@echo "  MinIO Console    → http://localhost:9001  (admin/password123)"
	@echo ""

down:
	docker compose down

logs:
ifdef s
	docker compose logs -f $(s)
else
	docker compose logs -f --tail=50
endif

ps:
	@docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}" \
		$$(docker ps --filter "name=ac_" -q) 2>/dev/null || echo "No ac_ containers running"

clean:
	@echo "$(BOLD)WARNING: This removes all containers and volumes!$(RESET)"
	@read -p "Continue? [y/N] " ans && [ "$$ans" = "y" ] || exit 1
	docker compose down -v --remove-orphans

# ── Frontend targets ──────────────────────────────────────────────────────────

patient-dev:
	@echo "$(GREEN)▶ Starting Patient PWA on :5173$(RESET)"
	cd frontend-patient && npm install --silent && npm run dev

hospital-dev:
	@echo "$(GREEN)▶ Starting Hospital Dashboard on :5174$(RESET)"
	cd frontend-hospital && npm install --silent && npm run dev

admin-dev:
	@echo "$(GREEN)▶ Starting Admin Console on :5175$(RESET)"
	cd frontend-admin && npm install --silent && npm run dev

# ── Dev tools ─────────────────────────────────────────────────────────────────

observability:
	@echo "$(GREEN)▶ Starting Kafka UI on :8080$(RESET)"
	docker compose --profile observability up -d kafka-ui

kafka-topics:
	docker compose exec kafka kafka-topics --bootstrap-server localhost:9092 --list

kafka-describe:
	docker compose exec kafka kafka-topics --bootstrap-server localhost:9092 --describe

test-claim:
	@echo "$(GREEN)▶ Submitting test claim...$(RESET)"
	@curl -s -X POST http://localhost:8100/claims \
		-H "Content-Type: application/json" \
		-d '{"patient_id":"PAT-TEST","hospital_id":"HOSP-001","amount":120000,"procedure_code":"LAP001","documents":[]}' \
		| python3 -m json.tool
	@echo ""
	@echo "$(CYAN)→ Copy the claim_id above and paste it into the Patient PWA or Hospital UI to track$(RESET)"

test-claim-high-risk:
	@echo "$(GREEN)▶ Submitting high-value claim (likely MANUAL_REVIEW)...$(RESET)"
	@curl -s -X POST http://localhost:8100/claims \
		-H "Content-Type: application/json" \
		-d '{"patient_id":"PAT-HIGHRISK","hospital_id":"HOSP-002","amount":450000,"procedure_code":"CAR001","documents":[]}' \
		| python3 -m json.tool

test-claim-rejected:
	@echo "$(GREEN)▶ Submitting excluded procedure claim (will be REJECTED)...$(RESET)"
	@curl -s -X POST http://localhost:8100/claims \
		-H "Content-Type: application/json" \
		-d '{"patient_id":"PAT-EXCL","hospital_id":"HOSP-001","amount":75000,"procedure_code":"COS001","documents":[]}' \
		| python3 -m json.tool
