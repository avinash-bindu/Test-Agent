# Images of the testbed services: one named target per agent stack, all from this one file.
# The build context is the repository root. No build argument and no environment variable: how the services find each
# other comes from docker/hosts.json and the two settings overlays baked in here.

FROM python:3.14-slim AS base
WORKDIR /app
RUN useradd --create-home --uid 10001 testbed && mkdir data logs && chown testbed data logs
COPY testbed_common testbed_common
RUN pip install --no-cache-dir --disable-pip-version-check -e ./testbed_common
COPY docker/hosts.json hosts.json

# CrewAI needs Python 3.13 (agents/risk_crewai/python.txt).
FROM python:3.13-slim AS base313
WORKDIR /app
RUN useradd --create-home --uid 10001 testbed && mkdir data logs && chown testbed data logs
COPY testbed_common testbed_common
RUN pip install --no-cache-dir --disable-pip-version-check -e ./testbed_common
COPY docker/hosts.json hosts.json

# The scripted model needs only the standard library.
FROM base AS llm
USER testbed
CMD ["python", "-m", "testbed_common.mockllm"]

# Locked versions are used; the lock's editable line (a workstation path) and Windows-only packages are dropped.
FROM base AS router
COPY agents/router_openai agents/router_openai
RUN grep -vE '^(-e |pywin32)' agents/router_openai/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
USER testbed
CMD ["python", "agents/router_openai/app.py"]

FROM base AS policy
COPY agents/policy_langgraph agents/policy_langgraph
RUN grep -vE '^(-e |pywin32)' agents/policy_langgraph/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
USER testbed
CMD ["python", "agents/policy_langgraph/app.py"]

FROM base313 AS risk
COPY agents/risk_crewai agents/risk_crewai
RUN grep -vE '^(-e |pywin32)' agents/risk_crewai/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
USER testbed
CMD ["python", "agents/risk_crewai/app.py"]

FROM base AS refund
COPY agents/refund_adk agents/refund_adk
RUN grep -vE '^(-e |pywin32)' agents/refund_adk/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
USER testbed
CMD ["python", "agents/refund_adk/app.py"]

FROM base AS notify
COPY agents/notify_autogen agents/notify_autogen
RUN grep -vE '^(-e |pywin32)' agents/notify_autogen/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
USER testbed
CMD ["python", "agents/notify_autogen/app.py"]

FROM base AS rag
COPY agents/rag agents/rag
RUN grep -vE '^(-e |pywin32)' agents/rag/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
COPY docker/rag.config.json agents/rag/config.local.json
USER testbed
CMD ["python", "agents/rag/app.py"]

# Also runs the data service, the vendor, the model provider and the seeding, by command.
FROM base AS storage
COPY agents/storage agents/storage
COPY agents/rag/llm.py agents/rag/llm.py
RUN grep -vE '^(-e |pywin32)' agents/storage/requirements.lock.txt > /tmp/lock && pip install --no-cache-dir --disable-pip-version-check -r /tmp/lock
COPY docker/storage.config.json agents/storage/config.local.json
USER testbed
CMD ["python", "agents/storage/app.py"]
