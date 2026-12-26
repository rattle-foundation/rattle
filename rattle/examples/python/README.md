# Calling Rattle from Python with NumPy and PEP 427 wheels

This example builds a CPython stable ABI (`abi3`, Python 3.11+) extension
module (`rattle_py`) around a Rattle kernel and packages it as a PEP 427
`.whl` archive using only the Python standard library.

## Boundary guarantees

Following [`rfcs/0000-python-interop.md`](../../../rfcs/0000-python-interop.md):

- The exported kernel functions (`rattle_dot_f32`, `rattle_squared_relu_into`,
  `rattle_scale_f32_inplace`) are total at the C boundary and report length
  mismatches and null pointers via return codes rather than panicking.
- `ext/rattle_pyext.c` acquires PEP 3118 buffer views for the call duration,
  checks `float32` itemsize and native format (`f`, `@f`, `=f`, and explicit
  native endianness `<f`/`>f`, raising `TypeError` otherwise), maps
  `BufferError` from `PyObject_GetBuffer` (non-contiguous, read-only, or
  strided buffers such as `bytes` and `memoryview`) to `ValueError`, checks
  4-byte alignment (`ValueError`), rejects overlapping mutable buffers
  (`ValueError`), and saves/restores the floating-point environment around
  each call (`FE_DFL_ENV`). The GIL is held for the entire call.
- On Linux, `build_wheel.py` links with `-Wl,-z,nodelete` (RFC H8) and writes
  deterministic zip entries (fixed `date_time` or `SOURCE_DATE_EPOCH`, mode
  `0644`).
- Assumptions H1 to H8 from `rfcs/0000-python-interop.md` still apply: the
  binding, CPython, NumPy buffer export, and C compiler are trusted, and this
  example is unproved (`proved = False`, level A1).

## Build and test

Requires `rustc`, a C compiler (`gcc`, `cc`, or `clang`), Python 3.11+ with
development headers, `pip`, and NumPy.

```sh
rustc --edition 2024 --test -D warnings rattle/examples/python/src/kernel.rs -o /tmp/python_kernel_tests
/tmp/python_kernel_tests
python rattle/examples/python/test_wheel.py -v
```

`test_wheel.py` builds `rattle_py-0.1.0-cp311-abi3-<platform>.whl`, checks
every SHA-256 digest in `.dist-info/RECORD`, installs it with `pip install
--no-deps --no-index --target`, and runs `test_numpy.py` in a fresh Python
subprocess importing from the installed wheel.

To package a kernel library already built by Rattle via Bazel, pass
`--library`. Bazel runs in the `rattle` folder, so its `bazel-bin` is there too:

```sh
(cd rattle && bazel build //examples/python:shared)
python rattle/examples/python/build_wheel.py --library rattle/bazel-bin/examples/python/shared --out-dir dist
```
