# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Models and datasets come from fixed versions, and the build stops if a checksum differs. At run time
# nothing is downloaded.
FROM scratch AS models
ADD --checksum=sha256:828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35 --chmod=755 \
    https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/onnx/model.onnx /embedder/
ADD --checksum=sha256:d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66 --chmod=755 \
    https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/tokenizer.json /embedder/

FROM scratch AS retail
ADD --checksum=sha256:572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb --chmod=755 \
    https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip /online_retail_ii.zip

# Used only by the tests, which copy it to the host: `make assets`.
FROM scratch AS test-assets
COPY --from=models / /models/
ADD --checksum=sha256:6f81102b0100b97b8468eb04368033a23206bf1fde9d53500d5806ec1001a434 --chmod=755 \
    https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset/resolve/430d1a89bd93bd1fa23c16f29dd53e73f0087443/Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv /questions.csv

FROM ghcr.io/astral-sh/uv:0.14.0-python3.13-trixie-slim@sha256:c6596cb2d83b5631eadfed47fc0e764ff04410627982464a773739d93a8a23a6 AS python
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
RUN uv sync --frozen --no-dev --no-editable

FROM gcr.io/distroless/python3-debian13:nonroot@sha256:ea9e345788506e3b546f48ac256f461ab4c98bd08360878ae27fb1ec500304f0 AS runtime
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=python /app/.venv/lib/python3.13/site-packages /app
COPY --from=models / /assets/models/

FROM runtime AS agents
ENTRYPOINT ["/usr/bin/python3", "-m", "rag.worker"]

FROM runtime AS ingest
COPY --from=retail / /assets/retail/
# `policies` is data/policies, passed as a named build context.
# hadolint ignore=DL3022
COPY --from=policies / /assets/policies/
ENTRYPOINT ["/usr/bin/python3", "-m", "rag.ingest"]
