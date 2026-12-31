# Rattle against Rust: a benchmark anybody can run again

This folder measures how long a build takes, how fast the program runs, how big it is and how long the proof takes, for Rattle and for `rustc`, on the programs below. Each program uses the same `.rs` file for both compilers. The page "How fast is Rattle compared to Rust?" on the website is made from its results.

```sh
tar -xf rattle-x86_64-linux.tar.xz
bash run.sh rattle-x86_64-linux out --runs 20
```

`run.sh` needs Docker and four processors that nothing else uses. It builds the container from `Dockerfile` (current stable Rust, `perf`, Python), runs `bench.py`, and writes `out/results.json` (every sample), `out/tables.txt` and `out/speed.html`.

| File | What it is |
|---|---|
| `bench.py` | The measuring: builds, sizes, run times, allocator diagnostics, proofs. One command at a time, the order shuffled in every round, a warm-up first |
| `gen.py` | The input files, from fixed seeds |
| `report.py` | `results.json` to tables, or to the tables of the web page |
| `test_bench.py`, `test_report.py`, `test_rust.py` | Driver checks, report tests on made-up results and generated input checks |
| `programs/` | The programs below, `hello` for sizes, and `wordcount_fx` and `wordcount_sip` for diagnostics |
| `proofs/spikes/` | A package with two functions that have contracts, one with a loop invariant |

The original eight are `sha256`, `sieve`, `matmul`, `nbody`, `sort`, `wordcount`, `binary_trees` and `numbers`.
The default run also includes these programs. To run a subset, pass `--only csv_sales,lz77,glob_match,par_sort` and `--stages builds,sizes,run,debug` to skip diagnostics and proofs.

| Program | Input at the default scale | What it checks or prints |
|---|---|---|
| `csv_sales` | 1 million orders with quoted commas, quotes and newlines in notes | Total cents for each of eight regions |
| `lz77` | 400,000 HTTP log records | LZ77 round trip, original and compressed sizes and a rolling checksum |
| `glob_match` | 600,000 ASCII paths | Count and sum of line numbers selected by four wildcard rules (`*` can cross directories) |
| `par_sort` | 4 million millisecond timestamps | Four worker threads sort chunks, then the main thread merges, checks order and prints the count and a position-weighted checksum |
| `json_query` | 120,000 JSON replies with four downloads each | Count and total bytes of completed downloads |
| `http_headers` | 400,000 bodyless HTTP/1.1 requests | Request counts by host and method in sorted order |
| `ini_merge` | 4,000 service sections with 32 defaults and 17 local entries each | Number of effective settings and sum of numeric values by key |
| `formula` | 250,000 postfix formulas over three cell values | Sum of results before and after a cell edit |
| `huffman` | 2 million readings from a skewed 16 symbol alphabet | Payload bits, restored count and checksum after a byte comparison |
| `delta_rle` | 3 million cumulative 32 bit meter readings | Restored count, packed byte count and final meter value |
| `invoice_sort` | 500,000 invoices with a customer, due day and balance in cents | Customer count and position weighted checksum of invoice numbers |
| `radix_sort` | 2 million IPv4 source addresses from 256 subnets | Distinct address count, busiest address and packet count, sorted checksum |
| `merge_logs` | Eight sorted service logs with 50,000 events each | Merged count, service switches and position weighted event checksum |
| `lru_cache` | 3 million page references with a changing hot set | Hits and misses for a cache of 4,096 pages |
| `routes` | 80,000 junctions with a connected ring and three extra roads per junction | Longest shortest distance and sum of distances weighted by junction |
| `inverted_index` | 60,000 documents of 24 terms and 1,000 two term queries | Distinct document matches and sum of matching document numbers across queries |
| `line_diff` | A 3,200 line file and a revision with insertions and deletions | Counts and sums of line numbers for a shortest edit script |
| `utf8_words` | 1 million UTF-8 words with mixed scripts and separators | Whitespace separated word count, scalar count in words and longest word in scalars |
| `lu_solve` | A 480 by 480 strictly diagonally dominant resistance matrix and voltage vector | Weighted sum of mesh currents rounded to microamps |
| `sobel` | A 2,400 by 3,200 grayscale scan with a page border, text bars and noise | Strong edge count and bounding box, excluding the outer pixel ring |
| `fft` | 512 frames of 1,024 signed samples at 8,192 Hz with a shared twiddle table | Frame count and position weighted sum of peak frequencies in Hz |
| `prefix_trie` | 80,000 dictionary entries and 30,000 sequences of typed prefixes | Query count, misses and sum of matching dictionary entries |

