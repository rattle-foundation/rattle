# gpu

**`cargo rattle` does not build this crate yet** (build it with `rustc`): it loads the CUDA driver at run time (`GetProcAddress`), which the compiler does not let a program import on Windows.

Runs kernels on NVIDIA GPUs through the CUDA driver: it loads a module of PTX, allocates the device's memory, copies to and from it, and launches kernels, at once or on a stream that events time. It loads `nvcuda.dll` or `libcuda.so.1` when a program asks for a GPU, so a program that has it starts on a machine with no driver. Only `Gpu::blas` needs the CUDA toolkit. Tracked in [#41](https://github.com/rattle-foundation/rattle/issues/41).

`Gpu::blas` loads cuBLAS of CUDA 12 or 13, which comes with the CUDA toolkit: `sgemm`, `gemm_tf32` and `gemm_f16_f32` multiply row-major matrices, `sdot` and `saxpy` take vectors, and each call waits for the GPU. On Windows only the toolkit that `CUDA_PATH` names is searched, never the current folder or `PATH`. On a machine without cuBLAS it returns `Error::NoCublas`.

**Nothing here is proved.** It trusts the driver, cuBLAS, the GPU and the declarations of `src/driver.rs` and `src/cublas.rs`. On Linux `libcuda.so.1` and `libcublas.so` are found by name, as by every CUDA program, so whoever sets `LD_LIBRARY_PATH` for the process chooses the library. A launch is `unsafe`: the number and types of a kernel's arguments are checked against its PTX, and nothing checks what the kernel does with them.

The PTX may come from [`emit_ptx`](../../rattle/docs/REFERENCE.md), which writes it from Rattle, or be written by hand. `gpu FILE.ptx` runs the kernel `vector_add` of a module and compares each sum with the host's.

## Tests

The tests that launch kernels need a GPU. Where there is none, as on CI, they say so and launch nothing, so CI checks that this builds and refuses cleanly, not that kernels run. They were run on one machine: Windows 11 with an RTX 5070, and cuBLAS of CUDA 13.3. No one has run them on Linux, or with CUDA 12.

The products are compared with sums in `f64`, on numbers that neither TF32 nor binary16 holds. The bound is worked out, not chosen: 2^-24 for each step in `f32`, and for `gemm_tf32` and `gemm_f16_f32` also 2^-11 for each of the two numbers of a term, about 1e-3 of the sum of the terms' sizes. On that machine `sgemm` was off by at most 7e-8 of that sum, and the other two by at most 1.9e-4.
