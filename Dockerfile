FROM python:3.13-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

# Copy dependency files first for better caching
COPY pyproject.toml .

# Install dependencies (no dev dependencies in production)
RUN uv pip install --system --no-cache-dir .

# Create persistent data folder
RUN mkdir -p /app/data

# Copy bot files
COPY . .

CMD ["python", "main.py"]