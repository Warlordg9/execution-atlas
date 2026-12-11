FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/requirements.txt /app/deploy/requirements.txt
RUN python -m pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes -r deploy/requirements.txt
COPY atlas/*.py atlas/
COPY examples/replay.json examples/orders.csv examples/fills.csv examples/control.csv examples/
COPY examples/pilot/day-1/orders.csv examples/pilot/day-1/fills.csv examples/pilot/day-1/control.csv examples/pilot/day-1/mapping.json examples/pilot/day-1/
COPY examples/pilot/day-2/orders.csv examples/pilot/day-2/fills.csv examples/pilot/day-2/control.csv examples/pilot/day-2/mapping.json examples/pilot/day-2/
COPY web/index.html web/app.js web/style.css web/
COPY scripts/qualify.py scripts/qualify.py
USER 10001:10001
RUN python -m atlas verify
CMD ["python", "-m", "atlas", "verify"]
