FROM python:3.12.7-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends libmagic1 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-api.txt ./
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.9.0+cpu
RUN pip install -r requirements-api.txt

COPY app.py ./
COPY src ./src
COPY backend ./backend

EXPOSE 8000

CMD ["uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8000"]
