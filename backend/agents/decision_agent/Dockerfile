FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY agents/decision_agent/ ./agent/
ENV PYTHONPATH=/app
CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8104", "--log-level", "info"]
