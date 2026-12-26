;; Copyright 2026 Open Rattle contributors
;; SPDX-License-Identifier: Apache-2.0

;; imports.wasm needs host_sum to start, but host_sum needs the memory the instance makes. Call through a table
;; whose entry we set once we have the memory, as imports.mjs sets its `memory` after instantiation.
(module $host
  (table (export "callbacks") 1 funcref)
  (func (export "host_double") (param i32) (result i32)
    (i32.mul (local.get 0) (i32.const 2)))
  (func (export "host_sum") (param i64 i64) (result i64)
    (call_indirect (param i64 i64) (result i64) (local.get 0) (local.get 1) (i32.const 0))))
(register "env" $host)
(module instance $app $program)
(register "app" $app)
(module
  (import "env" "callbacks" (table 1 funcref))
  (import "app" "memory" (memory i64 0))
  (elem (i32.const 0) $sum)
  (func $sum (param $at i64) (param $count i64) (result i64) (local $sum i64)
    (if (i32.and (i32.wrap_i64 (local.get $at)) (i32.const 3)) (then unreachable))
    (if (i64.ne (local.get $count) (i64.const 3)) (then unreachable))
    (block $done
      (loop $each
        (br_if $done (i64.eqz (local.get $count)))
        (local.set $sum (i64.add (local.get $sum) (i64.load32_u (local.get $at))))
        (local.set $at (i64.add (local.get $at) (i64.const 4)))
        (local.set $count (i64.sub (local.get $count) (i64.const 1)))
        (br $each)))
    (local.get $sum)))
(assert_return (invoke $app "doubled_and_one" (i32.const 20)) (i32.const 41))
(assert_return (invoke $app "summed_by_the_host") (i64.const 15))
