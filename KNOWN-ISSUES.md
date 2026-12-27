# r1 unverified gates and limitations

1. **No host Docker or MI50 GPU in the execution environment.** Neither image
   construction nor GPU boot, smoke tests, Qwen4, 262K context, or 54.4 tok/s
   equivalence was measured by this project. Offline unit tests pass only.
2. **No upstream source checkout in this environment.** Outbound git/curl
   access to GitHub was denied here. Upstream v0.40.21 CMake target
   `ollama-local` and layout are chosen from documented Ollama build patterns,
   but must be checked against the exact locked commit on your builder. The
   build script fails closed if the backend does not appear at the expected
   location. `GGML_HIP=ON` and HIP gfx906 flags may require adaptation to the
   exact Ollama tree.
3. **ROCm support gap.** Modern ROCm may lack required gfx906 Tensile logic
   even when the compiler accepts `gfx906`; `-a gfx906` alone does not prove
   generated GEMM support or equivalence to the 156 working kernel files.
   If the 7.2 source refuses the target or fails to generate kernels, add a
   reviewed, version-pinned source patch and numerical GEMM regression tests.
4. **ROCm library footprint.** The complete ROCm developer image is large and
   unsuitable for minimized deployment. r1 retains it to prioritize ABI
   alignment and debugging before footprint optimization.
5. **ABI and runtime.** Static linkage checks are necessary, not sufficient:
   verify loaded `libggml-base.so`, `libllama.so`, `librocblas.so.5`, and HSA
   support on the actual MI50. The reference `ldd` missing `libggml-base`
   was a search-path issue (`/usr/lib/ollama` contains it).
6. **Reproducibility boundary.** Full Git source commits and Docker manifest
   digests are locked, but the build currently uses unpinned apt, pip,
   compiler-visible transitive downloads and upstream CMake FetchContent.
   A matching lock is a repeatable input, not a bitwise reproducible artifact.
   Capture a complete build log, dependency versions, `docker image inspect`,
   resulting image digest, and all generated hashes when the first build works.
   Pin or mirror transitive dependencies in a subsequent revision.
7. **No patch presumption.** The older SOLVE_TRI CPU fallback may or may not
   be appropriate for v0.40.21; do not apply without a failing test.
8. **Isolation is storage/network/config only.** Both containers share the
   physical GPU; test only after the stable model is idle.
9. **No license grant.** Upstream license and distribution conditions remain
   in force for binary images and source-derived libraries.
10. **Scope of acceptance:** The static image validator checks the HIP library
    links to ABI-5 rocBLAS **at the custom `/opt/gfx906/lib` path**. It cannot
    prove numerical correctness, that Qwen4 runs, or that a GPU was used.
