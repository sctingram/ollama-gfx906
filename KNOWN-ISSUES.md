# Known issues and open gates (r1)

1. **Not yet built or GPU-tested.** The audit environment has no Docker, no
   MI50 and no direct network access to GitHub or Docker Hub. The offline
   checks (`bash scripts/check.sh`) pass; the first image build and every GPU
   gate still have to run on the Docker host.
2. **Image digests and tool checksums are unresolved.** `versions.lock`
   carries checked source commits, but the three image digests and the
   CMake/Ninja SHA-256 values are filled by `scripts/resolve-locks.sh` on the
   host. `build.sh` refuses to run until they are set.
3. **Untested build assumptions:**
   - That `docker.io/ollama/ollama:0.40.21` keeps `/usr/bin/ollama` and the
     CPU payload under `/usr/lib/ollama` (same as upstream's Dockerfile).
   - That `rocm/dev-almalinux-8:7.2.1-complete` ships rocBLAS Tensile files
     for gfx906. Evidence: rocBLAS 7.2.1 lists `gfx906:xnack-` in its default
     targets, and upstream's Dockerfile deletes `*gfx90[06]*` from that same
     image. The build fails if none are found.
   - That `roc-obj-ls` can list the code objects in `libggml-hip.so`. If it
     can't, the build prints a warning and skips that check.
4. **gfx906 Tensile file count may not be 156.** The ollama-mi50 reference
   reports 156. Static validation prints a NOTE when the count differs, and
   the build does not fail on it. Compare against the reference before you
   treat the two as equivalent.
5. **The remaining dependencies are not fully pinned.** `dnf` and `apt`
   packages are unpinned, so a matching lock gives you a repeatable recipe,
   not bit-identical output. Each build records `results/payload-*.sha256`
   and `results/image-inspect-*.json`, so two builds can be compared.
6. **Source-built rocBLAS has been dropped from r1.** For equivalence, r1
   uses the ROCm 7.2.1 rocBLAS (ABI 5) and its gfx906 Tensile files exactly
   as AMD ships them. A rocBLAS/Tensile source build is a later optimisation
   and is only worth trying once r1 matches the reference. The earlier
   scripts are still in git history.
7. **The GPU is shared.** The test server is isolated from ollama-mi50 by
   name, port, volume and configuration, but both use the same 32 GB of
   VRAM. Only test while the stable server is idle.
8. **`HSA_OVERRIDE_GFX_VERSION` is not set.** The MI50 reports gfx906
   natively, and Ollama warns when the override is present. If ollama-mi50
   sets it, record that as a difference.
9. **Licensing.** Upstream licenses (Ollama MIT, llama.cpp MIT, ROCm
   components) still apply to the image. Review them before you publish it.
