FROM python:3.12-slim
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY discovery.py app.py answer.py gemini.py public_gemini.py extractive.py catalog.py ingest.py retrieve.py private_upload.py pdf_worker.py private.html index.html discovery_cache.json upload_beta.py upload_beta.html ./
COPY fixtures/training.pdf fixtures/travel-policy-chat.pdf ./fixtures/
COPY new_documents/*.pdf ./new_documents/
COPY ocr_assets.py ./
COPY ocr-local/ ./ocr-local/
COPY pdf-local/ ./pdf-local/
USER 10001
RUN python -B -c "import ocr_assets as a; [a.asset(n) for n in ('frame.html', 'review.mjs', 'licenses.txt', 'tesseract-core-lstm.wasm', 'tha.traineddata')]"
CMD ["sh","-c","exec python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000} --no-access-log"]
