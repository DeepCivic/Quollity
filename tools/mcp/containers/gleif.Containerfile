# The GLEIF server's release is a static Go binary that speaks stdio only. distroless/static
# carries CA certificates for https://api.gleif.org and nothing else. The base is replaced
# by the digest in tools/mcp/gleif.yaml at build time (podman build --from).
# Build context: tools/mcp/bin/gleif (the binary verified by `mlops tools fetch`).
FROM gcr.io/distroless/static-debian12:nonroot
COPY gleif-mcp-server /gleif-mcp-server
USER nonroot
ENTRYPOINT ["/gleif-mcp-server"]
