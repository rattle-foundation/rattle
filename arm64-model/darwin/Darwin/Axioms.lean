-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import Lean
import Darwin.Signature
import Darwin.Rows
import Darwin.Call
import Darwin.Checks
import Darwin.Read
import Darwin.Write.Wide
import Darwin.Exit
import Darwin.Startup
import Darwin.StackGuard
import Darwin.StackArguments
import Darwin.FileSum
import Darwin.Interrupted
import Darwin.CheckedRetry
import Darwin.EntryPath
import Darwin.EntryLayout
import Darwin.EntryStores
import Darwin.EntrySearch
import Darwin.StartupSearch
import Darwin.ReadSearch
import Darwin.InlineRead
import Darwin.ShortRead
import Darwin.InlineAdd
import Darwin.ReadAdd
import Darwin.ReadWrite
import Darwin.Reload
import Darwin.WriteSearch
import Darwin.PositiveWrites
import Darwin.ThroughMain
import Darwin.Selected
import Darwin.Acknowledged
import Darwin.Commands
import Darwin.FileResult
import Darwin.FileOperands
import Darwin.FileKernel
import Darwin.FileLookup
import Darwin.FileRelay
import Darwin.TinyReturn
import Darwin.TinyImage
import Darwin.TinyClaim
import Darwin.FixtureImports
import Darwin.FixtureCalls
import Darwin.WriteCost
import Darwin.Placement
import Darwin.Write.Examples
import Darwin.Write.Install

/-! Build-failing axiom and layering check over its imported closure, modeled on
`win-model/win-user/lean/WinUser/Axioms.lean`.

1. Scans non-internal-detail `Darwin.*` theorems, definitions, opaques, and axioms in the imported
   environment (`Darwin.Signature`, `Darwin.Rows`, `Darwin.Call`, `Darwin.Checks`, `Darwin.Read`, `Darwin.Exit`, `Darwin.Startup`, `Darwin.FileSum`, `Darwin.EntryPath`, `Darwin.StartupSearch`, `Darwin.ReadSearch`, `Darwin.InlineRead`, `Darwin.InlineAdd`, `Darwin.ReadAdd`, `Darwin.ReadWrite`, `Darwin.Reload`,
   `Darwin.WriteSearch`, `Darwin.PositiveWrites`, `Darwin.ThroughMain`, `Darwin.Selected`, `Darwin.Acknowledged`, `Darwin.FileReport`, `Darwin.FileResult`, `Darwin.FileKernel`, `Darwin.FileDigits`, `Darwin.FileLookup`, `Darwin.FileRelay`,
   `Darwin.Commands`, `Darwin.Placement`, `Darwin.Write.*`) and fails
   `lake build` if any is an `axiom` or rests on an axiom outside Lean's core three (`propext`,
   `Classical.choice`, `Quot.sound`) — catching `sorry` and `native_decide` in those declarations
   and in whatever they depend on. A declaration that is `private`, or whose name is not under
   `Darwin`, is not scanned itself: a `sorry` in it is caught only when a scanned declaration
   depends on it.
2. Checks the import lists of loaded `A64.*` modules in the imported environment and fails
   `lake build` if any imports a `Darwin.*` module.

Coverage obligation: a separately built module outside `Darwin/Axioms.lean`'s import closure
escapes inspection, so every new module added under `Darwin` must be imported here. -/

open Lean Elab Command in
run_cmd do
  let env ← getEnv
  let allowed : List Name := [``propext, ``Classical.choice, ``Quot.sound]
  let names := env.constants.fold (init := #[]) fun acc n ci =>
    if (`Darwin).isPrefixOf n && !n.isInternalDetail then
      match ci with
      | .thmInfo _ => acc.push n
      | .defnInfo _ => acc.push n
      | .opaqueInfo _ => acc.push n
      | .axiomInfo _ => acc.push n
      | _ => acc
    else acc
  for n in names.qsort Name.lt do
    if let some (.axiomInfo _) := env.find? n then
      throwError "Darwin declares an axiom: {n}"
    for used in ← liftCoreM (collectAxioms n) do
      unless allowed.contains used do
        throwError "{n} uses disallowed axiom {used}"
  -- Verify one-way import boundary: no A64.* module may import any Darwin.* module.
  let modNames := env.header.moduleNames
  for idx in [:modNames.size] do
    let m := modNames[idx]!
    if (`A64).isPrefixOf m then
      if let some mdata := env.header.moduleData[idx]? then
        for imp in mdata.imports do
          if (`Darwin).isPrefixOf imp.module then
            throwError "A64 module {m} must not import Darwin module {imp.module}"
