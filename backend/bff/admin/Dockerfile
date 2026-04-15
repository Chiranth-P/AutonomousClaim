FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY bff/admin/ ./bff/
ENV PYTHONPATH=/app
CMD ["uvicorn", "bff.main:socket_app", "--host", "0.0.0.0", "--port", "8302", "--log-level", "info"]
