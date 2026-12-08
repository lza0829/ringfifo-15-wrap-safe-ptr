FROM python:3.11-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    iverilog yosys \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ENV 环队目录=/workspace
ENV 仿真耗时上限毫秒=15000
ENV 综合耗时上限毫秒=30000
EXPOSE 13020
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "13020"]
