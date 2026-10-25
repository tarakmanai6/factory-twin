# --- build the React dashboard ---
FROM node:22-alpine AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- Python: simulation + API (serves the dashboard) ---
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sim/ ./sim/
COPY tests/ ./tests/
COPY backend/ ./backend/
COPY --from=frontend /web/dist ./static
ENV FRONTEND_DIR=/app/static PYTHONPATH=/app PYTHONUNBUFFERED=1
WORKDIR /app/backend
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
