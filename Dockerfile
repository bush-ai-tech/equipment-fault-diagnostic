FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY eval ./eval
ENV FAULTDIAG_DB=/data/faultdiag.db
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "faultdiag.api:app", "--host", "0.0.0.0", "--port", "8000"]
