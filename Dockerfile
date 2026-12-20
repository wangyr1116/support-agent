FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml .
RUN pip install --no-cache-dir 'mcp>=1.27,<2' 'requests>=2.32,<3' fastapi httpx 'pydantic>=2,<3' uvicorn
COPY . .
RUN python init_ticket_db.py
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8020"]
