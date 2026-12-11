FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 HM_MQTT_HOST=mosquitto
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY homemind homemind
COPY config config
COPY eval eval
COPY tests tests
