# ollama-gfx906: official Ollama 0.40.21 with a source-built gfx906 HIP backend.
# Build only through scripts/build.sh; every ARG below comes from versions.lock.
#
# Layout (same as upstream's v0.40.21 rocm image):
#   /usr/bin/ollama                         official binary
#   /usr/lib/ollama/llama-server, libggml-base.so*, libggml-cpu-*.so, ...
#                                           official CPU payload
#   /usr/lib/ollama/rocm_v7_2/libggml-hip.so
#                                           built here, AMDGPU_TARGETS=gfx906
#   /usr/lib/ollama/rocm_v7_2/lib*.so*      ROCm 7.2.1 runtime, except:
#   /usr/lib/ollama/rocm_v7_2/librocblas.so.5*
#   /usr/lib/ollama/rocm_v7_2/rocblas/library/
#                                           rocBLAS 5.2.0 + Tensile built here
#                                           from rocm-libraries rocm-7.2.1 for
#                                           gfx906 (stock 7.2.1 has no gfx906
#                                           Tensile kernels)

ARG OFFICIAL_IMAGE
ARG BUILDER_IMAGE
ARG RUNTIME_IMAGE

# --- Official binary and CPU payload; all GPU variant directories dropped ----
FROM ${OFFICIAL_IMAGE} AS official
RUN find /usr/lib/ollama -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} + \
    && test -x /usr/bin/ollama \
    && test -x /usr/lib/ollama/llama-server \
    && ls /usr/lib/ollama/libggml-base.so* >/dev/null

# --- Shared toolchain: upstream's rocm_v7_2 builder setup --------------------
FROM ${BUILDER_IMAGE} AS toolchain
ARG CMAKE_VERSION
ARG CMAKE_SHA256
ARG NINJA_VERSION
ARG NINJA_SHA256
ARG TENSILE_PYTHON_VERSION
RUN dnf install -y git unzip gcc-toolset-13-gcc gcc-toolset-13-gcc-c++ gcc-toolset-13-binutils \
        "python${TENSILE_PYTHON_VERSION}" "python${TENSILE_PYTHON_VERSION}-pip" \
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

# --- rocBLAS + Tensile for gfx906 from the locked ROCm 7.2.1 sources ---------
# Runs in parallel with hip-builder until the overlay step needs its output.
FROM toolchain AS rocblas-builder
ARG ROCM_LIBRARIES_COMMIT
ARG ROCBLAS_VERSION
ARG ROCBLAS_GPU_TARGETS
ARG MSGPACK_CXX_COMMIT
ARG TENSILE_PYTHON_VERSION
ARG BUILD_JOBS=
RUN git init -q msgpack-c \
    && git -C msgpack-c fetch -q --depth 1 https://github.com/msgpack/msgpack-c.git "${MSGPACK_CXX_COMMIT}" \
    && git -C msgpack-c checkout -q --detach FETCH_HEAD \
    && test "$(git -C msgpack-c rev-parse HEAD)" = "${MSGPACK_CXX_COMMIT}" \
    && cmake -S msgpack-c -B msgpack-c/build -DCMAKE_BUILD_TYPE=Release \
        -DMSGPACK_BUILD_TESTS=OFF -DMSGPACK_BUILD_EXAMPLES=OFF \
    && cmake --build msgpack-c/build \
    && cmake --install msgpack-c/build \
    && rm -rf msgpack-c
# Partial, sparse fetch of the monorepo: only rocBLAS and the shared Tensile
# (cone-mode patterns written directly so no git-version-specific CLI is needed).
RUN git init -q rocm-libraries \
    && git -C rocm-libraries remote add origin https://github.com/ROCm/rocm-libraries.git \
    && git -C rocm-libraries config remote.origin.promisor true \
    && git -C rocm-libraries config remote.origin.partialclonefilter blob:none \
    && git -C rocm-libraries config core.sparseCheckout true \
    && git -C rocm-libraries config core.sparseCheckoutCone true \
    && printf '%s\n' '/*' '!/*/' '/projects/' '!/projects/*/' '/projects/rocblas/' \
        '/shared/' '!/shared/*/' '/shared/tensile/' > rocm-libraries/.git/info/sparse-checkout \
    && git -C rocm-libraries fetch -q --depth 1 --filter=blob:none origin "${ROCM_LIBRARIES_COMMIT}" \
    && git -C rocm-libraries checkout -q --detach FETCH_HEAD \
    && test "$(git -C rocm-libraries rev-parse HEAD)" = "${ROCM_LIBRARIES_COMMIT}" \
    && test -f rocm-libraries/projects/rocblas/CMakeLists.txt \
    && test -d rocm-libraries/shared/tensile/Tensile
