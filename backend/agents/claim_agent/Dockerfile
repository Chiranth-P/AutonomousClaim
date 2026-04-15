FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY agents/claim_agent/ ./agent/
ENV PYTHONPATH=/app
CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8100", "--log-level", "info"]
