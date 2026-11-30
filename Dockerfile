FROM python:3.14-slim AS dependencies

WORKDIR /build
COPY requirements.txt .
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && python -m pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && useradd --create-home --uid 10001 appuser

WORKDIR /app
COPY --from=dependencies /install /usr/local
COPY . .

USER appuser
CMD ["python", "main.py"]
