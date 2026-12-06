FROM python:3.13-slim
WORKDIR /srv/cloud
# Lock с хешами — те же версии, что проверяет CI; из requirements.txt косвенные брались бы свежие на день сборки.
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY app ./app
# База и ключ приходят томами; секреты — окружением (см. README.md)
ENV DP_CLOUD_DB=/srv/data/cloud.db
EXPOSE 8090
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers"]
