# Upstream's Dockerfile targets AWS AgentCore and fixes the platform to linux/arm64; this is
# the same install for the host's own architecture, serving stdio instead of HTTP. The base
# is replaced by the digest in tools/mcp/writing.yaml at build time (podman build --from).
# Build context: the civic-lab checkout's mcp-servers/writing-au at the pinned commit.
FROM docker.io/library/python:3.15-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 writer
# textstat 0.7.13 counts syllables with NLTK's cmudict, which pip does not install and which
# NLTK would fetch at first use; the container runs with no network, so get_reading_level
# failed on every call. The corpus is fetched here, at build time, into a path NLTK searches.
RUN python -c "import nltk; nltk.download('cmudict', download_dir='/usr/local/share/nltk_data', quiet=True, raise_on_error=True)"
USER writer
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "writing_au.server"]
