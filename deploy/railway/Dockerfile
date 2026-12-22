FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BB_ACCELERATION=python
COPY server ./server
COPY www ./www
COPY data ./data
COPY deploy/railway ./deploy/railway
CMD ["python", "deploy/railway/start.py"]
