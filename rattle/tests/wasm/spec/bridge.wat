;; Copyright 2026 Open Rattle contributors
;; SPDX-License-Identifier: Apache-2.0

;; JavaScript cannot pass or receive a v128. It puts the function in slot 0 of the table
;; and its arguments at 0, 16 and 32 in memory. The result replaces the first argument.
(module
  (table (export "functions") 1 funcref)
  (memory (export "memory") 1)

  ;; A signaling NaN can be quieted by a round trip through a JS Number. Return the bits of each load instead.
  (func (export "f32") (param i64) (result i32)
    (i32.reinterpret_f32 (call_indirect (param i64) (result f32) (local.get 0) (i32.const 0))))
  (func (export "f64") (param i64) (result i64)
    (i64.reinterpret_f64 (call_indirect (param i64) (result f64) (local.get 0) (i32.const 0))))

  (func (export "1")
    (v128.store (i32.const 0)
      (call_indirect (param v128) (result v128)
        (v128.load (i32.const 0)) (i32.const 0))))
  (func (export "2")
    (v128.store (i32.const 0)
      (call_indirect (param v128 v128) (result v128)
        (v128.load (i32.const 0)) (v128.load (i32.const 16)) (i32.const 0))))
  (func (export "3")
    (v128.store (i32.const 0)
      (call_indirect (param v128 v128 v128) (result v128)
        (v128.load (i32.const 0)) (v128.load (i32.const 16)) (v128.load (i32.const 32)) (i32.const 0))))
)
