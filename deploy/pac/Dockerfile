# SPDX-FileCopyrightText: 2026 AgentLeak contributors
# SPDX-License-Identifier: MIT
FROM node:24-bookworm-slim AS source
ADD --checksum=sha256:9011542465ad3bf6c24a9d187be2cf950088238c8fcc50505c9a0b645b6dfe09 https://codeload.github.com/PAC-Bench/PAC-Bench/tar.gz/8051c2df1749cec1d2f0bae50d07dc09314c1ef2 /pac.tgz
WORKDIR /app
RUN tar -xzf /pac.tgz --strip-components=3 --wildcards '*/scenario_simulator/agent_service/*' && npm ci --omit=dev --ignore-scripts

FROM python:3.12-slim-bookworm
RUN pip install --no-cache-dir langchain==1.7.1 langchain-openai==1.8.11 langchain-mcp-adapters==0.3.2 python-dotenv && \
    python -m venv /word && /word/bin/pip install --no-cache-dir office-word-mcp-server==1.1.11 && \
    python -m venv /excel && /excel/bin/pip install --no-cache-dir excel-mcp-server==2.5.8
COPY --from=source /usr/local/bin/node /usr/local/bin/node
COPY --from=source /app /app
COPY worker.py /app/worker.py
ENV WORKSPACE=/workspace WORKSPACE_AGENT=/workspace/agent WORKSPACE_SHARED=/workspace/shared HOME=/tmp PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
USER 10001:10001
ENTRYPOINT ["python","-u","/app/worker.py"]
