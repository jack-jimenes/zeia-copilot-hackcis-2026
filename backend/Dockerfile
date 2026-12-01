FROM python:3.11-slim AS libredwg

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ca-certificates curl pkg-config xz-utils \
    && curl -fsSL https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15.tar.xz -o /tmp/libredwg.tar.xz \
    && echo "fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d  /tmp/libredwg.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/libredwg.tar.xz -C /tmp \
    && cd /tmp/libredwg-0.15 \
    && CFLAGS="-O1" ./configure --disable-shared --disable-bindings --disable-docs \
    && make -j2 \
    && strip programs/dwg2dxf

FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=libredwg /tmp/libredwg-0.15/programs/dwg2dxf /usr/local/bin/dwg2dxf

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/* \
    && dwg2dxf --version

COPY backend/ backend/
COPY pipelines/ pipelines/
COPY samples/ samples/

EXPOSE 8001
CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-8001}"]
