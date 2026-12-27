# syntax=docker/dockerfile:1.7
# Build only with scripts/build.sh. All external images and source commits must be locked.
ARG ROCM_IMAGE
ARG OFFICIAL_IMAGE
FROM ${OFFICIAL_IMAGE} AS official

FROM ${ROCM_IMAGE} AS source-builder
ARG OLLAMA_COMMIT
ARG ROCBLAS_COMMIT
LABEL org.opencontainers.image.title="ollama-gfx906" \
      org.opencontainers.image.description="Independent source-built gfx906 backend experiment"
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git cmake ninja-build make build-essential pkg-config \
    python3 python3-venv python3-pip libnuma-dev libelf-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
RUN git clone --filter=blob:none https://github.com/ollama/ollama.git ollama && \
    cd ollama && git checkout --detach "$OLLAMA_COMMIT" && \
    test "$(git rev-parse HEAD)" = "$OLLAMA_COMMIT"
RUN git clone --filter=blob:none https://github.com/ROCm/rocm-libraries.git rocm-libraries && \
    cd rocm-libraries && git checkout --detach "$ROCBLAS_COMMIT" && \
    test "$(git rev-parse HEAD)" = "$ROCBLAS_COMMIT"

FROM source-builder AS rocblas-builder
COPY scripts/build-rocblas.sh scripts/export-rocblas.sh /usr/local/bin/
RUN /usr/local/bin/build-rocblas.sh /work/rocm-libraries/projects/rocblas && \
    /usr/local/bin/export-rocblas.sh /work/rocm-libraries/projects/rocblas /export/rocblas

FROM source-builder AS hip-builder
COPY scripts/build-hip.sh /usr/local/bin/
WORKDIR /work/ollama
RUN /usr/local/bin/build-hip.sh /work/ollama /export/backend

# The developer image is deliberately retained for initial ABI compatibility.
# Optimize size only after tests pass; do not mix unrelated ROCm versions.
FROM ${ROCM_IMAGE} AS runtime
ARG OLLAMA_COMMIT
ARG ROCBLAS_COMMIT
LABEL org.opencontainers.image.title="ollama-gfx906" \
      org.opencontainers.image.version="0.40.21-r1" \
      org.opencontainers.image.source="https://github.com/ollama/ollama" \
      org.opencontainers.image.revision="${OLLAMA_COMMIT}" \
      org.opencontainers.image.vendor="independent experimental build" \
      org.opencontainers.image.description="Source HIP gfx906 and rocBLAS/Tensile; validation required" \
      org.opencontainers.image.licenses="See upstream license files" \
      gfx906.rocblas.source-revision="${ROCBLAS_COMMIT}"
RUN apt-get update && apt-get install -y --no-install-recommends binutils ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=official /bin/ollama /bin/ollama
COPY --from=official /usr/lib/ollama/ /usr/lib/ollama/
# Keep the custom rocBLAS separate from official ROCm and Ollama files.
COPY --from=rocblas-builder /export/rocblas/ /opt/gfx906/lib/
COPY --from=hip-builder /export/backend/libggml-hip.so /usr/lib/ollama/rocm/libggml-hip.so
COPY scripts/validate-image.sh /usr/local/bin/validate-image
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/models \
    OLLAMA_LLM_LIBRARY=rocm \
    HSA_OVERRIDE_GFX_VERSION=9.0.6 \
    OLLAMA_FLASH_ATTENTION=1 \
    OLLAMA_KV_CACHE_TYPE=q4_0 \
    OLLAMA_CONTEXT_LENGTH=262144 \
    OLLAMA_NUM_PARALLEL=1 \
    ROCBLAS_TENSILE_LIBPATH=/opt/gfx906/lib/rocblas/library \
    LD_LIBRARY_PATH=/opt/gfx906/lib:/usr/lib/ollama/rocm:/usr/lib/ollama:/opt/rocm/lib
RUN chmod +x /usr/local/bin/validate-image && \
    /usr/local/bin/validate-image --static
EXPOSE 11434
VOLUME ["/models"]
ENTRYPOINT ["/bin/ollama"]
CMD ["serve"]