For warm-ups and timed runs, every build of `par_sort` uses the first four CPUs in the sorted list of allowed CPUs, or all of them if fewer are available. Each other program uses just the first CPU. The run table reports the CPU count for `par_sort`. In `results.json`, `environment.program_cpus` lists the CPU IDs for each program. With `--no-pin` the runner leaves affinity unchanged and records `null` for each program.

What it records: wall clock and CPU time (user plus system) of every run, from `wait4`. It does not record memory: Linux gives a child the peak of the process that started it, so a small program would show the script's. `perf stat` counts instructions and cycles too where the machine lets a program read the processor's counters; virtual machines often don't, and then only time is recorded, and the results file says so. Rust is built the way a user would (`cargo build`, `cargo build --release`) and with the flags the page names. Rattle is built with `rattle build --unproved` and with `-O3`; the proof is timed on its own, with `cargo-rattle prove`. A refused proof stops the script, like a failed build or run.

What is compared, and when:

- Before the builds are timed, all seven builds of every program (the two plain `rustc` builds too) run on a small input, and the script stops if two outputs differ.
- Before timing execution, all variants in that stage must agree on the answer for its input. Every warm-up and measured run must then exit successfully and print those exact bytes. The child's writes to a temporary file are timed; creating and reading the file and comparing the bytes are not.
- "The fastest Rust" in the tables is the fastest of all five Rust builds whose run time is measured, the one with LTO included. The tables say which one it was. If a selected program lacks a time for any of those builds or for Rattle, `report.py` names the missing measurement instead of leaving out the program or the build.
- A ratio counts as a difference only when it is more than 10 percent away from 1 and also farther than the spread of both numbers in its row (`NO_DIFFERENCE` in `report.py`). The spread is the larger distance of the middle half of the runs from the median.
- By default the proof is timed for `hello`, `spikes`, `sha256`, `nbody` and `wordcount`; the page names the programs that were not tried (`--proof-subjects ""` times all of them).

`report.py` writes tables and the facts that follow from the numbers by a rule. It does not explain them: a reason (the allocator, a hash function, machine code) is written by hand next to the numbers that carry it, for the run that is published. `test_report.py` checks that on made-up results, with the standard library only: `python3 -m unittest discover -s rattle/benchmarks/rust -p 'test_*.py'`. CI runs it on every pull request.

`results/` holds one run of the original eight: `results.json` with every sample, and `tables.txt`. It is the Rattle preview 3 package (commit
`5e4eded2ac55`) on an AMD EPYC 9B45 virtual machine, processors 60 to 63, 20 runs and 5 proofs of each package; the file
records the versions, the processor and the load of the first start. The builds with mimalloc and the proofs come from a
second start on the same machine a few minutes later (`diag_proof_run` in the file), because a mimalloc build failed in
the first. For that second start the file has no load, no version of mimalloc (`mimalloc_lock`) and no output of those
builds (`outputs`).

## Proved programs

`proved/` holds each of the original eight programs a second time, as plain Rattle (`.rt`) with its safety proved by
`cargo-rattle prove`: no out-of-bounds index and no overflow, with no run-time check left in the program. The
algorithm is the one of `programs/NAME.rs`. What I changed to make a proof go through is small: `wrapping_add` where
a counter or a sum may wrap by design, `MaybeNan<f64>` for the floats (what `f64` is in the Rust dialect), a limit
on an input that the `.rs` file takes without one (for example `n < 2^32`), an early `exit(2)` on input the `.rs`
file would panic on, and `#[derive(Drop)]` where the plain dialect asks for it. Only `sieve`, `sort` and `matmul`
need a loop invariant (`proofs/Invariants.antt`).

`proved/expert/` has the original eight programs written the way an expert would write them for speed in safe Rust:
iterators, `chunks_exact`, `split_at_mut`, a hasher of their own, no `get_unchecked`.

`proved/run_proved.py build` proves every package, builds its verdict again with `-O3` (`cargo-rattle prove`
makes a build without `-O3`), and builds the other variants; `run` checks that every variant prints the same
bytes and times them in shuffled rounds on one processor.

The numbers of a run are not in this commit yet. Until they are, nothing here says that a proof makes a program faster.
