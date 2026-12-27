# Known issues and open gates (r1)

1. **Not yet built or GPU-tested.** The first build on the MI50 host
   compiled `libggml-hip.so` for gfx906, then failed in `build-hip.sh` with
   `ERROR: ROCm rocBLAS has no gfx906 Tensile files`. The rocBLAS source
   build that replaces that check has not been compiled yet. The authoring
   environment has no Docker, no MI50, no C compiler and no direct network
   access to GitHub or Docker Hub. The offline checks (`bash scripts/check.sh`)
   pass, and the sparse rocm-libraries fetch was exercised against a local
   mock repository. The image build and every GPU gate still have to run on
   the Docker host.
2. **Image digests and tool checksums are unresolved.** `versions.lock`
   carries checked source commits, but the three image digests and the
   CMake/Ninja SHA-256 values are filled by `scripts/resolve-locks.sh` on the
   host. `build.sh` refuses to run until they are set.
3. **Untested build assumptions:**
   - That `docker.io/ollama/ollama:0.40.21` keeps `/usr/bin/ollama` and the
     CPU payload under `/usr/lib/ollama` (same as upstream's Dockerfile).
   - ~~That `rocm/dev-almalinux-8:7.2.1-complete` ships rocBLAS Tensile
     files for gfx906.~~ Disproved by the first build: it ships none. rocBLAS
     is now built from source (see item 6).
   - That `roc-obj-ls` can list the code objects in `libggml-hip.so` and
     `librocblas.so`. If it can't, the build prints a warning and skips that
     check (offload compression may hide the list).
   - rocBLAS source build, untested:
     - that AlmaLinux 8 AppStream provides `python3.12` and `python3.12-pip`;
     - that the pins in `constraints/tensile-pip.txt` (chosen as recent
       releases, not taken from an AMD build) install cleanly and suit
       Tensile 4.45.0;
     - that rocBLAS builds with ROCm's `amdclang++` plus the stage's
       `--gcc-toolchain` (gcc-toolset-13) flags;
     - that the new `librocblas.so.5` needs no library missing from the
       runner. If it is built with roctx and upstream's install rules didn't
       bundle `libroctx64`, `overlay-rocblas.sh` stops the build and names the
       library;
     - build time and peak RAM on the host. Lower `BUILD_JOBS` if it runs
       out of memory.
   - `overlay-rocblas.sh` has not been executed: the authoring environment
     has no compiler or `readelf` to make mock libraries.
4. **gfx906 Tensile file count may not be 156.** The ollama-mi50 reference
   reports 156. Static validation prints a NOTE when the count differs, and
   the build does not fail on it. How the reference produced its kernels is
   unknown, so a different count or different kernels can change speed.
   Compare against the reference before you treat the two as equivalent.
5. **The remaining dependencies are not fully pinned.** `dnf` and `apt`
   packages (including `python3.12` and gcc-toolset-13) are unpinned, and
   pip's own version comes from the `python3.12-pip` package. A matching
   lock gives you a repeatable recipe, not bit-identical output. Each build
   records `results/payload-*.sha256`, `results/rocblas-*.sha256` and
   `results/image-inspect-*.json`, so two builds can be compared.
6. **rocBLAS is source-built in r1.** This reverses the earlier r1 decision
   to use AMD's rocBLAS as shipped, because the first build showed ROCm 7.2.1
   has no gfx906 Tensile kernels. Reports also say its `librocblas.so` lacks
   gfx906 device code for some non-Tensile kernels (trsm and others), so
   rocBLAS is rebuilt, not just given extra kernel files. It is the same
   rocBLAS version (5.2.0, ABI 5) from the same `rocm-7.2.1` tag. Only
   `librocblas.so.5*` and `rocblas/library/` are replaced; every other ROCm
   library is the stock 7.2.1 build. hipBLASLt support is compiled out.
7. **The GPU is shared.** The test server is isolated from ollama-mi50 by
   name, port, volume and configuration, but both use the same 32 GB of
   VRAM. Only test while the stable server is idle.
8. **`HSA_OVERRIDE_GFX_VERSION` is not set.** The MI50 reports gfx906
   natively, and Ollama warns when the override is present. If ollama-mi50
   sets it, record that as a difference.
9. **Licensing.** Upstream licenses (Ollama MIT, llama.cpp MIT, ROCm
   components) still apply to the image. Review them before you publish it.
