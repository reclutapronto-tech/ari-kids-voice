FROM python:3.12-slim
WORKDIR /app
COPY app.py demo.py ./
ENV PORT=3001 ARI_DB=/data/ari.db
VOLUME ["/data"]
EXPOSE 3001
CMD ["python3", "app.py"]
