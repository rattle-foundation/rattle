# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# False variants of the program, each of which its theorem has to refuse. `here`, `edit` and `fails` are those of
# tests/programs/variants.sh.

# `specs.open_file` means something only while no proof sees that it owns nothing. AnTT keeps it shut outside its module,
# and this checks the text of both crates: nothing unfolds anything, and the definition is still a shut one.
check_seal() {
    local found
    if found=$(grep -rnE '^([^-]|-[^-])*unfold' --include='*.antt' --include='*.rt' "$here/sum" "$here/winapi"); then
        echo "a crate unfolds a definition: $found"
        return 1
    fi
    if ! grep -qxF 'pub open_file {𝓁} : (handle : ℕ) → Formula {𝓁}' "$here/winapi/specs/Handles.antt"; then
        echo 'open_file is no longer a plain definition'
        return 1
    fi
}

# after_closing FUNCTION VARIABLE calls the function once more after `CloseHandle`. The proof that it adds passes on all
# that `main` still holds then, so only the right to use the file is missing.
after_closing() {
    local step="$1-$2*" closing='let _closed = unsafe { CloseHandle(file) };'
    local rest='abbrev pub main-CloseHandle-_closed*-rest' next='  pub read_all-ReadFile* :'
    local proof="  pub main-$step : (e : Entry needs.main-subject) → needs.main-$step-goal e
  main-$step e _ _ _ _ _ _ = record {
    kept = emp;
    gives = λ _ _. by do
      begin [ \"alive\", \"known\", \"rest\" ]
      have [] [ \"kept\" ] itself
      finish [ \"alive\", \"rest\", \"kept\" ] itself;
    takes = λ _ _ _ _. by do
      begin [ \"alive\", \"known\", \"file\", \"kept\" ]
      have [] [ \"rest\" ] itself
      finish [ \"alive\", \"known\", \"rest\" ] (mono itself (choosing _ nil (mono (observed_mono λ _ _. (tt, tt)) itself)));
  }
"

    edit sum/src/main.rt "$closing" "$closing let $2 = unsafe { $1(file) };"
    edit sum/proofs/Invariants.antt 'closed*-ensures = λ _. ⊤;' "closed*-ensures = λ _. ⊤; $step-ensures = λ _. ⊤;"
    edit sum/proofs/Invariants.antt "$rest" "abbrev pub main-$step-rest {𝓁} : ⦃D : Declarations⦄ → RestAfterCall (main-contract {𝓁})
main-$step-rest _ _ _ = ftrue

$rest"
    edit sum/proofs/Handles.antt "$next" "$proof
$next"
}

check_sum() {
    local source=sum/src/main.rt

    check_seal

    edit $source 'sum ≡ total + specs.sum bytes.now }' 'sum ≡ specs.sum bytes.now }'
    fails sum 'a sum that forgets the total' '`add_all`' 'goal returns-clause-fits'

    edit $source '&mut buffer, 4096,' '&mut buffer, 4097,'
    fails sum 'reading more bytes than the buffer has' '`read_all`' 'goal ReadFile-requires' 'count = 4097'

    edit $source '&mut count, 0)' '&mut count, 1)'
    fails sum 'an overlapped argument that is not null' '`read_all`' 'goal ReadFile-requires' 'overlapped = 1'

    # Its goal is `read_all-ReadFile*`, and the others' names are in the messages.
    edit $source 'ReadFile(file,' 'ReadFile(4,'
    fails sum 'reading a number that CreateFileW did not give' sum/proofs/Handles.antt 'args.file ≡' '`4 ≡ number_of'

    after_closing CloseHandle _again
    fails sum 'closing twice' 'main-CloseHandle-_again*' open_file

    after_closing read_all _late
    fails sum 'reading after closing' 'main-read_all-_late*' open_file

    edit sum/proofs/Handles.antt 'opened {handle} is_open =' $'unfolding open_file\nopened {handle} is_open ='
    fails sum 'a proof that opens `open_file`' '`open_file` cannot be unfolded here'
}
