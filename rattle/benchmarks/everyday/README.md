# Everyday functions

How much everyday code does Rattle prove when nobody writes a proof? Here are 50 of the 100 functions planned in [#458](https://github.com/rattle-foundation/rattle/issues/458). Run `python3 rattle/benchmarks/everyday/run.py --compiler ~/rattle-x86_64-linux --goals` to measure all the pairs on one compiler.

## Fourth batch: 20 functions on preview 4

On Linux x86-64, preview 4 (`9e57822798fe`) proved 8 of these 20 with the default tactic alone. It proved none of the wrong versions. Nine right versions have a loop with no invariant, one has a `while` loop with no measure, and two have no loop and still don't prove.

```console
$ python3 rattle/benchmarks/everyday/run.py --compiler ~/rattle-x86_64-linux --threads 3 --goals --only add_to_all,cell_index,character_count,column_sum,count_ones,first_line_len,fiscal_quarter,flag_on,indent,is_power_of_two,join_bytes,key_length,matrix_times,percent_of,scale,split_bill,streak,timer_press,until_zero,wrap_add
...
everyday functions: 20
    8  proved by the default tactic alone
    -  proved with a language model's help: not measured
   12  not proved by the default tactic
         9  a loop with no invariant
         2  the tactic finds no proof
         1  `while` loops with no measure, so the tactic is not even tried
wrong versions: 20
    6  refused at a clause, with values that the tactic suggests
    2  refused at a clause, without values
   12  not proved, like the right version
    0  NOT PROVED, BUT NO CLAUSE IS REFUSED
    0  PROVED
```

AlxcBTW made this run at `4cdc3cb3e` on an EPYC 9B45, in a container with 8 processors and no network ([the whole output](https://github.com/rattle-foundation/rattle/pull/883#issuecomment-8147614663)). It is one run, and another job was running on the machine, so don't compare the seconds with the earlier batches. Each example gives the two results in `examples.json` when built with preview 4.

| Function | What it is for | Seconds | Right version | Wrong version | Mistake |
|---|---|---:|---|---|---|
| [`add_to_all`](functions/add_to_all/lib.rt) | Raises every price in a list by the same amount, as a shop does at the start of a year | 7 | no invariant | both unproved | Skips the last price |
| [`cell_index`](functions/cell_index/lib.rt) | Finds where a cell of a grid sits in the flat list that holds the grid, as a picture keeps its pixels | 5 | proved | without values | Multiplies the column by the width instead of the row |
| [`character_count`](functions/character_count/lib.rt) | Counts the characters of a text, for the "120 left" line under a text field | 5 | no invariant | both unproved | Counts bytes instead of characters |
| [`column_sum`](functions/column_sum/lib.rt) | Totals one column of a grid that is held as one flat list of cells, row after row | 5 | no invariant | both unproved | Always totals the first column |
| [`count_ones`](functions/count_ones/lib.rt) | Counts the flags that are on in a byte of settings, for a line such as "3 of 8 on" | 4 | no measure | both unproved | Misses the highest flag that is on |
| [`first_line_len`](functions/first_line_len/lib.rt) | Measures the first line of a text, for a table that shows only that line | 5 | no invariant | both unproved | Counts the line break as part of the line |
| [`fiscal_quarter`](functions/fiscal_quarter/lib.rt) | Says which quarter of its fiscal year a month falls in, for a report whose year starts in a chosen month | 5 | proved | with values | Numbers the quarters from 0 |
| [`flag_on`](functions/flag_on/lib.rt) | Reads one flag of a byte of settings, such as a display option that a user turned on | 5 | no proof | both unproved | Numbers the flags from 1 |
| [`indent`](functions/indent/lib.rt) | Measures how far a line is indented, for a formatter that has to put the line back | 5 | no invariant | both unproved | Counts spaces but not tabs |
| [`is_power_of_two`](functions/is_power_of_two/lib.rt) | Says whether a number of items is a power of two, for the sizes of buffers and of hash tables | 5 | no proof | both unproved | Says that 1 is not a power of two |
| [`join_bytes`](functions/join_bytes/lib.rt) | Puts two bytes together into the 16-bit number that they spell, the high byte first | 5 | proved | with values | Swaps the high and the low byte |
| [`key_length`](functions/key_length/lib.rt) | Measures the key of a `key=value` line, as a form reads one | 5 | no invariant | both unproved | Counts the `=` as part of the key |
| [`matrix_times`](functions/matrix_times/lib.rt) | Applies the turn that a screen keeps, a 2 by 2 matrix, to a point | 7 | proved | with values | Swaps `x` and `y` in the second row |
| [`percent_of`](functions/percent_of/lib.rt) | Says what percentage one number is of another, for a progress bar | 5 | proved | without values | Rounds up instead of down |
| [`scale`](functions/scale/lib.rt) | Multiplies every price in a list by the same number, as when a shop changes its prices by a factor | 5 | no invariant | both unproved | Leaves out the first price |
| [`split_bill`](functions/split_bill/lib.rt) | Splits a bill between the people at a table, for the line under the total | 5 | proved | with values | Loses the remainder |
| [`streak`](functions/streak/lib.rt) | Counts the readings at the start of a series that are there, up to the first gap | 5 | no invariant | both unproved | Goes on counting past a gap |
| [`timer_press`](functions/timer_press/lib.rt) | Says what a stopwatch does after a press of its button, for the label under it | 6 | proved | with values | A long press leaves a held stopwatch held |
| [`until_zero`](functions/until_zero/lib.rt) | Adds up the readings that come before the zero that ends a record | 5 | no invariant | both unproved | Skips a zero and goes on adding |
| [`wrap_add`](functions/wrap_add/lib.rt) | Adds a number to a clock value and turns over at the limit, as a time of day does at midnight | 5 | proved | with values | Takes the remainder before it adds |

## Third batch: 10 functions on preview 4

On Linux x86-64, preview 4 (`9e57822798fe`) proved 3 of these 10 with the default tactic alone. It proved none of the wrong versions. Five right versions need help with loops. Two more have no loops and still don't prove. The [preview 4 result for the earlier 20](https://github.com/rattle-foundation/rattle/issues/458#issuecomment-8122805838) is separate.

```console
$ python3 rattle/benchmarks/everyday/run.py --compiler ~/rattle-x86_64-linux --threads 3 --goals --only balanced_parens,caret_allows,carry_forward,copy_into,edit_layers,frame_size,heating_on,normalize_lines,shortest_turn,split_stereo
...
everyday functions: 10
    3  proved by the default tactic alone
    -  proved with a language model's help: not measured
    7  not proved by the default tactic
         5  a loop with no invariant
         2  the tactic finds no proof
wrong versions: 10
    3  refused at a clause, with values that the tactic suggests
    0  refused at a clause, without values
    7  not proved, like the right version
    0  NOT PROVED, BUT NO CLAUSE IS REFUSED
    0  PROVED
```

The two bodies, contract and example of each pair were fixed before the first run. The times below are from individual `--only` runs, two pairs at a time, three prover threads each. They aren't a speed comparison with the earlier runs.

| Function | What it is for | Seconds | Right version | Wrong version | Mistake |
|---|---|---:|---|---|---|
| [`balanced_parens`](functions/balanced_parens/lib.rt) | Checks nesting in a text field | 12 | no invariant | both unproved | Accepts `)(` because the counts match |
| [`caret_allows`](functions/caret_allows/lib.rt) | Checks a numeric version against a caret requirement | 11 | proved | with values | Accepts a later patch for `^0.0.3` |
| [`carry_forward`](functions/carry_forward/lib.rt) | Fills gaps in a series of readings | 10 | no invariant | both unproved | Forgets the reading after one gap |
| [`copy_into`](functions/copy_into/lib.rt) | Writes as much as fits at an offset | 10 | no invariant | both unproved | Overwrites the beginning of the buffer |
| [`edit_layers`](functions/edit_layers/lib.rt) | Sets selected visibility bits and reports which changed | 5 | no proof | both unproved | Sets bits outside the selection |
| [`frame_size`](functions/frame_size/lib.rt) | Reads the length of the first complete frame | 6 | no proof | both unproved | Rejects a second frame in the same buffer |
| [`heating_on`](functions/heating_on/lib.rt) | Keeps a thermostat from switching too often | 5 | proved | with values | Swaps the thresholds |
| [`normalize_lines`](functions/normalize_lines/lib.rt) | Converts CR, LF and CR LF to LF | 5 | no invariant | both unproved | Makes two line breaks out of CR LF |
| [`shortest_turn`](functions/shortest_turn/lib.rt) | Chooses the shorter turn between headings | 6 | proved | with values | Turns left on a half-turn tie |
| [`split_stereo`](functions/split_stereo/lib.rt) | Separates interleaved audio samples | 6 | no invariant | both unproved | Advances by one sample instead of one frame |

For `shortest_turn` the tactic suggested `start = 180, target = 0, clockwise = 180`. Only the first two are inputs. Running the two functions on them gave `Some(Right(180))` and `Some(Left(180))`. For `heating_on` the suggestions omit `was_on`. At 1 degree with thresholds 0 and 2, trying both settings shows the mistake: the wrong body flips the heating instead of leaving it alone.

| Function | Goals that stay open in the right version |
|---|---|
| `balanced_parens` | Increasing the depth without overflow, the early rejection and the final answer |
| `carry_forward` | The length, measured values, first missing reading and recurrence across a gap |
| `copy_into` | The contents, both for an offset beyond the end and after the copy. The count proves. |
| `edit_layers` | The selected and unselected bits. The mask of changes proves. |
| `frame_size` | Ruling out a complete two-byte header in the short-header branch of `payload` |
| `normalize_lines` | Relating the previous character to the spec, which looks ahead by a byte |
| `split_stereo` | The sizes and the two channel indices |

## First two batches: 20 functions on preview 3

On Linux x86-64, preview 3 (`5e4eded2ac55`) proved 9 of the first 20 with the default tactic alone. The following is the original run, before the third batch was added.

```console
$ python3 rattle/benchmarks/everyday/run.py --compiler ~/rattle-x86_64-linux --goals --threads 4
...
everyday functions: 20
    9  proved by the default tactic alone
    -  proved with a language model's help: not measured
   11  not proved by the default tactic
        10  a loop with no invariant
         1  `while` loops with no measure, so the tactic is not even tried
wrong versions: 20
    8  refused at a clause, with values that the tactic suggests
    1  refused at a clause, without values
   11  not proved, like the right version
    0  NOT PROVED, BUT NO CLAUSE IS REFUSED
    0  PROVED
```

"Alone" means that `proofs/` holds the one line that `cargo rattle new` writes, which turns on the default tactic, and no invariant, lemma or answer. Each function is proved as a library of its own. Some checks run only on a whole program ([what a yes says](../../../stack/cargo-rattle/README.md#prove-a-package)).

Seconds are elapsed time per pair, rounded by `run.py`. This includes building and running both examples and trying both proofs. These times come from one run with four prover threads.

| Function | What it is for | Seconds | Right version | Wrong version | Mistake |
|---|---|---:|---|---|---|
| [`checked_sum`](functions/checked_sum/lib.rt) | Totals prices in cents and reports overflow | 40 | no invariant | both unproved | Caps the sum at the largest `u32` |
| [`clamp`](functions/clamp/lib.rt) | Keeps a value between two limits | 28 | proved | with values | Compares with the lower limit twice |
| [`common_prefix`](functions/common_prefix/lib.rt) | Counts matching bytes at the start of two files | 37 | no invariant | both unproved | Includes the first byte that differs |
| [`count_words`](functions/count_words/lib.rt) | Counts the words of a text | 27 | no invariant | both unproved | Counts the spaces and adds 1 |
| [`day_of_year`](functions/day_of_year/lib.rt) | Finds the number of a day in its year | 27 | proved | with values | Forgets the leap day in every 400th year |
| [`first_index`](functions/first_index/lib.rt) | Finds the first row with a given ID | 22 | no invariant | both unproved | Keeps the last match |
| [`has_digit`](functions/has_digit/lib.rt) | Checks a password for an ASCII digit | 28 | no invariant | both unproved | Misses the digit 9 |
| [`hex_digit`](functions/hex_digit/lib.rt) | Reads one digit of a hexadecimal color code | 27 | proved | without values | Gives `a` the value 0 |
| [`is_sorted`](functions/is_sorted/lib.rt) | Checks that timestamps never go backwards | 29 | no invariant | both unproved | Rejects equal timestamps |
| [`largest`](functions/largest/lib.rt) | Finds the largest number of a list | 25 | no invariant | both unproved | Starts at 0 even if all numbers are negative |
| [`merge`](functions/merge/lib.rt) | Makes one sorted list out of two | 23 | no measure | both unproved | Forgets the end of the right list |
| [`next_track`](functions/next_track/lib.rt) | Advances through a playlist on repeat | 22 | proved | with values | Skips index 0 on wraparound |
| [`overlap_minutes`](functions/overlap_minutes/lib.rt) | Counts minutes shared by two bookings | 24 | proved | with values | Uses the later end |
| [`page_count`](functions/page_count/lib.rt) | Finds the fewest pages that fit all items | 22 | proved | with values | Drops a partly filled last page |
| [`parse_number`](functions/parse_number/lib.rt) | Reads a number from a text field | 23 | no invariant | both unproved | Takes an empty field for 0 |
| [`reverse_text`](functions/reverse_text/lib.rt) | Turns a text round, character by character | 26 | no invariant | both unproved | Turns the bytes round |
| [`round_dollars`](functions/round_dollars/lib.rt) | Rounds cents to the nearest dollar, ties up | 23 | proved | with values | Rounds 50 cents down |
| [`strip_spaces`](functions/strip_spaces/lib.rt) | Removes ASCII spaces from a pasted code | 22 | no invariant | both unproved | Also removes hyphens |
| [`to_clock`](functions/to_clock/lib.rt) | Turns seconds into hours, minutes and seconds | 21 | proved | with values | Counts whole hours again in the minutes |
| [`transfer`](functions/transfer/lib.rt) | Moves an amount from one account to another | 24 | proved | with values | Debits the payer before checking for room |

**How to read the results.** "With values" and "without values" mean that the right version proved and the tactic refused a clause of the wrong one. The values [are hints](../../../stack/cargo-rattle/PROVE-JSON.md#broken_by). Running both versions on the nine distinct inputs suggested for eight functions gave different answers in every case. For example, `page_count(1, 2)` needs one page and the wrong version gives zero. For `hex_digit` the tactic gave no values, but the call in [examples.json](examples.json) shows the mistake. The lowercase digit `f` gives 5 instead of 15.

"Both unproved" gives no evidence that the tactic spotted the mistake. In `merge` it never even tried a goal. Every pair still has an example where the answers differ. The runner checks both answers against [the recorded examples](examples.json) before counting the pair.

The first ten scored 4 of 10 on preview 2 (`af85f4ed9041`). The same four proved on preview 3. Of the second ten, the five without loops proved and the five with loops did not. The mix of functions affects the score.

### Why the other functions in the first two batches are not proved

| Function | Goals that stay open | What is missing |
|---|---|---|
| `checked_sum` | `fits` and `overflow` | How the running total and a failed addition relate to the sum of the whole list |
| `common_prefix` | `same` | That all the bytes before the current pair matched |
| `count_words` | the clause and the addition to `count` | How many words started in the part already read, and why the count fits |
| `first_index` | `first` and `miss` | That no earlier row held the ID |
| `has_digit` | both clauses | That no byte so far was a digit, and that the byte in hand is one of the password's |
| `is_sorted` | `ordered` | How the adjacent comparisons establish the order of every earlier pair |
| `largest` | `in_list` and `no_larger` | That `most` is in the list, and that no number so far is larger |
| `merge` | all 19 goals | A measure for each of three `while` loops. The tactic tries no goal until it has those measures |
| `parse_number` | all three clauses | What the digits so far spell |
| `reverse_text` | the clause | What the text so far is the reverse of |
| `strip_spaces` | the clause | That the text built so far contains exactly the bytes already read except ASCII spaces |

In nine of the ten functions with `for` loops, only contract clauses stay open. For example, `first_index` proves that the row it finds has the right ID, but the search needs to remember that no earlier row matched. Automatic loop bounds ([#443](https://github.com/rattle-foundation/rattle/issues/443)) could help with `count_words` and `merge`. Bounds alone would leave the other clauses open.

## The rules

`functions/NAME/` holds `lib.rt`, the function with its contract, the contract in words and one line on what it is for; `wrong.rt`, the same contract with a mistake in the body that a tired person could make; and `specs.antt` where the contract needs a word that Rattle doesn't have. There is no place for a proof. `run.py --keep DIR` leaves the packages that it makes in a folder, to try one by hand.

A contract is written before the prover runs on its function. After that it changes only if it says the wrong thing, never because it isn't proved, and each change is listed here with its reason:

- No contract and no body has changed. After the first run, comments in five folders were made more exact: that only ASCII spaces part words (`count_words`), that only ASCII digits count (`has_digit`, `parse_number`), which years `day_of_year` takes, and that turning bytes round is right for all ASCII and not only for English letters (`reverse_text`).
- Before any published run of the fourth batch, a review found that some right versions could overflow. `wrap_add`, `percent_of` and `cell_index` now work in `u64`, and the last two answer `None` for a result that does not fit. `column_sum` and `until_zero` answer `None` for a sum that does not fit. `matrix_times`, `add_to_all` and `scale` have a `requires` that rules the input out.

To add a function, commit its two bodies, its contract in words and its example before you run `run.py`. Ask of the contract: which wrong answer would it allow? `run.py --only NAME --goals` then says what stays open.

How `run.py` counts:

- A goal on which the tactic stops at a limit of its own, or that it never tries, is not proved. It is no refusal either: a wrong version beside a proved one needs a clause of its contract that the tactic tried and refused.
- `run.py` ends with 1 if a wrong version is proved, or if it is not proved and no clause of its contract is refused while the right version is proved. Either can mean that the contract is too weak.
- It ends with 2, and no numbers, if anything broke on the way: a contract that doesn't compile, a proof run that crashed, contradicts itself or says something that `run.py` doesn't know.

CI tests this command on every pull request against a stand-in for the compiler (`test_run.py`). The measurements above come from a manual run with the real package on one machine.

## Checking a spec against a second one

The first spec of `count_words` walks through the text with the same flag as the body, so a mistake in the idea of a word would be in both. [`spec-checks/src/CountWords.antt`](spec-checks/src/CountWords.antt) has a second spec without a flag: it splits the text at the four bytes that separate words and counts the pieces that aren't empty. `specs_agree` proves that both give the same number for every list of bytes. Which bytes separate words is the same choice in both.

This is a project of its own, so that `run.py` never puts the lemma into the package that it measures. `CountWords/First.antt` is a copy of [the first spec](functions/count_words/specs.antt), and CI compares the two files. CI also checks the proof (`antt-proofs`), and that it assumes nothing. By hand, with an unpacked Linux package:

```console
$ ~/rattle-x86_64-linux/antt check --no-cache rattle/benchmarks/everyday/spec-checks/src
```
