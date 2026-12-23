FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/platform/backend

RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g; s|security.debian.org|mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || true \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl xz-utils libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://registry.npmmirror.com/-/binary/node/v22.20.0/node-v22.20.0-linux-x64.tar.xz \
    | tar -xJ --strip-components=1 -C /usr/local \
    && node -v

WORKDIR /app/platform
COPY platform/backend/requirements.lock /tmp/requirements.lock
RUN pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r /tmp/requirements.lock \
    && pip install -i https://pypi.tuna.tsinghua.edu.cn/simple duckdb==2.0.1 polars==2.2.0 pandas baostock xlrd \
    && rm -f /tmp/requirements.lock

# Isolated Qlib runtime for training/backtest subprocesses (engines/qlib_env.py honours QUANTAI_QLIB_PYTHON).
RUN python -m venv /opt/qlib-venv \
    && /opt/qlib-venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple \
       pyqlib==0.9.7 lightgbm==4.7.0 pandas==2.3.3 numpy==1.26.4 pyarrow==23.0.1 scikit-learn==1.10.0 \
          scipy==1.17.1 fire==0.7.1 loguru==0.8.0 tqdm==4.70.1 baostock==0.9.4 \
          mlflow==3.12.1 mlflow-skinny==3.12.1 mlflow-tracing==3.12.1 \
    && /opt/qlib-venv/bin/python -c "import qlib, lightgbm, pandas, pyarrow, baostock"
ENV QUANTAI_QLIB_PYTHON=/opt/qlib-venv/bin/python
COPY references/qlib/scripts/dump_bin.py /app/references/qlib/scripts/dump_bin.py

COPY platform/vendor/tradingagents /app/platform/vendor/tradingagents
RUN if [ -f /app/platform/vendor/tradingagents/locked-14413379/package.json ]; then \
      cd /app/platform/vendor/tradingagents/locked-14413379 && \
      npm ci --omit=dev --ignore-scripts --registry=https://registry.npmmirror.com; \
    fi
ENV QUANTAI_TRADINGAGENTS_DIR=/app/platform/vendor/tradingagents/locked-14413379

COPY deploy/start-worker.sh /usr/local/bin/start-worker.sh
RUN chmod +x /usr/local/bin/start-worker.sh

COPY platform/backend /app/platform/backend

WORKDIR /app/platform/backend
EXPOSE 8191
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8191", "--no-proxy-headers"]
