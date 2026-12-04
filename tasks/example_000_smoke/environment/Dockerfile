FROM python:3.12.7-slim-bookworm

# Harbor's docker environment requires bash. This Debian base provides /bin/bash.
# pytest is installed here so the verifier does not use the network.
# The pin matches uv.lock. NumPy and SciPy are not installed: docs/adr/0003-tooling.md.
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
RUN uv pip install --system pytest==9.2.0

WORKDIR /workspace
ENV CFBENCH_WORKSPACE=/workspace
