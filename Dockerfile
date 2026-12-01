# Core pipeline + Spark execution path. Runs the test suite by default
# (core tests and the Spark differential test; the Airflow tests skip
# because Airflow is not installed in this image).
#   docker build -t erdq .
#   docker run --rm erdq                                   # tests
#   docker run --rm erdq python scripts/run_spark_entity_resolution_benchmark.py --entities 3000
FROM python:3.12-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-spark.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-spark.txt

COPY erdq ./erdq
COPY scripts ./scripts
COPY tests ./tests
COPY dags ./dags
COPY pytest.ini ./

CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
