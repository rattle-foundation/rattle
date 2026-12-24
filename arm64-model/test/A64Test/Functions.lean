-- SPDX-License-Identifier: Apache-2.0
import A64

/-! Integer functions for the whole-function processor comparison (#31, #136).
A program transforms x using y. At a call, the rest is a separate function.
The caller adds y to its result after it returns.
There is a real frame and a real return site at each level. -/
namespace A64Test.Functions
open A64

inductive Op where
  | add | sub | xor | fold | scale | mix | call
  deriving Repr, DecidableEq

/-- Arithmetic wraps modulo 2^64. This definition does not use the processor model. -/
def applyOp (x y : Word) : Op → Word
  | .add => x + y
  | .sub => x - y
  | .xor => x ^^^ y
  | .fold => x ^^^ (x <<< 13)
  | .scale => x + (x <<< 2)
  | .mix => x - (y <<< 7)
  | .call => x

def eval (ops : List Op) (x y : Word) : Word :=
  match ops with
  | [] => x
  | op :: tail =>
    let result := eval tail (applyOp x y op) y
    if op = .call then result + y else result

/-- A call records FP and LR below SP, sets FP, and branches past its
addition and epilogue to the callee immediately following it. Every function ends in RET. -/
def lower : Op → List Instr
  | .add => [.addReg 0 0 1 0]
  | .sub => [.subReg 0 0 1 0]
  | .xor => [.eorReg 0 0 1 0]
  | .fold => [.eorReg 0 0 0 13]
  | .scale => [.addReg 0 0 0 2]
  | .mix => [.subReg 0 0 1 7]
  | .call => [.stp 29 30 31 3 126, .addImm 29 31 0, .bl 4,
              .addReg 0 0 1 0, .ldp 29 30 31 1 2, .ret 30]

def emit (ops : List Op) : List (BitVec 32) :=
  ((ops.flatMap lower) ++ [Instr.ret 30]).map encode

def stackBytes (ops : List Op) : Nat := 16 * ops.count .call

/-- Install the word array read from the executable at its load address. -/
def imageAt (pc : Nat) (words : Array (BitVec 32)) (a : Nat) : Option (BitVec 32) :=
  if a < pc || a % 4 != 0 then none else words[(a - pc) / 4]?

/-- A finite budget. In this language each word is visited exactly once,
though not in address order. -/
def run : Nat → State → Option State
  | 0, s => some s
  | n+1, s => step s >>= run n

end A64Test.Functions
