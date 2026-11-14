# sanctions-au, for its twelve GLEIF tools (tools/mcp/gleif.yaml). Upstream's Dockerfile runs
# `pip install .`, which resolves `mcp>=1.22` and `httpx>=0.27` fresh on every build, and fetches
# the hatchling build backend unpinned; the package has no lockfile. This is the same install with
# every package pinned exactly: the set is what that `pip install .` resolved on 2026-11-14 on the
# pinned base, so a rebuild cannot pick up a new mcp (whose 1.x and 2.x error text differ, and
# calls.py reads that text). The base is replaced by the digest in tools/mcp/gleif.yaml at build
# time (podman build --from).
# Build context: the civic-lab checkout's mcp-servers/sanctions-au at the pinned commit.
FROM docker.io/library/python:3.15-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
# --no-deps everywhere: only the listed versions are installed, and `pip check` fails the build if
# the list ever stops covering what the packages require.
RUN pip install --no-cache-dir --no-deps \
      hatchling==1.33.0 packaging==26.3 pathspec==1.1.1 pluggy==1.7.0 tomlkit==0.15.2 trove-classifiers==2026.9.21.13 \
 && pip install --no-cache-dir --no-deps \
      annotated-types==0.8.0 anyio==4.16.0 attrs==26.1.0 certifi==2026.10.23 cffi==2.1.1 click==8.5.1 \
      cryptography==50.0.2 h11==0.16.0 httpcore==1.0.9 httpcore2==2.16.0 httpx==0.28.1 httpx2==2.16.0 \
      idna==3.20 jsonschema==4.26.0 jsonschema-specifications==2025.9.1 mcp==2.3.0 mcp-types==2.3.0 \
      opentelemetry-api==1.45.2 pycparser==3.12 pydantic==2.14.3 pydantic_core==2.50.4 PyJWT==2.15.1 \
      python-multipart==0.0.33 referencing==0.37.0 rpds-py==2026.9.1 sse-starlette==3.7.0 starlette==1.10.0 \
      truststore==0.10.5 typing-inspection==0.4.5 typing_extensions==4.16.0 uvicorn==0.54.0 \
 && pip install --no-cache-dir --no-deps --no-build-isolation . \
 && pip check \
 && useradd --create-home --uid 10001 sanctions
USER sanctions
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["sanctions-au"]
CMD ["serve"]
