;; Copyright 2026 Open Rattle contributors
;; SPDX-License-Identifier: Apache-2.0

;; As in e2e.mjs, fill the slice that reserve gives us and pass it back to sum.
(module instance $app $program)
(register "app" $app)
(module
  (import "app" "memory" (memory i64 0))
  (import "app" "reserve" (func $reserve (param i64) (result i64)))
  (import "app" "sum" (func $sum (param i64 i64) (result i64)))
  (func (export "fill and sum") (param $count i64) (result i64 i64) (local $at i64) (local $i i64)
    (local.set $at (call $reserve (local.get $count)))
    (if (i32.and (i32.wrap_i64 (local.get $at)) (i32.const 3)) (then unreachable))
    (loop $fill
      (i32.store (i64.add (local.get $at) (i64.mul (local.get $i) (i64.const 4))) (i32.wrap_i64 (local.get $i)))
      (local.set $i (i64.add (local.get $i) (i64.const 1)))
      (br_if $fill (i64.lt_u (local.get $i) (local.get $count))))
    (call $sum (local.get $at) (local.get $count))
    (i32.store (local.get $at) (i32.const -1))
    (call $sum (local.get $at) (local.get $count))))
(assert_return (invoke $app "add" (i32.const 2) (i32.const 3)) (i32.const 5))
(assert_return (invoke "fill and sum" (i64.const 100000)) (i64.const 4999950000) (i64.const 9294917295))
