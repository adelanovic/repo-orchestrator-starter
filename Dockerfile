FROM python:3.12-slim
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY agents.py orchestrator.py repair.py outcomes.py operations.py review_pr.py dashboard.py ./
COPY web/ web/
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 ORCHESTRATOR_CONTAINER=1 ORCHESTRATOR_HTTP=1
ENTRYPOINT ["python", "dashboard.py", "--history", "/data/history.db"]
