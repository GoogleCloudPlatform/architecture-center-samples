FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY *.py ./
COPY usecases ./usecases

# Worker pools don't receive HTTP traffic, so there's no port to listen on.
CMD ["python", "main.py"]
