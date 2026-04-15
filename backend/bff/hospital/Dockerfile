FROM python:3.12-slim
WORKDIR /app
RUN apt-get update -qq && \
    apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng \
      libglib2.0-0 libsm6 libxrender1 libxext6 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY bff/hospital/ ./bff/
ENV PYTHONPATH=/app
CMD ["uvicorn", "bff.main:socket_app", "--host", "0.0.0.0", "--port", "8301", "--log-level", "info"]
