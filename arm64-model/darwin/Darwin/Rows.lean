-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import Darwin.Signature

/-! Table of macOS Apple silicon `libSystem.B.dylib` rows.

Mirrors `x86-model/x86-user/lean/X86User/Linux/External/Rows.lean` (`transfers`, line 29 for
`write`). This first library-contract cut contains the rows for `write` and `read`. Additional
rows (`close`, `openat`, `__exit`) follow one row at a time with the `Param` cases and
`Call.lean` clauses they require. -/

namespace Darwin
namespace Rows

/-- `ssize_t write(int fildes, const void *buf, size_t nbyte)` via `libSystem.B.dylib` symbol
`_write`.

See `CLAIM.md` for the full trusted claim (signals such as `SIGPIPE`, cancellation, partial
writes, `EINTR`, `lib`-private memory, and the `space` / `StackWindowNoWrap` assumption). -/
def write : Signature :=
  { symbol := "_write"
    mirName := "write"
    width := .long
    params := [.fd, .inCounted 2, .long] }

/-- Returning Darwin read, with destination in X1 and capacity in X2. -/
def read : Signature :=
  { symbol := "_read"
    mirName := "read"
    width := .long
    params := [.fd, .outReceived 2, .long] }

/-- Current table of modeled Darwin `libSystem` rows. -/
def rows : List Signature := [write, read]

/-- Look up a row by its existing Rattle MIR name (as in `linux_calls`). -/
def findByMirName (name : String) : Option Signature :=
  rows.find? (fun r => r.mirName == name)

/-- Look up a row by its Mach-O `libSystem.B.dylib` symbol name. -/
def findBySymbol (sym : String) : Option Signature :=
  rows.find? (fun r => r.symbol == sym)

end Rows
end Darwin
