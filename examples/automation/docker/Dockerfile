# Build from the folder that holds asense_report.py:
#   docker build -f docker/Dockerfile -t asense-report .
# Run (reads the same settings as the other templates):
#   docker run --rm --env-file asense-report.env asense-report
# Add --dry-run to print the report instead of emailing it.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && pip install --no-cache-dir "git+https://github.com/semitronica/asense-python.git" \
    && apt-get purge -y git && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*
RUN useradd --system --create-home report
WORKDIR /app
COPY asense_report.py .
USER report
ENTRYPOINT ["python", "/app/asense_report.py"]
