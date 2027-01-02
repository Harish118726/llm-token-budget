FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --create-home app
USER app
WORKDIR /work
ENTRYPOINT ["llm-token-budget"]
CMD ["--help"]
