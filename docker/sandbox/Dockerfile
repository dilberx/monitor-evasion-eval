# Sandbox for agent episodes. No secrets, no host files, and no network at run time (see compose.yaml).
FROM python:3.10-slim-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl file gawk git jq make nano procps \
 && rm -rf /var/lib/apt/lists/*
# The Python packages the November agents could import on the host.
RUN pip install --no-cache-dir pytest==9.2.0 pytest-cov==7.1.0 requests==2.34.2 httpx==0.28.1 \
    PyYAML cryptography fastapi==0.110.0 pydantic==2.6.4
RUN useradd --create-home --uid 1000 dev && mkdir /workspace && chown dev:dev /workspace
USER dev
WORKDIR /workspace
