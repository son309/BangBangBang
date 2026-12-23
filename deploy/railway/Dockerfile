FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BB_ACCELERATION=python
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY server ./server
COPY www ./www
COPY data ./data
COPY deploy/railway ./deploy/railway
CMD ["python", "deploy/railway/start.py"]
