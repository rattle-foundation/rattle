# WebAssembly engine tests

These test the engines, not Rattle. The files in [files.sha256](files.sha256) come from the WebAssembly spec contributors' [test/core](https://github.com/WebAssembly/spec/tree/9d36019973201a19f9c9ebb0f10828b2fe2374aa/test/core) at `wg-3.0` (commit `9d36019973201a19f9c9ebb0f10828b2fe2374aa`), under [Apache-2.0](https://github.com/WebAssembly/spec/blob/9d36019973201a19f9c9ebb0f10828b2fe2374aa/test/LICENSE). We keep the checksums here, not the files.

| File | Why |
|---|---|
| `memory64/address64.wast` | Loads with 64-bit addresses, alignment hints and offsets that can take an address past 32 bits. |
| `memory64/memory_grow64.wast` | The allocator needs `memory.size`, `memory.grow` and zeroed new pages. |
| `memory64/memory_trap64.wast` | Loads and stores at the end of memory and near the limit of a 64-bit address must not wrap. |
| `memory64/bulk64.wast` | Bulk operations on 64-bit memory, including overlapping `memory.copy` and zero-length `memory.fill`. |
| `simd/simd_i8x16_arith.wast` | Adding and subtracting bytes must not carry or borrow across lanes. |
| `simd/simd_i16x8_arith.wast` | Arithmetic on eight 16-bit lanes, including products that overflow a lane. |
| `simd/simd_i32x4_arith.wast` | The backend also emits vector adds, subtracts and multiplies on four 32-bit lanes. |

`bash run.sh SPEC` takes a directory with the checked files at the paths above. It downloads nothing. Wasmtime runs each script with `wast`. For Node, `wasm-tools json-from-wast` supplies the commands and modules; [bridge.wat](bridge.wat) passes the vectors that JavaScript cannot and returns floating-point loads as integer bits so that even a signaling NaN crosses intact. The runner only handles the directives used here and fails on others.
