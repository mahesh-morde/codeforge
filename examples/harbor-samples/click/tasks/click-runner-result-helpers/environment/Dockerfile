FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    patch \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN git clone 'https://github.com/pallets/click.git' /app && git -C /app checkout '08b803cf32ceb2ae6a772c62d5da42757a897d44'
RUN pip install --no-cache-dir pytest==8.4.1 pytest-json-ctrf==0.3.5
RUN if [ -f /app/pyproject.toml ] || [ -f /app/setup.py ]; then pip install --no-cache-dir -e /app; fi
