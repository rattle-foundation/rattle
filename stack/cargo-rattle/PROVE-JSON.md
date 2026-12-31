# `cargo rattle prove --message-format json`

`cargo rattle prove` prints each open proof goal as text for a person. With `--message-format json` (Cargo's
word for it) it prints the same goals as data: one JSON object per line on standard output, for an editor or
a script. The status lines (`Proving ...`) stay on standard error, as they do in Cargo.

```console
$ cargo rattle prove --message-format json > goals.jsonl
```

Every line has `reason` and `version`. `version` is `1`. A reader skips a line whose `reason` it does not
know, and refuses a `version` that it does not know.

| `reason` | One line for | When |
|---|---|---|
| `goal` | a goal that is not proved | each open goal that the compiler printed |
| `unfold-suggestion` | a verified `unfolding` + `grind` suggestion | after the `goal` lines, for each open goal closed by unfolding one of the top 3 crate specs (`--no-unfold` omits it; `--unfold-seconds` sets the total time budget) |
| `error` | any other error or warning of a step | each one that is not about goals |
| `low-memory` | a `--recheck` on a computer with little free memory: `needed` and `free` in bytes, and `message` | at most one, the first line |
| `left-out` | the files that no step read | at most one, before the first goal, and only when a file of `specs/`, `lemmas/` or `proofs/` is no `.antt` file |
| `prove-finished` | the end | always the last line, whatever way `prove` ended, but for a wrong command line (status 2) and for `--check-kit`, which print nothing here |

## A `left-out` line

A note, a README or `Types.antt.later` in `specs/`, `lemmas/` or `proofs/` is no proof: the steps never get it, and nothing in it is
checked. `prove` says so on standard error for a person, and with this flag also in one line here, so that a reader of only this stream does not
take such a file for one that was checked. It has `count` (all of them, in the whole run), and `files`, at most 50, those that look like a
module first, each with `file` (relative to the folder of `Rattle.json`), `kind` (`"file"` or `"folder"`) and `hint` (`null`, or the reason that a
person may think it is read, as `"not read: a module's name ends in exactly .antt"` and `"a folder, not a module"`). Names are the file's
own, with control characters shown as U+FFFD. `.DS_Store`, `Thumbs.db` and `desktop.ini` are not counted. The last line has `left_out` (the count)
when there was one.

## A `goal` line

| Field | Holds |
|---|---|
| `id` | The line's number among the `goal` and `error` lines of this run, from 0 |
| `kind`, `severity`, `code` | `"goal"`, `"error"` and `"rattle.open-goal"` |
| `status` | `"open"`: the crate has no tactic or no answer for it. `"refused"`: the tactic ran and did not prove it. `"timed_out"`: the tactic stopped at a limit of its own (its notes say so) |
| `crate` | The crate that the goal is in |
| `declaration` | The function. `declaration_at` is its `line` and `column` |
| `name` | The goal's name, such as `overflow_add-result`. `proofs/` answers it as `FUNCTION-NAME` |
| `message` | What the goal says |
| `file`, `line`, `column` | Where it comes from. `file` is relative to the folder of `Rattle.json`. `line` is the compiler's own. `column` is the first character on that line that is not a blank, from 1, in characters: the compiler prints no column of a goal. Without a line, the place is the function's |
| `exact_to` | How exact `file`, `line` and `column` are: `"line"`, the compiler gave the line and not the column (underline the whole line), or `"function"`, there is no such line and the place is the function's |
| `facts` | What may be used, in the order printed, each with `name`, `text` and `given` (a `given` line of the compiler). A fact that the compiler says is `no longer known` is not in the list of a later goal |
| `notes` | The lines that the compiler printed under the goal, such as a tactic's reason and the values that break the goal, without their `--` |
| `paste` | The texts that the compiler says to put into `proofs/`, each with `purpose` (`"answer"`, `"default_tactic"`, `"invariants"`, `"other"`), `file` (as the compiler names it: `"proofs/"` stands for any file there) and `text`. An `answer` is only on the goal that it answers |
| `broken_by` | `null`, or the values that the tactic printed for this goal, in the user's names, and what `prove` knows of them (below). `--no-values` leaves it `null` |

