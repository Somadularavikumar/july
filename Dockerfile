FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY july ./july
RUN useradd -m july && mkdir -p /app/data && chown -R july /app
USER july
ENV JULY_DATA_DIR=/app/data PYTHONUNBUFFERED=1
CMD ["python", "-m", "july", "telegram"]
