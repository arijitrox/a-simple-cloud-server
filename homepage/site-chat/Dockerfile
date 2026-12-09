FROM python:3.12-slim
RUN pip install --no-cache-dir "aiohttp==3.*" && useradd -r -u 10002 chat
COPY app.py sdxl_workflow.json /app/
USER chat
CMD ["python", "-u", "/app/app.py"]