The names `id`, `kind`, `severity`, `code`, `declaration` and `message` are those of an entry in
[the diagnostic index](../../rfcs/0000-diagnostic-index.md), so that a producer inside the compiler can fill the
same entries one day. This is not that document: it has no `schema`, and a place is a line and a column, not bytes.
The compiler prints goals only as text, and this reads that text. Lines of it that no field holds (a note on
what a loop's invariant is until `Invariants.antt` gives it) are not in the line: run without the flag to see them.

An `unfold-suggestion` line is emitted after the `goal` lines of a failed `theorem` step (so editors see goals
immediately before unfolding probes run), one line per goal closed by unfolding one of the top 3 `unfoldable pub`
specs of the crate. It has `goal_id` (the `id` of the preceding `goal` line), `crate`, `declaration`, `name`,
`spec` (the spec function unfolded), `module` (its AnTT module), `file` (`"proofs/Lib.antt"`), and `text`
(the exact pasteable proof block checked by the compiler).

An `error` line has `id`, `kind` (`"error"`), `severity` (`"error"` or `"warning"`), `code` (or `null`), `crate`,
`message` (the first line), `file`, `line` and `column` (or `null`), `exact_to` (`"column"`: the compiler gave line and
column; `null`: it gave no place), and `rendered`, the compiler's whole text for it.
Text that is not in an `error:` or `warning:` block, such as `found 1 error`, goes to standard error.

## `broken_by`

A refused goal often carries values at which everything known holds and the goal fails. Where the prover's kernel has
checked them, the compiler says them itself, in the user's names (the note that starts `all that is known holds, and the
goal fails, at`). Else they come from what `grind_qf` and `omega` print. `broken_by` is those values, with one sentence
for a person. It is `null` for a goal with no values, for one that a tactic gave up on, and with `--no-values`.

| Field | Holds |
|---|---|
| `how` | `"ran"`: only with `--run-values`; the function was built with `rattle build --unproved` and run on the values, and `ran` says what came back. `"fits"`: the values fit everything that is known at this point, nothing more. It is a hint that the code is wrong there, or that an invariant or a `requires` is missing, and never a counterexample: a weak loop invariant gives values that the program never reaches |
| `function`, `place`, `what` | The function, `file:line` of the goal, and what the goal asks, in words |
| `values` | Each with `name` (as the contract names it: `a`, `balance.old`, `x.new`, `v.now` for the value behind a `&`, `v.len()` or `v.now.len()`, `now.i` for a loop's state, `result` for what the function returns, another name for what a step made; two that would share a name have their paths, as `args.now.i` and `loop-i.i`, and one that a macro gives ends in `!`, as `count!`), `value` (the text of a number, or of any other value: `[7, 9]`, `Some(2)`, `None`, `-1.5`, `{ x: 1, y: 2 }`), `prover` (the prover's own term, or `null` where the compiler said the value itself) and `group` (`"arg"`, `"loop"` or `"step"`) |
| `caveat` | `null`, or what the tactic itself says makes the values a weaker claim (it left out facts, or did not read some) |
| `claim` | For a goal that is only about the arguments (an overflow, a bound): `claim`, the goal in the user's names, and `numbers`, with the values put in. Only when it computes to false |
| `ran` | `null`, or the run: `target` (the system whose program ran: `"x86_64-linux"`, and `"x86_64-windows"` on Windows, where the proof is about another program than this one), `call` (`midpoint(2147483648, 2147483648)`), `outcome` (`"returned"`, `"panicked"`, `"ended"`), `returned` (what it printed, or `null`), `after` (a `&mut` parameter as the call left it), `clause` (the `ensures` clause that the goal is about), `holds` (`true` or `false` if `prove` could compute the clause on the run, else `null`), `expected` (for `result ≡ E`, the value of `E`) and `numbers` (the clause with the numbers put in) |
| `text` | The sentence that `prove` prints under the place of the function |

A run is made only for a goal of an `ensures` clause, of a plain `pub fn` at the top of a library crate whose
parameters are whole numbers, bools and `&mut` of them, with a value for each, and whose `requires` is computed true
on them. The build checks each index, sum, division and shift as it runs, so on numbers that make a sum overflow
`outcome` is `"panicked"`, and `returned`, `clause` and `holds` are `null`.
When `holds` is `true` the values are no run of the program for `target`: the facts lack something that the code never does. On Windows that says nothing
of the program for Linux, unless both do the same there.

## The last line

`verdict` is `"proved"`, `"refused"` (a step refused your code, status 101: goals or errors came before, or `--warnings deny` refused a contract that has a warning), `"timed_out"`
(a step ran for more than an hour) or `"failed"`: no answer about your code, since `prove` could not start or was
stopped, a step met a limit of the compiler (status 3), a file changed while it was read (4), the compiler crashed
(102), or a step failed and named no error of your code, as on a full disk (101). `message` says why, and is `null` after `"proved"` and after goals or errors that already say it. `target` is the system whose program
the verdict is about: always `"x86_64-linux"`, on Windows too, so no line says anything of a `.exe`. `exit_status` is
the status of `cargo rattle prove` ([what each means](README.md#exit-statuses)). `goals` counts the `goal` lines above and `errors` the `error` lines whose `severity` is `"error"`: a warning is not one. The compiler prints at most 100 errors of a
step. When it counted more, the line also has `errors_found`, what it counted, and `errors_listed`, what it printed
(one error holds all the goals of one function): the lines above are then not all, and a function with no line may
have open goals. Without such a cut the two keys are not there. Nothing is proved unless the verdict
is `"proved"`; a stream that ends with no `prove-finished` line was cut off. When the verdict is `"proved"` and the proof accepted logic axioms (via `"axioms"` in `Rattle.json`), the line also has `axioms`, the sorted list of those axioms (e.g. `["Prim.Axiom.lem"]`). Without any the key is not there. When the verdict is `"proved"` and a crate of the proof declares foreign functions, the line also has `assumed`, the names of those functions: a proof is then "proved up to assumptions", as `status` says, because the contracts of foreign functions are taken on trust. Without foreign functions the key is not there. The compiler names them (its step `contract-list`, asked about each crate of the proof), and a scan of the source adds what it finds besides. The line also has `assumed_may_lack` (`true`) when the compiler gave no whole list for a crate, and there may then be foreign functions that `assumed` does not name, and when the scan could not follow a place in the source (a macro that holds `extern`, a file that it did not read), so that the list of `status`, which has only the scan, may be too short. `alone` names the libraries that were proved and that no proved program uses: some checks run only on a whole program, so a yes says less of them. It is there only if there is one. `targets_not_proved` lists what the package has and this run did not prove, each with `kind` (`library`, `program`, `test`, `example` or `bench`) and `name`: a target that `--lib` or `--bin` left out, each program of `tests/`, `examples/` and `benches/`, which `prove` does not prove, and each file of `src/bin/` that no crate is made of (a `program` whose `name` is the path). `proved` says nothing of them. It is there only if there is one. When the verdict is `"proved"` and the package has `#[test]` functions, `tests_not_run` is their number as the source shows them: `prove` ran none of them (`cargo rattle test` does). Where the source shows no test, the key is not there. `tests_not_run_may_be_more` (`true`) says that the number may be too small: a macro call where an item stands may make tests, and a file may not have been readable. `contracts_not_checked` lists the other packages whose specs/, lemmas/ or proofs/ name a crate that the program does not have (`package`, `crates`, `about`, `files` as `CRATE:PATH`): those files were left out, so of that package's code `proved` says only that it has no undefined behavior, and nothing of the contracts in those files. A reader that takes `proved` as an answer must read this key. `status --json` has it too. `rust_dialect` lists the other packages that are in the Rust dialect, of which `proved` says no undefined behavior and no more. `tests_not_proved` lists the other packages whose `#[test]` functions were left out of the proof (`package`, `tests`, and `may_be_more` when the source may not show them all); `prove -p NAME` proves those of NAME too. `taken` names the crates whose results came from the folder of `--proved`, whatever the verdict: this run did not prove them, and trusts whoever can write to that folder. (Only the step that makes a library's bodies may still run for one.) Without such a crate the key is not there. When the verdict is `"proved"` (or `"refused"` under `--warnings deny`) and `--lint-contracts` was passed (the default is `--warnings warn`), `contract_warnings` is the number of contract warnings the compiler emitted (one per weak contract; the trailing summary line is not counted). Omitted when 0. When an older compiler rejected `--lint-contracts` and `prove` fell back without it, `contract_lint_skipped` is `true` (omitted otherwise). When the proof ran, `unconfined` is the number of functions marked `#[unconfined]` and `without_contract` is the number of functions without a contract of their own (tests and foreign functions are not counted; trait-impl methods may inherit a contract from their trait). Both are omitted when 0. `--check-kit` prints no JSON.

## `checked`

When the verdict is `"proved"`, the last line has `checked`: the functions that the theorems of this run cover, each with

| Field | Holds |
|---|---|
| `crate` | The crate that it was proved in. A file that two crates compile is there once for each |
| `declaration` | Its name as a `goal` line has it: `midpoint`, `impl-Counter-left`, `tests-halfway` |
| `file` | Relative to the folder of `Rattle.json` |
| `line`, `column`, `end_line`, `end_column` | The whole function with its attributes, as the compiler has it: lines and columns from 1, the end after the last character. For a function that a macro wrote, the macro's call |

A function is listed only if the compiler names it twice: its step `contract-list`, with a body that is written there,
and the theorem step that proved the crate, in the list of names that it exports. The tests of your own package (and of
those that `-p` names) are listed, those of others are not. A function without a contract is listed too: that it is
covered says nothing about what was promised of it. Not listed: foreign functions (see `assumed`), a trait's method
without a body, what a `cfg` leaves out, closures (each is part of its function), what a derive makes with no text of its
own (such as `clone`), the standard library, and crates that no step proved (`--lib` and `--bin` pick some).

`checked_may_lack` is there, and `true`, when the list may not be all that was covered: a crate came from the folder of
`--proved` (see `taken`), the compiler gave no whole list, or a function could not be found by its name among the
theorem's. A function that is not listed has to be read as not known to be checked, with or without this key.

## Fixtures

[tests/fixtures/prove-json/](tests/fixtures/prove-json/) has two small packages, `proved` and `refused`, each with the
whole `output.jsonl` of a run; `made-by.json` names the compiler's release and commit.

## Example

`src/main.rt`:

```rattle
/// The number halfway between `a` and `b`.
#[total]
fn midpoint(a: u32, b: u32) -> u32
    requires { a ≤ b }
    ensures lower { a ≤ result }
    ensures upper { result ≤ b }
{
    (a + b) / 2
}
```

What the compiler prints for it, as text:

```text
error: `midpoint` has goals that its tactic doesn't prove
 --> src/main.rt:3:1
  |
3 | fn midpoint(a: u32, b: u32) -> u32
  | ^
      this-call : ThisCall
      args : { a : ℕ; b : ℕ; }
      requires : ⟦a ≤ b⟧ where a = args.a, b = args.b
      ranges : { a : args.a < (2 ^ 32); b : args.b < (2 ^ 32); }
    goal overflow_add-result, line 8 : (args.a + args.b) < (2 ^ 32)
      -- all that is known holds, and the goal fails, at a = 2147483648, b = 2147483648
      -- change the statement, or bring in a hypothesis that rules out the values shown — `grind_qf`: the goal does not follow.
      -- Take `known.args.a` = `2147483648`, `known.args.b` = `2147483648`: the hypotheses hold, and the goal fails, since `Prim.Native.Nat.◌<◌ (Prim.Native.Nat.◌+◌ known.args.a known.args.b) (Prim.Native.Nat.◌^◌ 2 32)`
      -- does not hold
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.mid.crate.needs use midpoint-overflow_add-result-goal
      pub midpoint-overflow_add-result {𝓁} : midpoint-overflow_add-result-goal {𝓁}
      -- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.
      midpoint-overflow_add-result known = grind_qf
```

What `prove --message-format json` prints for that, one object on each line:

```json
{"reason":"goal","version":1,"id":0,"kind":"goal","severity":"error","code":"rattle.open-goal","status":"refused","crate":"mid","declaration":"midpoint","declaration_at":{"line":3,"column":1},"name":"overflow_add-result","message":"(args.a + args.b) < (2 ^ 32)","file":"src/main.rt","line":8,"column":5,"exact_to":"line","facts":[{"name":"this-call","text":"ThisCall","given":false},{"name":"args","text":"{ a : \u2115; b : \u2115; }","given":false},{"name":"requires","text":"\u27e6a \u2264 b\u27e7 where a = args.a, b = args.b","given":false},{"name":"ranges","text":"{ a : args.a < (2 ^ 32); b : args.b < (2 ^ 32); }","given":false}],"notes":["all that is known holds, and the goal fails, at a = 2147483648, b = 2147483648","change the statement, or bring in a hypothesis that rules out the values shown \u2014 `grind_qf`: the goal does not follow.","Take `known.args.a` = `2147483648`, `known.args.b` = `2147483648`: the hypotheses hold, and the goal fails, since `Prim.Native.Nat.\u25cc<\u25cc (Prim.Native.Nat.\u25cc+\u25cc known.args.a known.args.b) (Prim.Native.Nat.\u25cc^\u25cc 2 32)`","does not hold"],"paste":[{"purpose":"answer","file":"proofs/","text":"from RattleGenerated.Prelude use ThisTarget\nmod proofs \u2983this_target : ThisTarget\u2984 where\nfrom Rattle.mid.crate.needs use midpoint-overflow_add-result-goal\npub midpoint-overflow_add-result {\ud835\udcc1} : midpoint-overflow_add-result-goal {\ud835\udcc1}\n-- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.\nmidpoint-overflow_add-result known = grind_qf\n"}],"broken_by":{"how":"fits","function":"midpoint","place":"src/main.rt:8","what":"\"`+` stays in range\"","values":[{"name":"a","value":"2147483648","prover":null,"group":"arg"},{"name":"b","value":"2147483648","prover":null,"group":"arg"}],"caveat":null,"ran":null,"claim":{"claim":"(a + b) < (2 ^ 32)","numbers":"(2147483648 + 2147483648) < (2 ^ 32)"},"text":"values at this goal: in `midpoint` (src/main.rt:8), \"`+` stays in range\" does not follow. a = 2147483648, b = 2147483648 fit everything that is known here, and the claim `(a + b) < (2 ^ 32)` is false for them ((2147483648 + 2147483648) < (2 ^ 32)). Either the code is wrong there, or an invariant or a `requires` is missing."}}
{"reason":"prove-finished","version":1,"verdict":"refused","exit_status":101,"goals":1,"errors":0,"message":null,"target":"x86_64-linux"}
```
