FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn httpx redis hiredis pydantic-settings python-dotenv
COPY shared/ ./shared/
COPY services/llm_gateway/ ./service/
ENV PYTHONPATH=/app
CMD ["uvicorn", "service.main:app", "--host", "0.0.0.0", "--port", "8210", "--log-level", "info"]
