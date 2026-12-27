# Patches

No patch is applied blindly in r1. The exact v0.40.21 source is checked out by SHA.
If HIP compiling or inference fails at a known gfx906 operation, capture the exact
upstream source location, record the model and error, add a normal unified diff
here, verify that `git apply --check` passes, and record a regression test.

The gfx906 SOLVE_TRI workaround described for older v0.18.2/ROCm 7.1 builds
must NOT be assumed necessary or safe for Ollama v0.40.21/ROCm 7.2.1.
