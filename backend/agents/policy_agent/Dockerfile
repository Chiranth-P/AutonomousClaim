FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 gcc g++ && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
# Install sentence-transformers with CPU-only torch explicitly
RUN pip install --no-cache-dir torch==2.2.2 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir sentence-transformers==2.7.0 --no-deps
RUN pip install --no-cache-dir transformers==4.40.0 huggingface-hub==0.23.0 tqdm scikit-learn
RUN pip install --no-cache-dir -r requirements.txt
# Pre-download model at build time
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" || true
COPY shared/ ./shared/
COPY config/ ./config/
COPY data/ ./data/
COPY agents/policy_agent/ ./agent/
ENV PYTHONPATH=/app
CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8102", "--log-level", "info"]
