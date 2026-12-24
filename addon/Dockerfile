FROM node:22-slim AS frontend-builder

ARG REPO_URL="https://github.com/onetxpanda/mesh-ha.git"
ARG REPO_REF="main"

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    git \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY . /ctx/

RUN if [ -f /ctx/pyproject.toml ]; then \
      cp -a /ctx/. /src/; \
    else \
      git clone --depth 1 --branch "${REPO_REF}" "${REPO_URL}" /src && \
      if [ -f /ctx/run.sh ]; then cp -a /ctx/run.sh /src/addon/run.sh; fi; \
    fi

WORKDIR /src/frontend
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi \
  && npm run build

FROM python:3.13-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV MESH_HOST=0.0.0.0
ENV MESH_PORT=8830

RUN apt-get update && apt-get install -y --no-install-recommends \
    bluez \
    ca-certificates \
    libdbus-1-3 \
    procps \
    tzdata \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=frontend-builder /src/pyproject.toml /app/pyproject.toml
COPY --from=frontend-builder /src/mesh_gateway /app/mesh_gateway
COPY --from=frontend-builder /src/frontend/dist /app/frontend/dist
COPY --from=frontend-builder /src/plugins/example_plugins.py /app/plugins/example_plugins.py
COPY --from=frontend-builder /src/addon/run.sh /run.sh

RUN pip install --no-cache-dir /app \
  && chmod +x /run.sh

EXPOSE 8830

CMD ["/bin/bash", "/run.sh"]
