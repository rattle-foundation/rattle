-- SPDX-License-Identifier: Apache-2.0
import Darwin.EntryPath

open A64 Darwin.EntryPath
namespace Darwin.EntryLayout

/-! For the fixed command positions used by these examples, check agreement between
the file, the three instructions that form X14 and the table found at main.
This assumes a loaded image at the preferred base. No loader is modeled. -/

/-- Little-endian field. Every use in layout fits below entry + 584. -/
def field (b : ByteArray) (p n : Nat) : Nat :=
  (List.range n).foldr (fun i v => (b[p+i]?.getD 0).toNat + 256*v) 0

/-- __DATA file offset plus file size is the start of zero-filled storage.
The settings (4208 bytes) and ignored signal action (32) precede the table. -/
def bounds (b : ByteArray) := field b 0x128 8 + field b 0x130 8 + 4208 + 32

/-- Check the ARM64 header fields, __DATA and __LINKEDIT positions, LC_MAIN,
then MOVZ X14, MOVK X14 and ADD X14, X27, X14 at the selected entry. -/
def layout (img : Image) (b : ByteArray) : Bool :=
  let e := (offset img).toNat
  let t := bounds b
  decide (e+584 ≤ b.size ∧ field b 0 4 = 0xfeedfacf ∧ field b 4 4 = 0x100000c ∧
    field b 0x100 4 = 25 ∧ field b 0x104 4 = 152 ∧ field b 0x108 16 = 0x415441445f5f ∧
    field b 0x198 4 = 25 ∧ field b 0x19c 4 = 72 ∧ field b 0x1a0 16 = 0x544944454b4e494c5f5f ∧
    field b 0x118 8 = Darwin.Stream.base + field b 0x128 8 ∧
    field b 0x118 8 + field b 0x120 8 ≤ 2^64 ∧
    field b 0x130 8 + 4240 + 48 ≤ field b 0x120 8 ∧
    field b 0x128 8 + field b 0x130 8 = field b 0x1c0 8 ∧
    field b 0x1c0 8 ≤ b.size ∧ field b 0x2b8 4 = 0x80000028 ∧ field b 0x2bc 4 = 24 ∧ field b 0x2c0 8 = e ∧
    t < 2^32 ∧ field b (e+0x128) 4 = 0xd280000e + 32*(t%65536) ∧
    field b (e+0x12c) 4 = 0xf2a0000e + 32*(t/65536) ∧ field b (e+0x130) 4 = 0x8b0e036e)

def layoutReplay (img : Image) (b : ByteArray) :=
  if layout img b then replayAt (bounds b) img b else none

theorem checked_sound {img : Image} {b : ByteArray} {t : State} (h : layoutReplay img b = some t) :
    layout img b = true ∧ TraceAt (bounds b) img (input b img) t ∧
    ∀ i, i < 4 → b[(destination img).toNat + i]? =
      some (BitVec.extractLsb' (8*i) 8 (firstWord img)).toNat.toUInt8 := by
  unfold layoutReplay at h
  split at h
  · exact ⟨by assumption, replayAt_sound h⟩
  · contradiction

def immediate (b : ByteArray) (p : Nat) : Nat := field b p 4 / 32 % 65536

/-- The two immediates give the offset of the observed six words. Their span
fits inside the declared zero-fill region without wrapping. -/
theorem bounds_agree {img : Image} {b : ByteArray} {t : State}
    (h : layoutReplay img b = some t) :
    let e := (offset img).toNat
    let a := Darwin.Stream.base + bounds b
    field b 0x118 8 + field b 0x130 8 ≤ a ∧
    a + 48 ≤ field b 0x118 8 + field b 0x120 8 ∧
    a + 48 ≤ 2^64 ∧
    bounds b = immediate b (e+0x128) + 65536 * immediate b (e+0x12c) ∧
    hasBytes t a (expected.flatMap bytes) := by
  have ⟨ok, tr, _⟩ := checked_sound h
  obtain ⟨_,m,sig,_,_,_,_,_,_,ht,_⟩ := tr
  have valid := of_decide_eq_true (show decide _ = true from ok)
  dsimp only [immediate]
  refine ⟨?_, ?_, ?_, ?_, ht⟩
  · unfold bounds
    omega
  · unfold bounds
    omega
  · unfold bounds
    omega
  · omega

end Darwin.EntryLayout
