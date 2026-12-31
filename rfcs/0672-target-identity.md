- Start date: 2026-12-26
- RFC PR: [#672](https://github.com/rattle-foundation/rattle/pull/672)
- Tracking issue: [#661](https://github.com/rattle-foundation/rattle/issues/661)

# Summary

**Should every backend report which program it checked for which target, the last step covered by proof and the first step still assumed?** If no proof applies, say so explicitly.

Reserve “proved executable” or “proved module” for a claim that reaches the identified output bytes under stated assumptions.

[Anthropic’s original Rattle team](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md#L8-L14) set out to make fast systems programs practical to verify all the way to the bytes running on a processor, with explicit environmental assumptions and a small trusted base. This RFC asks how to carry that ambition beyond x86-64 Linux.

Can we make each additional backend substantially cheaper to verify while preserving that guarantee? I propose proving a common part of the compiler once, parameterized by the target facts it actually uses. Each backend must then connect its own output and runtime to an instance of that theorem.

Appendix A sketches how one WebAssembly export could test this proposal. Accepting the reporting rule does not commit the project to that pilot or change what [#558](https://github.com/rattle-foundation/rattle/pull/558) needs to merge.

# Motivation

A user asks for one target. That request alone does not say which source was selected, which model was used to check it or how far the proof reaches. Which contract can the user rely on when running the file? [Alex asked for a common answer](https://github.com/rattle-foundation/rattle/issues/192#issuecomment-8094566180) across the target proposals.

**Today** Rattle proves contracts about its [mid-level intermediate representation (MIR)](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/logic/semantics/README.md#L3-L17). The [platform guide](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/docs/platforms.md#L5-L18) distinguishes running the tools (A0), proving through MIR (A1), proving output under stated host-call assumptions (A2) and proving output against processor and kernel models (A3). A target's goal or CI tier cannot tell us which of those a particular build achieved. The [threat model](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/docs/THREAT_MODEL.md#L7-L29) says what a verified build assumes.

## Continuing the design of Anthropic’s Rattle

The original compiler gives us a precise starting point. Anthropic’s team [gave MIR a formal meaning](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md#L38-L40), expressed contracts in AnTT and trusted the frontend to translate source into MIR. The [three native code generators](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/README.md#L3-L12) could use different algorithms and still produce functions for one executable. They shared an ABI, a linker and a theorem.

### Two obligations worth carrying forward

Read the two fields of the original [`IsBuiltFrom` specification](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/specs/Program.antt#L73-L88) together.

1. **Preserve the user’s claim.** The `meets` field takes a verified claim about the MIR program and carries it to the file made from the emitted bytes. The original statement names x86-64, Linux calls and the Linux loader.
2. **Constrain the implementation’s behavior.** For a closed program, `is_compiled` supplies the compilation relation. For fault-free MIR this constrains the executable to allowed behaviors under the model. A weak user contract could leave observable effects unspecified, so preserving that contract alone would lose part of the original guarantee.

Our proposal generalizes this pair of obligations across platforms. For a Web library, identify the checked export, define what invoking it means and connect its contract and allowed behaviors to the decoded module. The engine and imports remain explicit assumptions. Reaching the physical processor would require a further argument about the engine and its platform.

### Why WebAssembly is a natural experiment

[Anthropic’s research notes](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/RELATED_WORK.md#L69-L79) credit Haas and colleagues for structured control, MiniRust for target parameters and provenance, Xia and colleagues for open calls, and Chappe and colleagues for nondeterministic choice. These ideas shape the loop, memory and interaction arguments below. At Open Rattle, noler-projects developed the WebAssembly backend that Alex brought into Foundation’s [#558](https://github.com/rattle-foundation/rattle/pull/558). That implementation gives us a concrete way to test these ideas. The proposed cross-platform theorem is our extension.

# Guide-level explanation

Suppose you prove a library on Linux and then build it for Windows. The two builds may select different implementations of the same function. Show which body each target selected and which proof, if any, covers it. A successful Windows build alone cannot extend the Linux proof to the Windows executable.

Even identical files can select different functions through `cfg` in a [Rust-dialect file](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/resolve/src/collect/options.rt#L106-L113). Show the relevant configuration and source locations when known. If a second selection fails, report “comparison incomplete” with the error. Preserve the original verdict for the program checked.

### Which selection did we check?

Fix a source snapshot S, including dependencies, and a phase request q. Resolve q to the effective source target, configuration and language edition. Write Sel(S,q) for the declared modules after configuration, their resolved definitions and bodies, and the interfaces those bodies use. Keep the chain from those definitions to checked MIR. Two functions with the same display name can belong to different modules. The same definition can keep its name while its body changes.

    Warm(S,q,history) restricted to selection = Sel(S,q)
    Fresh(S,q)        restricted to selection = Sel(S,q)

This is a proposed equivalence for every admissible cache history. Compare resolved identities up to consistent renaming of internal IDs. Check bodies and interface contents too. Compare diagnostics when resolution fails. A failure cannot stand in for a successful empty selection.

[Build Systems à la Carte](https://www.microsoft.com/en-us/research/publication/build-systems-la-carte/) motivates comparison with a clean result. Apply the same discipline independently to proof coverage. Equal selections can still have different layouts, call models, proof options or output artifacts. Record the requested and effective target for each phase, even when a default supplied one of them.

# Reference-level explanation

## 1. What must a backend establish, and what should the user see?

Let M be the checked, fault-free MIR program with its semantic parameters. Let E be the exact output. State the relation between valid inputs, environments and entry states. Specify which runtime steps are internal, how target events map to MIR requests and replies, and which exceptional outcomes the theorem allows. For every related initial state, require the following direction of refinement.

**Every observable behavior of E must be allowed by M under that mapping and the stated exceptions.**

A backend may establish this by a general compiler theorem applied to this build or by a sound validator checking this translation. In either case the result must cover the actual bytes, including the effects of relocation, linking, loading and runtime entry within the claimed boundary. Withhold the output claim if a difference between the source model and output ABI lacks a justified conversion.

The behavior rule is shorthand. [Foundation's RunsAs](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/backend/refinement/linux/specs/Executable.antt#L320-L344) requires defined execution and invariants such as memory rights. Every reachable snapshot needs an explanation, including on killed or unfair runs. For each fair, never-killed run, one allowed behavior must explain the whole run. Matching each finite observation to a different execution cannot discharge the latter obligation. Preserve observable order, replies, termination and deadlock under the applicable fairness assumptions.

The [existing x86-64 Linux refinement](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/backend/refinement/README.md#L3-L24) excludes foreign code and permits specified runtime calls and resource failures. Even immediate stack overflow can satisfy it. Useful completion needs a separate progress argument. No bound on time, side channels or external effects of system calls follows. Other targets must state their analogues and disclose weaker guarantees.

For a covered build say “Proved executable E for x86_64-linux from M under the x86-64 and Linux models” and link its assumptions and exceptions. For a future A2 module say “Proved module E for T assuming the listed host calls” and name the model. For a checked intermediate step name both endpoints. If no proof ran say “Built E for T without proof”. If evidence cannot be matched say “Coverage unknown”. Tests, unsupported cases and inconclusive checks cannot promote a claim.

### A contract quantified over environments

Here is a proposed mathematical interface. T fixes the MIR layout, operations, arithmetic rules and platform call table. B fixes the output ABI, decoder, loader or module instantiation rules, runtime and execution model. H ranges over host strategies permitted by a stated contract C. A strategy may choose its next reply from the interaction so far. Let h(H) be its source interpretation.

For each valid input a and every H satisfying C, relate target state e to source state m by Entry(a,H,e,m). Require that the bytes decode and link as specified. Establish an admissible launch for each promised case, and cover **every** allowed successful launch with a related entry. Account separately for permitted launch failures. An empty entry relation would make the implication below vacuous.

    For all a, H, e, m satisfying these premises
      E is defined and safe at every reachable snapshot
      π(Beh_B(E,e,H)) ⊆ Beh_T(M,m,h(H)) ∪ Exc(a,H)

Beh here collects observations of whole fair, never-killed runs, including how they end or continue. The safety line also covers prefixes outside that class. Supply a source explanation of each reachable snapshot and preserve memory rights. The map π interprets requests, replies and outcomes. It may erase only justified internal events. Exc lists specified exceptional observations with their allowed prefixes and causes. It cannot absorb arbitrary traps or a wrong result.

If a source proof establishes property P for every allowed behavior, set inclusion gives P for every mapped nonexceptional output behavior. To claim P unconditionally, prove P also on the permitted exceptions or show they cannot arise under the advertised preconditions. This is where an adequate stack bound changes what a user can conclude.

### What can the caller observe?

The original [MIR semantics](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/logic/semantics/README.md#L7-L19) interprets a function as a tree. Operations and calls can occur before any return. A call can be described without inlining its callee. The platform specifies memory effects and possible replies. Faults must be ruled out, while a defined abort has an observable reason.

A useful mathematical sketch, drawing on Interaction Trees and Choice Trees, is

    t ::= Return(v) | Abort(reason) | Silent(t)
        | Request(op, k) | Choose({t_i})

Here k maps each admissible reply to the rest of the computation. This notation omits faults for the fault-free fragment. It describes one thread. Keep request and reply as distinct events when interpreting the tree in a machine, so other operations can occur between them.

To match a target request, find a source request with related arguments and memory effects. For every reply the admitted host can give, relate the resulting continuations under the updated memory relation. A compiler can resolve an internal choice if each resulting behavior remains allowed. It cannot pick a convenient host answer to justify its output after the fact.

Consider a stream that supplies 7, 0, 9. A function stops at zero and returns the count of preceding items.

    Source      read → 7    read → 0                return 1
    Candidate   read → 7    read → 0    read → 9    return 1

The next caller can distinguish these programs. It should receive 9. Hiding the third read in π would destroy the contract. With an empty stream after zero the extra read could even block. This is why the observation relation must precede any decision about which steps to hide.

## 2. Which proofs can be shared?

Reuse a theorem when its quantified parameters include the new instance and all its premises hold. A function proof can range over the targets its crate permits. A different selected body still needs coverage. A proof that depends on a concrete field offset must be instantiated again or reproved if the layout changes. [MIR target parameters](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/logic/semantics/README.md#L7-L16) include layout, atomics, page size and available operations. Preserve [edition and dependency limits](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/resolve/src/collect/options.rt#L49-L55). A support declaration alone proves no translation.

### Why start with WebAssembly?

The [original Anthropic Rattle design](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md#L7-L15) aimed for fast compilation, efficient binaries and verification down to bytes with explicit assumptions. The [quick, baseline and optimizing generators](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/README.md#L3-L22) could mix functions under one native ABI, linker and theorem. In [O3’s proof interface](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/common/interface/README.md#L3-L26), lowering relates MIR to an optimizer representation called Mid. Emission relates a later representation, Low, to bytes. The intermediate steps must compose. That interface describes a direct call on x86-64-v3.

There is also a direct intellectual connection. The [original authors](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/RELATED_WORK.md#L69-L79) credit [Haas and colleagues](https://research.google/pubs/bringing-the-web-up-to-speed-with-webassembly/) for blocks, loops and exits by depth. [MIR gives these constructs a meaning](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/logic/semantics/denotation/src/Denotation.antt#L224-L247). After optimization the Web writer still has to reconstruct nesting from a graph.

The original [optimizer](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/optimizing/passes/src/lib.rt#L136-L186) expanded a graph before selecting x86 instructions. In Open Rattle’s optimizer, noler-projects [exposed that boundary](https://github.com/openrattleorg/rattle/blob/4993202e41f0c69c3ddfa076f9ba520c78db24dc/rattle/compiler/backend/codegen/optimizing/passes/src/lib.rt#L166) and made vector capabilities an input. They also added [target selection](https://github.com/openrattleorg/rattle/blob/4ab753962ffc8221fe54b6ae4d66adc0fe6a8e9e/rattle/compiler/cli/src/arguments.rt#L181) and [a single-thread allocator](https://github.com/openrattleorg/rattle/blob/cdad4824a6db66ddb3a8530ddb17762af852a6a3/fork-changes/one-thread-allocator.yaml). Alex’s [Foundation draft](https://github.com/rattle-foundation/rattle/pull/558/commits) preserves those contributions.

In [#558’s compiler](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/wasm/src/compile.rt#L39-L101), `to_mid::lower` and [`expand`](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/codegen/optimizing/passes/src/lib.rt#L145-L192) precede `mid_wasm::write`. The writer consumes graph, dominance and liveness information. The route also uses signature and callee helpers from `x64_backend`. Establish which assumptions those helpers introduce before reusing a proof.

### Why the original proof can be split here

The original [function refinement](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/refinement/function/README.md#L3-L12) reasons about one function on one thread. It constrains which shared bytes the implementation may touch between synchronization points and requires memory agreement at those points. The [common interface](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/common/interface/README.md#L3-L12) describes what happens at entry, calls and return. These choices give us a concrete question for the Web port. Which lemmas depend only on that abstract relation, and which inspect an x86 frame?

    Selected MIR → lower → simplify, pool, expand → X
    X → native instruction selection → Low → native bytes
    X → recover structured control → Wasm code → module

The original [discussion of vectors](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/logic/semantics/README.md#L36-L43) considered Wasm operations explicitly. Even so, a target may choose different lanes or disable a pass. In the diagram X stands for the result of the particular invocation. Sharing the proof does not require identical graphs across machines.

Let θ collect all choices read by the common passes, including layout, arithmetic modes, vector capabilities, signatures and pass settings. A useful theorem would have the form

    ∀ θ, M, X.  Valid(θ,M) ∧ Expand(θ,M,X) ⇒ X ≼ M

Here Expand denotes the complete proposed path from MIR through expansion. Valid must expose every premise, including alias and call assumptions. A lemma using a fixed pointer width applies only to instances satisfying that constraint. If an intermediate step has no proof, record the gap. Retain only the smaller proved interval. This is the difference between reusing a theorem and reusing its source code.

### How the two arguments must fit

Write A ≼ B if the observations of A can be explained by B under the stated conditions. Let X denote the expanded Mid graph together with its constant pool and signatures. These are proposed obligations.

    X ≼ M    Lowering and optimization preserve the selected MIR.
    E ≼ X    The module implements the expanded graph.
    E ≼ M    Follows when the two relations compose.

Take an execution of E. The Web proof must supply a witness execution of X that the shared argument admits. Apply the latter to that witness to obtain an execution of M. The graph, pool, signatures and layouts must agree. The two observation mappings must compose, and every exception must be allowed at the outer boundary. The original [IsExpandedFrom](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/optimizing/passes/specs/Internal.antt#L63-L69) describes part of the first obligation. It cannot establish the full translation by itself.

Suppose an optimization relies on an array remaining unchanged across a call. A Web import with access to exported memory could invalidate that premise. Constrain the host, protect the array or prove the more general case. Until then withhold the composed claim.

### A composition lemma

Let R be the relation from output runs to graph runs and S the relation from graph runs to MIR runs. For the ordinary case define

    (S ∘ R)(e,m) ⇔ ∃ x. R(e,x) ∧ S(x,m)
    π_EM = π_XM ∘ π_EX

Fix any admitted e. The first theorem supplies x. If x satisfies the second theorem’s entry, environment and fairness hypotheses, that theorem supplies m. Substitution gives π_EM(e) equal to the observations of m. The same x must witness both halves. Two unrelated existentials about graphs with a matching name would prove nothing.

For exception sets expressed at the destination of each map, require the following inclusion, with the same environment and input understood.

    π_XM(Exc_EX) ∪ Exc_XM ⊆ Exc_EM

Extend the map to exceptional prefixes explicitly. If an inner failure has no permitted outer interpretation, eliminate that case under stronger premises or stop at the inner claim. Compose the snapshot relations separately for safety. A whole-run witness must remain coherent across all prefixes.

For example, suppose the source may choose a finite natural number k, emit k ticks and stop. Every finite prefix of an infinite ticking implementation matches some source run. No single k explains the infinite run. A proof using only finite tests or unrelated prefix witnesses would certify a false termination claim.

### What a new backend must supply

For native code, relate live values to registers and stack slots. For Wasm, relate them to locals and the operand stack. The [stack-folding algorithm](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/codegen/optimizing/wasm/src/fold.rt#L4-L14) illustrates the difference. Computing a value at its use can save a local, but requires the operands and relevant memory to agree at the new point.

The same rule applies to progress. A target may take several steps for one source operation. A termination claim must also rule out endlessly taking target steps without source progress. For concurrency, justify synchronization, memory observations and retry loops under the target memory model.

### From one step to a run

At each target instruction boundary let I(e,m) relate control points, live values, accessible memory, call frames and the pending continuation. One sufficient backward simulation rule for a sequential fragment uses a rank ρ in a well-founded order.

    I(e,m) and e —u→ e′ imply there exist m′, v such that
      m —v→* m′,   π(u) = obs(v),   I(e′,m′)
      if the source takes zero steps, ρ(e′,m′) < ρ(e,m)

The star allows a finite sequence of steps. The rank prevents an infinite suffix of target steps matched only by standing still. Establish entry, matching final and blocked states, and the absence of unexpected traps separately. Iterating the rule then builds a consistent witness. For concurrent code prove that a fair implementation run has an admissible fair witness. A local rank alone gives no scheduling guarantee.

### What a validator would have to prove

Let V check a candidate artifact E against graph X, at boundary B under assumptions C. Its soundness obligation is universal over candidate bytes, including bytes the intended emitter would never produce.

    ∀ X, E, B, C. Accept(V,X,E,B,C) ⇒ E ≼ X under B,C

For a block verdict restrict the conclusion to the named block relation. Decode the instructions, derive operand locations from the input layout and check the destination against the independently specified calling convention. Check both loads, the result store, allowed clobbers, memory footprint and successor. A correct comparison stored to the wrong slot must fail ([Appendix A](#a-small-translation-calculation) works through an unsigned byte comparison). A whole-function result additionally needs the entry and return relation, preserved state and the right continuation. A module result needs the surrounding linkage.

A compiler may supply a proposed correspondence between instructions and graph nodes. Check that correspondence against decoded control flow and every reachable edge. If emitter and validator both consult the same erroneous offset table, agreement can conceal a misplaced write. Justify the table against the layout specification or derive the offsets independently.

The implication permits a conservative checker to reject correct programs. Evaluate usefulness separately by reporting the admitted subset, coverage of reachable operations and reasons for rejection. A checker that always rejects is sound in this narrow sense and useless as a compiler service.

Consider a program that asks the operating system to open a file. Two builds can return the same value even when they requested different access. The [Open Rattle ARM64 Linux adapter](https://github.com/openrattleorg/rattle/blob/bee1083a25639fb39e36e2bb48e7e59fc5b8f62b/rattle/compiler/backend/arm64/src/linux_runtime.rt#L584-L605) translates flag positions between architectures. A proof can share the meaning of the request. Each adapter must justify how its bits encode that request and how replies are interpreted.

| Target or proposal | Evidence needed beyond the shared result |
| --- | --- |
| x86-64 Linux | Establish that the existing theorem applies to this executable, calling convention, ELF image, runtime, CPU features and kernel model. |
| [ARM64 Linux](https://github.com/rattle-foundation/rattle/issues/31) | Connect AArch64 instructions, calling convention, ELF loader, Linux syscall adapters and memory ordering to MIR. Hardware comparisons such as [#654](https://github.com/rattle-foundation/rattle/pull/654) test the model. |
| [macOS](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-macos-target.md) | Account for Apple's ARM64 ABI, Mach-O image and libSystem assumptions. Callback and stack work such as [#591](https://github.com/rattle-foundation/rattle/pull/591) belongs here. AlxcBTW added the [ARM64 output warning](https://github.com/rattle-foundation/rattle/blob/691b8d194f9977b0fa06be96f80b24c500711096/rattle/compiler/cli/rattle/src/proved.rt#L39-L57) on `test/mac-joined-3` in [3bbbfc5e6b](https://github.com/rattle-foundation/rattle/commit/3bbbfc5e6b2441c768b9f8b2f0689480672980c3). Keep it until a proof covers the emitted code. |
| [Windows](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-windows-target.md) | Relate Microsoft x64 calls, unwinding, PE imports, loading and library contracts. zfzfg's [entry model](https://github.com/rattle-foundation/rattle/pull/551), [calls](https://github.com/rattle-foundation/rattle/pull/552) and [PE tables](https://github.com/rattle-foundation/rattle/pull/553) address separate parts. |
| [WebAssembly](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-wasm-target.md) | The proposal concerns single-threaded wasm32 with WASI. [#558](https://github.com/rattle-foundation/rattle/pull/558) builds unproved wasm64 libraries. Specify pointer width, structured control, signatures, linear memory, allocation and the actual host imports for each. |
| [LLVM](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-llvm-backend.md) | The proposed backend is unproved. A future MIR-to-LLVM proof would end at IR. Optimizations, target ABI, machine emission, linking and runtime still need coverage. |
| [PTX](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-ptx-backend.md) | Keep the A1 boundary. A single-thread kernel proof does not cover communication between threads, launch ABI, PTX emission, device compilation or the driver. State the trusted host and device components. |

### Lifting a function proof to threads

The optional single-threaded example in Appendix A excludes this obligation. A common architecture still needs to say where it belongs. The original [memory-model discussion](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/RELATED_WORK.md#L83-L89) points to [Cho and colleagues](https://www.cs.tau.ac.il/~orilahav/papers/pldi22_full.pdf). A useful question from that work is how to lift a local argument through the machine that composes threads.

Consider two atomic locations, data and ready, both initially zero. Assume ordinary coherent atomics with release and acquire synchronization, no intervening writes and successful initialization.

    Publisher                       Observer
    store_relaxed(data, 42)         f = load_acquire(ready)
    store_release(ready, 1)         if f = 1
                                        v = load_relaxed(data)

If the acquire reads from the release, the data store precedes the release in program order. The release synchronizes with the acquire, which precedes the data load. Transitivity puts the store before the load in the happens-before order. Coherence then excludes v = 0 on that path. Returning f = 0 remains possible.

Each target must rule out the forbidden pair (1,0) under its own instruction and memory models. A sequential interpreter can miss it. A complete argument would map executions, including which write supplied each read, and justify fences and allowed reorderings. [Podkopaev, Lahav and Vafeiadis](https://arxiv.org/abs/1807.07892) illustrate how intermediate models can separate those tasks.

A polling loop introduces another question. What guarantees that an observer eventually sees a publication? State scheduling, visibility and retry assumptions independently. The safety argument above is conditional on an observed 1 and gives no bound on when that happens.

## 3. What must the record and `Proved` name?

**Today** the [contract listing](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/cli/rattle/src/contract_list.rt#L146-L176) records a target, files and built-in reads. The [proof record](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/stack/cargo-rattle/cargo-rattle#L10576-L10599) binds verdicts, files, manifests, features and tools, but its program entry does not name a proof target. Neither alone links an arbitrary output to the proof.

**Proposed minimum.** Give `Proved` the subject and scope, the effective proof target or quantified domain, and a reference to the record. Distinguish a library checked in isolation from a whole-program verdict. When output is requested, show its target and coverage beside that line. Keep these facts separately addressable in the record.

1. **Selected program.** Identify the crate and dependency closure, edition, resolved source target, effective configuration, selected inputs and interfaces, and checked MIR identity. Keep the target requested by the user and the crate's support claim distinct. Record the source selection for each phase if they differ.
2. **Output.** Identify requested and actual targets, backend and version, artifact kind and content identity, ABI, enabled features, runtime, link inputs and relevant options. Distinguish no output requested, emission failed and artifact unavailable. The compiler host and the machine that ran a test are separate provenance.
3. **Evidence.** Bind each checked claim to its exact inputs and endpoint, proof and tool identities, semantic model, premises, axioms, limits, exclusions and any covered exports and reachable callees. State where checking stopped. Include assembly support and foreign contracts where applicable.

A digest identifies bytes but cannot establish a theorem. Bind output claims to the checked MIR and artifact together. A correct translation of a different program cannot complete the chain. Preserve older fields and treat absent scope as unknown. Recheck after a changed selection, tool, dependency or assumption. Detect newly created overrides as well as edits to files previously read. The result must agree with a clean build from the same snapshot. A stale or mismatched record cannot support a current claim. This RFC grants no new proof reuse.

Build on [the agreed two changes](https://github.com/rattle-foundation/rattle/issues/192#issuecomment-8075784727). First put the target and skipped-file explanation beside the verdict. Follow [the declared-module filter](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/cli/rattle/src/contract_list/places.rt#L56-L82) for participation. Reserve “unread” for evidence about reads, since [discovery can be speculative](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/driver/src/modules.rt#L9-L11). Separately name the proof target in `Proved` and its record, and show other targets' unproved files in `status`, including Windows. Neither change requires a new emitter.

Extend [the driver tests](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/compiler/driver/tests/src/windows_files.rt#L89-L195) with warm versus fresh resolutions after adding, editing and removing an override. Include a missing child, identical paths with different selected definitions and a speculative read. Independently swap a record's target, artifact or assumptions and require the stronger claim to disappear. An unrelated failed comparison must leave the original claim scoped to its own inputs.

# Soundness and the trusted base

This RFC adds no axioms, checker or proof acceptance path. For a validator, show that acceptance implies the claimed relation for every admitted input. Testing the validator against known mistakes helps find bugs but cannot prove that implication. Implement the reporting changes separately. Any later change to proof acceptance needs its own soundness review.

The [trusted base](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/docs/THREAT_MODEL.md#L19-L29) still includes source lowering, AnTT, semantics, models, driver, bootstrap and build. [Foreign contracts and GPU boundaries](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/docs/THREAT_MODEL.md#with-foreign-code) must remain visible. For a program using foreign code, report the MIR boundary and refer to the foreign axioms. The validator’s soundness argument must cover decoding, models and composition. Update the threat model in the same implementation PRs, including any new reliance on record matching.

# Drawbacks

A second resolution costs time. Make full comparisons opt-in and allow immutable manifest references. A common optimizer boundary can constrain a backend’s choices. Measure build latency, code size and execution separately. Appendix A shows how to bound the work of a byte scan and what would be needed to carry that bound through emission.

## Measuring proof reuse

Fix a corpus, the same behavioral claim and a baseline implementation. For each additional target, report shared lemmas instantiated unchanged, premises newly discharged, target-specific lemmas, engineering time, checking time and remaining assumptions. Charge modifications to shared proofs too. Compare at equal coverage. A shorter proof obtained by moving the loader into the trusted base answers a different question. To track the original performance goals, also measure edit-to-binary latency and the speed of the emitted program on the same workload.

The hypothesis fails for the proposed boundary if recovering its premises repeatedly costs as much as proving the translation directly. Publish that result and reconsider where to split the proof.

# Alternatives

Independent target notes cost less but can give “proved” incompatible meanings. A universal emitter would couple platform-specific decisions. Expanded Mid is one possible boundary in Appendix A. A backend using another representation can satisfy the same reporting and refinement rules directly.

# Prior art

[The common target proposal](https://github.com/rattle-foundation/rattle/issues/192#issuecomment-8075294421), [Alex's response](https://github.com/rattle-foundation/rattle/issues/192#issuecomment-8075380131) and [xymoxy's Windows configuration work](https://github.com/rattle-foundation/rattle/pull/277) motivate resolving selection consistently. Alex's [Web draft](https://github.com/rattle-foundation/rattle/pull/558/commits) preserves the work of noler-projects. Its [Web selection and Linux support claim](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/driver/src/platform.rt#L9-L36) illustrate distinct roles. In [Open Rattle’s ARM64 Linux adapter](https://github.com/openrattleorg/rattle/blob/bee1083a25639fb39e36e2bb48e7e59fc5b8f62b/rattle/compiler/backend/arm64/src/linux_runtime.rt#L584-L605), noler-projects translates file-open flags between two Linux architectures. The proof must preserve the requested operation across that conversion.

[Rattle's own research notes](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rattle/RELATED_WORK.md#L43-L75) connect register allocation checks, incremental builds and effect trees. They suggest three practical tests. Check a proposed allocation against the values that must survive it. Compare a warm build with a fresh one after a new override appears. Compare observable requests and replies even when the final values agree.

[Leroy's compiler simulations](https://arxiv.org/abs/0902.2137) motivate relating executions. [Rideau and Leroy](https://xavierleroy.org/publi/validation-regalloc.pdf) validate register allocation and spilling by checking the result of an allocation. [Interaction Trees](https://arxiv.org/abs/1906.00046) and [Choice Trees](https://arxiv.org/abs/2211.06863) explain why requests, replies and alternative executions matter. [Podkopaev, Lahav and Vafeiadis](https://arxiv.org/abs/1807.07892) illustrate the extra work needed for weak memory. These are methods to draw on. Each Rattle claim still needs its own evidence.

# Unresolved questions

Should every backend show the last checked step and the first uncovered step together?

For Windows, how should a checked calling convention appear if loading or imports remain assumed?

# Revisions

- 2026-12-26 — First draft for #661. Defines the common claim and proposes WebAssembly as the first verification pilot.
- 2026-12-26 — Expanded the mathematical contract, composition argument, validator, thread and cost obligations, and the worked Web examples.
- 2026-12-26 — Traced the two proposed backend obligations to Anthropic’s original `IsBuiltFrom` specification.
- 2026-12-26 — Identified the ARM64 warning’s origin, clarified the trust and ownership of the memory64 model and made collaboration optional.
- 2026-12-26 — Moved the WebAssembly pilot and worked examples to Appendix A so the reporting rule can be considered independently.

# Appendix A · WebAssembly pilot and worked examples

These examples illustrate the evidence a backend could report. They describe proposed checks and proof obligations. None is a prerequisite for adopting the reporting rule.

## A calendar export on two targets

Imagine a calendar library. Its common implementation follows the Gregorian leap-year rule. A Web override simply tests divisibility by four. Both give February 2024 an extra day. Only the override does so in 2100. An example test passes, yet a proof about the common implementation says nothing about the other body.

Here is proposed output for two separate operations. The names P and Q identify source selections, R a proof record and E the emitted file.

    Proved calendar — x86_64-linux MIR, selection P (record R)
      Selected date.rt. No executable requested.
    Built calendar.wasm — wasm64-unknown-unknown, selection Q
      Selected date.wasm.rt. No proof recorded for Q or module E.

Now suppose the Web implementation is corrected and its own contract is checked. The first pilot milestone should let us say the following, even while the module writer remains unproved.

    Proved is_leap — wasm64-unknown-unknown MIR, selection Q2
      Built calendar.wasm. Translation to this module unproved.

This would establish the contract for the implementation the developer selected. The translation to browser code would still need its own justification.

Suppose the compiler looked for date.wasm.rt, found nothing and cached date.rt. Creating the override changes a dependency on absence. Comparing only previously read bytes misses it. Conversely a speculative read can change without affecting any declared function. Keep reads for dependency tracking and explain participation from the selected program.

## A small translation calculation

Consider an illustrative unsigned byte comparison. The source operation computes a strict comparison of a and b and places its Boolean in d. A native adapter might receive words r and s with unspecified high bits. A Web adapter might receive two i32 values. For this example both adapters promise to interpret only the low byte.

    a = r mod 256             b = s mod 256
    z = 1 if a < b else 0    expected value at d = z

Mask each input with 255. For any unsigned word r, write r = 256q + a with 0 ≤ a < 256. Masking removes exactly the multiple of 256. Both resulting operands lie in the byte range, so a wider unsigned comparison preserves their order. Materializing its truth value as 0 or 1 gives z. This argument quantifies over the ignored bits. Comparing raw words fails already at r = 256 and s = 1.

Of the 65,536 ordered byte pairs, 256 are ties. Swapping the operands changes all 65,280 unequal cases. Substituting a non-strict comparison changes exactly the ties. A signed byte interpretation fails at 128 and 1. These are mathematical predictions for negative controls.

## WebAssembly verification pilot

### What #558 provides today

The draft [separates the unproved builder](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/cli/build_wasm/src/main.rt#L4-L17) from the programs that produce verdicts. [Proof steps refuse the Web target](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/cli/src/arguments.rt#L716-L735). The [Web platform](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/driver/src/platform.rt#L9-L36) selects Web overrides but consults a Linux support claim. [The draft’s scope statement](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/docs/WEBASSEMBLY.md#L40-L51) explains why checking the usual Linux selection cannot cover a Web-only implementation. Merely removing `--unproved` would leave both selection and translation unjustified.

The [wasm32/WASI proposal](https://github.com/rattle-foundation/rattle/blob/cea0e33e55f1c7f32f7f84347fca20fe2c06eab7/rfcs/0000-wasm-target.md), the [initial design with 64-bit values and 32-bit memory](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/wasm/src/lib.rt#L10-L12), and #558’s [memory64 module](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/wasm/src/module.rt#L317-L329) describe different interfaces. Start with #558’s single-threaded library target, `wasm64-unknown-unknown`. Specify its actual layout and imports. A WASI result would require its own instantiation.

### Six milestones, starting with existing evidence

These numbers describe a development sequence. The platform guide’s A0–A3 levels retain their existing meaning.

| Step | Evidence required before changing the claim |
| --- | --- |
| 0 · Tested build | Keep #558’s native comparisons, refusal tests and module validation. Report “Built without proof”. |
| 1 · Web-selected MIR | Specify the Web semantic target and supported operations. Check one scalar export, its actual selected body, dependencies and contract. Reject a false Web-only contract even when the Linux version passes. Report MIR scope only. |
| 2 · Shared optimizer | Establish X ≼ M under the actual layouts, signatures, pass options and vector capabilities. Identify every unproved step. Stop the claim at expanded Mid. |
| 3 · Scalar translation | Establish the function relation for one pure export. Relate Mid values to Wasm locals and operand stack at every join. Name the covered function and preconditions. |
| 4 · Module bytes | Bind the result to the decoded bytes, exports, reachable helpers, tables and initialization. Cover memory, traps and runtime components used by the admitted subset. Exclude unsupported modules. |
| 5 · Conditional platform claim | Compose the steps under an explicit VM model and named host contracts. Show that instantiation and calls satisfy the premises. Only then claim A2 for the covered module. The engine and host remain trusted as stated. |

Steps 3–5 need a machine model for the memory64 features they use. Its semantics would enter the trusted base. Responsibility for writing and testing that model remains open.

Report each milestone at its own scope. A claim spanning multiple steps requires their composition. Keep unproved builds useful for unsupported programs. Do not require a full Web standard library proof before attempting a self-contained scalar example. Account for every runtime component the emitted module actually reaches.

### First experiment and rejection cases

Use a total function `is_leap(year)` for unsigned 32-bit years from 1 through 9999. Require a true result exactly when the year is divisible by four and either is not divisible by 100 or is divisible by 400. Exclude imports, allocation, threads and indirect calls from the admitted function. Specify the Boolean encoding and boundary conversions.

For every related entry with valid arguments, enough resources and a valid continuation, return the specified result to that continuation, preserve required state and write only within the permitted frame. Check that the wrong export, an inverted comparison and a changed result destination cannot pass. A validator must derive the function and its types from the actual bytes. Distinguish a counterexample from an unsupported construct or an inconclusive check.

For the proposed i32 interface let D be the integers from 1 through 9,999. For a divisor d let A(d) be its multiples in D. Since A(400) is contained in A(100), which is contained in A(4), the accepted years are a disjoint union.

    L = (A(4) ∖ A(100)) ∪ A(400)
    |L| = ⌊9999/4⌋ − ⌊9999/100⌋ + ⌊9999/400⌋
        = 2499 − 99 + 24 = 2424

The divisibility-by-four override therefore accepts 75 extra years. The pair 2000 and 2100 distinguishes the two century cases. Both are divisible by 100 and only the first is divisible by 400.

Require the decoded export to return i32 value 1 on L and 0 on its complement in D. For positive inputs in D the three unsigned remainder operations have nonzero divisors and agree with mathematical remainder. Testing each remainder for zero implements membership in its corresponding set. Combining these predicates as above proves the arithmetic specification for that expression. The translation proof must show that the actual control flow implements the expression or an equivalent one.

Enumerating D gives a useful independent oracle. Compare each answer, since two wrong answers can cancel in the total. Even perfect agreement on D leaves other state, linkage and the mapping from bytes to execution to justify.

### Next experiment and stopping rule

Find the first zero byte in a valid, immutable array, returning its length if none exists. At the loop header, the index i satisfies 0 ≤ i ≤ n and all earlier bytes are nonzero. Check i = n before reading. Each continuing iteration decreases n − i. Both exits must deliver i to the same return block.

    i ← 0
    block done
      loop scan
        exit depth 1 if i = n
        exit depth 1 if byte i is zero
        increment i
        branch depth 0
    return i

In the original MIR, a block consumes an exit at its own depth, while a loop can start another iteration. In the graph, edges carry that information. Recovering the right nesting means reconstructing which continuation each edge names. The innermost Wasm loop label resumes the header and the enclosing block label transfers to the code after the block. A depth is meaningful only in that context.

This is schematic control flow. The [Web writer](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/codegen/optimizing/wasm/src/flow.rt#L4-L47) uses dominance to structure the graph, following [Ramsey](https://www.cs.tufts.edu/~nr/pubs/relooper.pdf). Test an empty array, an interior zero and no zero. A well-typed branch to the wrong label must fail the semantic check. Retain the [multiple-entry loop refusal](https://github.com/rattle-foundation/rattle/blob/c56d2aaae7a394b189085d7d120a73f0fbfb7ee4/rattle/compiler/backend/codegen/optimizing/wasm/src/flow.rt#L162-L176) until an alternative is justified.

A module proof must also relate pointer provenance, bounds, alignment, growth, stack and allocator behavior to linear memory. Before permitting imports, specify reads, writes, replies, traps and re-entry. An extra host read after finding zero can return the same index while consuming another message.

### Connecting the loop to linear memory

Relate the graph header to the Wasm loop label with i in a named local, the expected operand stack shape and the array relation intact. Initialize i to zero. Let p be the base address, L the current memory length in bytes and w the address width. Establish in mathematical integers that n fits the index type, p is representable and the following bounds hold.

    0 ≤ p ≤ p + n ≤ L ≤ 2^w
    for every j with 0 ≤ j < n, memory[p+j] = array[j]

For i < n this gives p + i < L, so the effective address fits w bits without wrapping. The exclusive endpoint may equal 2^w. Avoid constructing it as a machine pointer. Preserve the source allocation, provenance and read permission throughout. An in-bounds linear address by itself cannot establish those facts.

| Path from the header | Proof at the successor |
| --- | --- |
| i = n | Exit depth 1 leaves both constructs. No byte was loaded on this path. The invariant proves absence. |
| i < n and byte i is zero | Exit depth 1 carries the first matching index in the local. The shared return sees the same stack shape. |
| i < n and byte i is nonzero | Increment fits because i + 1 ≤ n. Depth 0 returns to the loop with the invariant extended by one byte. |

For an array [7, 0, 9], the first iteration returns to the header with i = 1. The second exits with i = 1. Redirecting the second exit to depth 0 can leave the module well typed while it reads zero forever. The rank argument fails exactly there.

### Cost as a second theorem

For the scan, charge one unit per inspected array byte. If j is the first zero, exactly j + 1 bytes are inspected. If no zero exists the count is n. More generally, starting at header i with invariant intact, let C(i) count the remaining inspections.

    C(n) = 0
    C(i) = 1              if i < n and array[i] = 0
    C(i) = 1 + C(i+1)     otherwise, for i < n

Induction on n − i gives C(i) ≤ n − i. The all-nonzero input attains the bound. Charging one credit per inspection with potential n − i gives the upper bound. Accumulating one receipt per inspection supplies a lower bound on work already performed. [Mével, Jourdan and Pottier](https://iris-project.org/pdfs/2019-esop-time.pdf) develop these complementary forms of reasoning.

For a concrete target, suppose entry and exit together cost at most b, each inspection including its control flow at most k and a final length check at most h. A proposed bound is b + k C(0) + h. Prove the charges cover every emitted step, including silent steps. A vectorized scan needs a different accounting and must justify any additional reads. Wall-clock latency also depends on the engine, hardware and environment.

### What the module boundary adds

For a closed pilot decode the type, function, code and export sections together. Resolve the exported name through its index to the intended body and signature. Check any start function, initialized globals, data segments, tables and reachable helpers. Establish the initial memory relation after instantiation. Specify which state a second call can observe.

For an open module give each import a contract over the input region it can read, the region it can change and the allowed replies or traps. If a call can grow memory, re-establish the address relation and account for any host views that must be refreshed. If a call can re-enter the module, prove the invariant at that point or exclude re-entry explicitly.

A wasm32 host adapter cannot narrow an arbitrary memory64 address. For example, reducing 2^32 + 7 modulo 2^32 produces 7, aliasing a distinct address. To justify narrowing, prove that the entire accessed range fits and belongs to the corresponding allocation, then preserve the meaning of the length and return values. This is a condition on the adapter even if the scalar comparison proof applies unchanged.

The final conditional theorem should name the admitted module features, engine semantics, resource bounds and host contract. State how failure to instantiate, a runtime trap, a host exception and normal return appear to the caller. A proof under that abstract engine still relies on the deployed engine implementing its semantics.

## Optional collaboration on WebAssembly proofs

The RFC and the pilot can proceed independently. In a personal capacity, I’d welcome the chance to compare the first scalar example with Open Rattle contributors. I’d start by comparing the scope of [manelsen’s wasm32 model](https://github.com/openrattleorg/rattle/blob/c02a466adb1ae711a4c9e225cf3a6eeab60f4609/wasm-model/wasm/docs/CLAIM.md) with the operations the export needs. We could exchange the contract, inputs, expected results and deliberately wrong programs. A common instruction subset does not imply that a wasm32 decoder accepts a memory64 module.

For any comparison, record each compiler revision and its pass options. The [`keeps_moves` option in Open Rattle’s expansion pass](https://github.com/openrattleorg/rattle/blob/feffbb09cdd1c265c4dc57c31cc96b5e48732914/rattle/compiler/backend/codegen/optimizing/passes/expand/src/lib.rt#L54-L60) shows how target-specific choices can change the graph before instruction selection. A shared lemma would require matching definitions and premises. Neither project is committed to joint work.

## Open questions for the pilot

Should the first proof-sharing experiment use one Web export at expanded Mid? For WebAssembly, which host assumptions belong on the verdict line itself?