COPY constraints/tensile-pip.txt /work/constraints/tensile-pip.txt
COPY scripts/build-rocblas.sh /usr/local/bin/build-rocblas
RUN PIP_CONSTRAINT=/work/constraints/tensile-pip.txt \
    TENSILE_PYTHON="/usr/bin/python${TENSILE_PYTHON_VERSION}" \
    bash /usr/local/bin/build-rocblas /work/rocm-libraries /opt/rocblas-gfx906 \
    && rm -rf /work/rocblas-build

# --- gfx906 HIP backend, built like upstream's llama-server-rocm_v7_2 stage ---
FROM toolchain AS hip-builder
ARG OLLAMA_COMMIT
ARG LLAMA_CPP_TAG
ARG LLAMA_CPP_COMMIT
ARG AMDGPU_TARGETS
ARG BUILD_JOBS=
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
# Swap the bundled stock rocBLAS for the gfx906 build.
COPY --from=rocblas-builder /opt/rocblas-gfx906/ /opt/rocblas-gfx906/
COPY scripts/overlay-rocblas.sh /usr/local/bin/overlay-rocblas
RUN bash /usr/local/bin/overlay-rocblas /opt/rocblas-gfx906 /export/lib/ollama/rocm_v7_2 \
    && install -D -m 0644 /opt/rocblas-gfx906/rocblas.sha256 /export/share/rocblas.sha256

# --- Runtime: same base and packages as the official final stage ------------
FROM ${RUNTIME_IMAGE} AS runtime
ARG OLLAMA_VERSION
ARG OLLAMA_COMMIT
ARG LLAMA_CPP_COMMIT
ARG ROCM_VERSION
ARG AMDGPU_TARGETS
ARG ROCM_LIBRARIES_COMMIT
ARG ROCBLAS_VERSION
ARG ROCBLAS_GPU_TARGETS
LABEL org.opencontainers.image.title="ollama-gfx906" \
      org.opencontainers.image.description="Official Ollama ${OLLAMA_VERSION} with source-built ${AMDGPU_TARGETS} HIP backend and rocBLAS (ROCm ${ROCM_VERSION})" \
      org.opencontainers.image.version="${OLLAMA_VERSION}-r1" \
      org.opencontainers.image.source="https://github.com/sctingram/ollama-gfx906" \
      io.github.sctingram.ollama.revision="${OLLAMA_COMMIT}" \
      io.github.sctingram.llama-cpp.revision="${LLAMA_CPP_COMMIT}" \
      io.github.sctingram.rocm.version="${ROCM_VERSION}" \
      io.github.sctingram.gpu-targets="${AMDGPU_TARGETS}" \
      io.github.sctingram.rocm-libraries.revision="${ROCM_LIBRARIES_COMMIT}" \
      io.github.sctingram.rocblas.version="${ROCBLAS_VERSION}" \
      io.github.sctingram.rocblas.gpu-targets="${ROCBLAS_GPU_TARGETS}"
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libvulkan1 libopenblas0 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=official /usr/bin/ollama /usr/bin/ollama
COPY --from=official /usr/lib/ollama/ /usr/lib/ollama/
COPY --from=hip-builder /export/lib/ollama/rocm_v7_2/ /usr/lib/ollama/rocm_v7_2/
COPY --from=hip-builder /export/share/rocblas.sha256 /usr/share/ollama-gfx906/rocblas.sha256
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
