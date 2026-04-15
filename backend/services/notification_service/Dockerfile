FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY services/notification_service/ ./service/
ENV PYTHONPATH=/app
CMD ["uvicorn", "service.main:app", "--host", "0.0.0.0", "--port", "8201", "--log-level", "info"]
