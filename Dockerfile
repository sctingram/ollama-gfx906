# ollama-gfx906: official Ollama 0.40.21 with a source-built gfx906 HIP backend.
# Build only through scripts/build.sh; every ARG below comes from versions.lock.
#
# Layout (same as upstream's v0.40.21 rocm image):
#   /usr/bin/ollama                         official binary
#   /usr/lib/ollama/llama-server, libggml-base.so*, libggml-cpu-*.so, ...
#                                           official CPU payload
#   /usr/lib/ollama/rocm_v7_2/libggml-hip.so
#                                           built here, AMDGPU_TARGETS=gfx906
#   /usr/lib/ollama/rocm_v7_2/lib*.so*      ROCm 7.2.1 runtime (rocBLAS ABI 5)
#   /usr/lib/ollama/rocm_v7_2/rocblas/library/
#                                           ROCm 7.2.1 Tensile files, gfx906 kept
#
# Upstream deletes rocblas/library/*gfx90[06]* from its rocm image. This build
# keeps the gfx906 files and removes every other architecture instead.

ARG OFFICIAL_IMAGE
ARG BUILDER_IMAGE
ARG RUNTIME_IMAGE

# --- Official binary and CPU payload; all GPU variant directories dropped ----
FROM ${OFFICIAL_IMAGE} AS official
RUN find /usr/lib/ollama -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} + \
    && test -x /usr/bin/ollama \
    && test -x /usr/lib/ollama/llama-server \
    && ls /usr/lib/ollama/libggml-base.so* >/dev/null

# --- gfx906 HIP backend, built like upstream's llama-server-rocm_v7_2 stage ---
FROM ${BUILDER_IMAGE} AS hip-builder
ARG OLLAMA_COMMIT
ARG LLAMA_CPP_TAG
ARG LLAMA_CPP_COMMIT
ARG AMDGPU_TARGETS
ARG CMAKE_VERSION
ARG CMAKE_SHA256
ARG NINJA_VERSION
ARG NINJA_SHA256
ARG BUILD_JOBS=
RUN dnf install -y git unzip gcc-toolset-13-gcc gcc-toolset-13-gcc-c++ gcc-toolset-13-binutils \
    && dnf clean all
RUN curl --retry 3 -fsSL -o /tmp/cmake.tar.gz \
        "https://github.com/Kitware/CMake/releases/download/v${CMAKE_VERSION}/cmake-${CMAKE_VERSION}-linux-x86_64.tar.gz" \
    && echo "${CMAKE_SHA256}  /tmp/cmake.tar.gz" | sha256sum -c - \
    && tar xzf /tmp/cmake.tar.gz -C /usr/local --strip-components 1 \
    && rm /tmp/cmake.tar.gz \
    && curl --retry 3 -fsSL -o /tmp/ninja.zip \
        "https://github.com/ninja-build/ninja/releases/download/v${NINJA_VERSION}/ninja-linux.zip" \
    && echo "${NINJA_SHA256}  /tmp/ninja.zip" | sha256sum -c - \
    && unzip -q /tmp/ninja.zip -d /usr/local/bin \
    && rm /tmp/ninja.zip
ENV PATH=/opt/rocm/llvm/bin:/opt/rocm/bin:/opt/rh/gcc-toolset-13/root/usr/bin:$PATH \
    CC=clang CXX=clang++ \
    CXXFLAGS=--gcc-toolchain=/opt/rh/gcc-toolset-13/root/usr \
    CMAKE_GENERATOR=Ninja \
    LDFLAGS=-s
WORKDIR /work
# Fetch exactly the locked commits; no branch or tag is trusted at build time.
RUN git init -q ollama \
    && git -C ollama fetch -q --depth 1 https://github.com/ollama/ollama.git "${OLLAMA_COMMIT}" \
    && git -C ollama checkout -q --detach FETCH_HEAD \
    && test "$(git -C ollama rev-parse HEAD)" = "${OLLAMA_COMMIT}" \
    && test "$(tr -d '[:space:]' < ollama/LLAMA_CPP_VERSION)" = "${LLAMA_CPP_TAG}"
RUN git init -q llama.cpp \
    && git -C llama.cpp fetch -q --depth 1 https://github.com/ggml-org/llama.cpp.git "${LLAMA_CPP_COMMIT}" \
    && git -C llama.cpp checkout -q --detach FETCH_HEAD \
    && test "$(git -C llama.cpp rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}"
COPY patches/ /work/patches/
COPY scripts/build-hip.sh /usr/local/bin/build-hip
RUN bash /usr/local/bin/build-hip /work/ollama /work/llama.cpp /export

# --- Runtime: same base and packages as the official final stage ------------
FROM ${RUNTIME_IMAGE} AS runtime
ARG OLLAMA_VERSION
ARG OLLAMA_COMMIT
ARG LLAMA_CPP_COMMIT
ARG ROCM_VERSION
ARG AMDGPU_TARGETS
LABEL org.opencontainers.image.title="ollama-gfx906" \
      org.opencontainers.image.description="Official Ollama ${OLLAMA_VERSION} with a source-built ${AMDGPU_TARGETS} HIP backend (ROCm ${ROCM_VERSION})" \
      org.opencontainers.image.version="${OLLAMA_VERSION}-r1" \
      org.opencontainers.image.source="https://github.com/sctingram/ollama-gfx906" \
      io.github.sctingram.ollama.revision="${OLLAMA_COMMIT}" \
      io.github.sctingram.llama-cpp.revision="${LLAMA_CPP_COMMIT}" \
      io.github.sctingram.rocm.version="${ROCM_VERSION}" \
      io.github.sctingram.gpu-targets="${AMDGPU_TARGETS}"
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libvulkan1 libopenblas0 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=official /usr/bin/ollama /usr/bin/ollama
COPY --from=official /usr/lib/ollama/ /usr/lib/ollama/
COPY --from=hip-builder /export/lib/ollama/rocm_v7_2/ /usr/lib/ollama/rocm_v7_2/
COPY versions.lock /usr/share/ollama-gfx906/versions.lock
COPY scripts/validate-image.sh /usr/local/bin/validate-image
ENV OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_MODELS=/models \
    OLLAMA_LLM_LIBRARY=rocm_v7_2 \
    OLLAMA_FLASH_ATTENTION=1 \
    OLLAMA_KV_CACHE_TYPE=q4_0 \
    OLLAMA_CONTEXT_LENGTH=262144 \
    OLLAMA_NUM_PARALLEL=1
RUN chmod 0755 /usr/local/bin/validate-image \
    && /usr/local/bin/validate-image --static \
    && find /usr/bin/ollama /usr/lib/ollama -type f -print0 | sort -z | xargs -0 sha256sum \
        > /usr/share/ollama-gfx906/payload.sha256
EXPOSE 11434
VOLUME ["/models"]
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]
