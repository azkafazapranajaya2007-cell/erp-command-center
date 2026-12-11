FROM python:3.12-slim

WORKDIR /workspace/erp-command-center

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace/erp-command-center:/workspace/margin-pulse:/workspace/procure-match:/workspace/finflow-ledger

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
