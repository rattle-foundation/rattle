#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# rattle.sh PACKAGE [CRATE...]: builds the crates of stack/ with the Rattle compiler, and runs their tests.
#
# test.sh does the same with rustc. This one is for the compiler that Rattle is: the stack is plain Rust that
# Rattle takes as it is (a .rs file is in the Rust dialect), so what rustc builds and Rattle refuses, or
# builds and runs differently, is a fault in one of them, and this finds it.
#
# PACKAGE is a folder with rattle (the compiler) and std/ (the standard library, built: core.rti,
# core.rtc, core.rtg and core.rts for each of its seven crates), as the unofficial packages of the compiler
# ship them. Nothing is proved: every build is --unproved, so run this in a sandbox and trust no result as a
# theorem. No Bazel and no network; Python 3.11 or newer writes each crate's test harness. A program that calls C needs
# a C compiler, `cc`. rustc (edition 2024) builds the crates a second time, only to list their tests. STACK_OUT names the folder for the outputs (default: a new one).
# STACK_JOBS (a positive integer, default 4) is how many crates run their tests side by side, STACK_TEST_TIMEOUT (default 60)
# the seconds that one test may take.
#
# On a Mac it makes and runs programs for Apple silicon. It needs a newer bash than macOS has, and `timeout`: run it as
# `$(brew --prefix)/bin/bash stack/rattle.sh PACKAGE` after `brew install bash coreutils`. std/ needs no core.rts there.
#
# For each crate, in the order of test.sh: its library, then its tests, then each test in a process of its
# own (by the harness of `cargo rattle test`, so that a test can start itself again), and the programs
# (src/main.rs) of the crates that have one. notes is also started and asked for /health.
# HTTP tests also read the proved texts outside src/. See http/test_root.rs.
#
# What does not pass yet is listed below, each with its reason. The list has to stay true in both directions:
# a crate or a test that fails and is not listed is an error, and one that is listed and passes is an error,
# so whoever fixes it also deletes its line. The exit status is 0 only when both hold.
set -uo pipefail
cd "$(dirname "$0")"

# With macOS's bash 3.2 it would end with exit status 0 and no test run.
if [ $((BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1])) -lt 404 ] || ! command -v timeout > /dev/null; then
  echo "rattle.sh: needs bash 4.4 or newer, and timeout (on a Mac: brew install bash coreutils)" >&2
  exit 2
fi

# ---- what does not pass yet: "crate|reason" or "crate::path::of::the_test|reason" ----------------------

# The tests that rustc's build of a crate has and Rattle's has not: "crate::path::of::the_test|reason". Most are
# under `#[cfg(panic = "unwind")]`, and Rattle's `panic` is "abort". The script compares the two lists of names
# (`--list`) of every crate whose tests it ran: a test that is missing and not here is an error, and so is one that
# is here and not missing. Whoever makes one work under Rattle deletes its attribute and its line.
KNOWN_LEFT_OUT=(
  "args::tests::help_and_the_version_exit_with_0_and_a_mistake_with_2|it starts a process"
  "ui::tests::html::translated_html_compiles_and_renders_back_to_the_same_page|it runs rustc or node on what it builds"
  "ui::tests::markup::a_misspelled_name_is_a_compile_error_at_the_markup|it runs rustc or node on what it builds"
  "ui::tests::props::a_missing_required_prop_is_a_compile_error_and_a_missing_optional_one_is_not|it runs rustc or node on what it builds"
  "ui::tests::registry::an_installed_fixture_compiles_and_renders|it runs rustc or node on what it builds"
  "ui::tests::editor::the_extension_formats_and_translates_with_the_real_program|it runs rustc or node on what it builds"
  "ui::tests::registry::a_link_put_in_place_after_the_check_is_seen_at_the_open|not built with Rattle: it uses links or a program"
  "ui::tests::registry::a_missing_components_folder_is_made_in_the_project_that_was_judged|not built with Rattle: it uses links or a program"
  "ui::tests::registry::the_program_keeps_each_name_on_its_line|not built with Rattle: it uses links or a program"
  "ws::tests::handshake::every_example_of_the_readme_checks_the_origin_before_it_takes_the_socket|it reads the README, outside src/"
  "ui_web::tests::the_lazy_browser_test_takes_a_result_with_its_token_only|it starts a program"
  "jobs::worker_tests::the_readme_holds_the_worker_that_is_tested|it reads the README, outside src/"
  "image::memory_tests::a_picture_made_wider_and_lower_takes_no_more_than_the_larger_of_the_two|it has a #[global_allocator], and the program that runs the tests sets one"
  "runtime::epoll::tests::an_event_is_laid_out_as_the_kernel_lays_it_out|the kernel's layout, checked with rustc's target"
  "runtime::tests::stop::a_held_stop_request_is_waited_for_and_does_not_end_the_program|it starts a process"
  "server::tests::a_thread_whose_handler_panicked_is_not_used_again|it catches a panic"
  "server::tests::h2::memory::requests_that_come_while_an_answer_waits_take_no_more_memory_than_the_open_streams|it counts memory with a #[global_allocator]"
  "load::tests::a_worker_that_panics_ends_the_run_and_is_counted|it catches a panic"
  "app::tests::a_program_that_does_not_end_is_stopped|it starts a program"
  "bindgen::tests::a_compiler_that_does_not_end_is_stopped_with_what_it_started|it starts a program"
  "bindgen::tests::a_program_calls_c_through_the_written_module|it runs rustc"
  "cbindgen::tests::a_c_program_calls_the_crate_through_the_header|it runs rustc"
  "rpc::form::tests::a_form_with_a_file_reaches_the_function_the_same_with_or_without_a_script|it runs node"
  "rpc::tests::a_client_build_holds_no_server_body|it runs rustc"
  "rpc::tests::memory::an_array_takes_memory_for_the_items_it_has_and_not_for_those_it_claims|it counts memory with a #[global_allocator]"
  "deploy::tests::the_login_folder_of_docker_is_new_and_for_its_owner_alone|it looks at a file's modes"
  "guide::tests::neon_live_prints_no_name_from_the_first_refusal|it starts a program or looks at its files' modes"
  "guide::tests::the_tls_test_keeps_its_private_keys_for_their_owner|it starts a program or looks at its files' modes"
  "tls::plaintext::proved::text_is_that_of_plaintext_rt|it reads a proved text outside src/"
  "tls::record::proved::text_is_that_of_record_rt|it reads a proved text outside src/"
  "tls::schedule::proved::text_is_that_of_schedule_rt|it reads a proved text outside src/"
  "tls::client_openssl::the_client_finishes_with_openssl_s_server_and_sends_lines_across_key_updates|it runs openssl"
  "tls::client_openssl::the_client_finishes_with_an_openssl_s_server_that_has_only_p256_without_a_retry|it runs openssl"
  "tls::client_openssl::the_client_that_sends_no_share_answers_the_retry_request_of_a_p256_only_openssl|it runs openssl"
  "tls::client_openssl::the_client_that_sends_no_share_answers_the_hello_retry_request_of_openssl|it runs openssl"
  "tls::client_openssl::the_client_finishes_with_an_openssl_s_server_that_has_only_x25519mlkem768|it runs openssl"
  "tls::client_openssl::the_client_finishes_with_an_openssl_s_server_that_has_only_x25519|it runs openssl"
  "tls::client_openssl::the_client_talks_to_an_openssl_s_server_that_has_only_aes_128_gcm|it runs openssl"
  "tls::connection_openssl::a_test_folder_is_new_and_never_one_that_is_there|it runs openssl"
  "tls::connection_openssl::a_peer_that_stops_reading_does_not_hold_the_write_past_its_end|it runs openssl"
  "tls::connection_openssl::openssl_has_the_hybrid_from_3_5_on|it runs openssl"
  "tls::connection_openssl::openssl_s_client_completes_the_handshake_and_gets_its_line_back|it runs openssl"
  "tls::connection_openssl::openssl_s_client_that_offers_aes_128_gcm_alone_completes_the_handshake_and_gets_its_line_back|it runs openssl"
  "tls::connection_openssl::openssl_s_client_with_aes_128_gcm_alone_answers_the_hello_retry_request|it runs openssl"
  "tls::connection_openssl::openssl_s_client_that_sends_a_p256_share_first_answers_the_hello_retry_request|it runs openssl"
  "tls::connection_openssl::openssl_s_client_with_the_hybrid_alone_completes_the_handshake_in_x25519mlkem768|it runs openssl"
  "tls::connection_openssl::openssl_s_client_that_sends_only_an_x25519_share_is_asked_for_the_hybrid_one|it runs openssl"
  "client::tests::tls::a_get_over_https_gives_the_file_for_each_kind_of_leaf_key|it runs openssl"
  "client::tests::tls::a_chain_with_an_intermediate_in_the_order_sent_is_accepted|it runs openssl"
  "client::tests::tls::a_chain_without_its_intermediate_is_not_trusted|it runs openssl"
  "client::tests::tls::a_stream_over_https_is_read_to_the_servers_close_notify|it runs openssl"
  "client::tests::tls::a_certificate_for_another_name_is_refused_with_its_own_text|it runs openssl"
  "client::tests::tls::a_root_that_is_not_the_servers_issuer_is_refused_with_its_own_text|it runs openssl"
  "client::tests::tls::an_expired_certificate_and_one_not_yet_valid_are_refused_with_their_own_text|it runs openssl"
  "client::tests::tls::nothing_of_the_request_is_sent_to_a_server_that_was_refused|it runs openssl"
  "client::tests::tls::a_connection_that_ends_without_close_notify_is_an_error_in_the_middle_of_the_body_and_after_all_of_it|it runs openssl"
  "client::tests::tls::a_stream_over_https_lasts_while_data_keeps_coming_and_each_read_waits_the_timeout|it runs openssl"
  "client::tests::tls::a_wss_echo_works_over_a_raw_pipe_of_s_server|it runs openssl"
  "client::tests::tls::a_wss_server_with_the_wrong_certificate_is_refused_before_the_upgrade_request_is_sent|it runs openssl"
  "app::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "assets::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "bindgen::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "cbindgen::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "deploy::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "docs::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "gpu::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "guide::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "load::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "ui::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "ui_pwa::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
  "vulkan::tests::the_program_ends_well_when_its_readers_have_gone|it runs rustc and the program it builds"
)

# The library does not build. Its dependents are not built either, and are not listed.
KNOWN_LIBRARY=(
  "lsp|Rattle's std has no std::os::unix::process::CommandExt"
)

# The library builds, but its tests do not.
KNOWN_TESTS_DO_NOT_BUILD=(
  "ui_state|tests::mapped passes \`&Mapped<User, str>\`, which Rattle refuses: this has no size"
)

# The test builds and runs, and fails.
KNOWN_TEST_FAILS=(
  "runtime::tests::executor::a_panic_fails_only_its_task|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "runtime::tests::executor::block_on_inside_block_on_is_refused|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "client::pool::tests::a_poisoned_idle_lock_is_recovered|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::head_errors_send_no_body|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::h2::the_server_answers_errors_as_over_http_1|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::asynch::a_streamed_response_gets_the_answer_of_the_thread_mode|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::asynch::a_head_request_gets_no_body_after_a_failure_past_the_head|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::asynch::a_panicking_handler_gets_500_and_the_server_keeps_serving|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::asynch::a_101_hands_the_socket_over_and_a_switch_that_cannot_be_served_is_refused|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::transport::a_connection_that_fails_to_set_up_is_closed_unanswered_counted_and_leaves_its_place|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "jobs::tests::a_queue_retries_failures_with_doubling_waits_and_shuts_down_gracefully|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "log::tests::a_writer_that_panics_is_a_lost_line_and_the_sink_goes_on|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "log::tests::a_5xx_is_an_error_line_and_a_panic_is_500_and_goes_on_to_the_server|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "middleware::tests::layers_see_a_404_and_a_405_and_a_panic_skips_them|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::bodies::a_handler_that_panics_gives_back_what_its_body_held|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::a_panicking_handler_gets_500|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::the_server_answers_over_a_real_socket_and_survives_a_panic|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::a_panicking_handler_closes_the_connection|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::a_streamed_body_that_fails_is_cut_with_no_end_and_the_connection_closes|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::a_failure_in_the_first_piece_gives_a_clean_500_not_a_cut_200|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "server::tests::switch::a_101_hands_the_socket_over_with_the_bytes_read_past_the_request|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "ui_live::tests::a_state_that_panics_while_it_is_dropped_ends_no_other_connection|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "ui_live::tests::a_handler_that_panics_ends_only_its_session|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "ui_live::tests::a_state_that_panics_while_it_is_dropped_ends_no_other_connection|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "metrics::tests::a_check_that_panics_fails_alone_and_runs_again_next_time|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "metrics::tests::requests_are_counted_and_timed_by_method_route_pattern_and_status|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "orm::tests::a_panic_in_a_transaction_rolls_it_back|a panic aborts the process under Rattle, so catch_unwind catches nothing"
  "orm::tests::suite::a_panic_in_a_transaction_of_the_embedded_database_rolls_it_back|a panic aborts the process under Rattle, so catch_unwind catches nothing"
)
# ---------------------------------------------------------------------------------------------------------

# folder:crate_name:dependencies (comma separated crate names), in build order: the list of test.sh
CRATES=()
while IFS=: read -r folder name deps; do CRATES+=("$folder:$name:$deps"); done < <(sed -n '/^CRATES=(/,/^)/p' test.sh | grep '"' | tr -d ' "')
# crypto calls foreign on Windows alone. On a Mac foreign holds the calls to AppKit and WebKit, which Rattle does not
# build yet (they need statics in `extern` blocks), so there crypto and the crates that use it are built without it.
if [ "$(uname -s)" = Darwin ]; then
  for i in "${!CRATES[@]}"; do
    [ "${CRATES[i]}" != crypto:crypto:foreign ] || CRATES[i]=crypto:crypto:
  done
fi

if [ $# -lt 1 ] || [ ! -x "$1/rattle" ] || [ ! -f "$1/std/std.rti" ]; then
  echo "usage: rattle.sh PACKAGE [CRATE...]   (PACKAGE holds rattle and std/)" >&2
  exit 2
fi
package=$(cd "$1" && pwd)
shift
for crate in "$@"; do
  for spec in "${CRATES[@]}"; do
    [[ ${spec%%:*} == "$crate" ]] && continue 2
  done
  printf 'rattle.sh: unknown crate %q\n' "$crate" >&2
  exit 2
done
want=" $* "

jobs_limit=${STACK_JOBS:-4}
if ! [ "$jobs_limit" -gt 0 ] 2>/dev/null; then
  echo "rattle.sh: STACK_JOBS must be a positive integer" >&2
  exit 2
fi

rattle=$package/rattle
std=$package/std
libraries=core,os,access,heap,global,alloc,std
out=${STACK_OUT:-$(mktemp -d "${TMPDIR:-/tmp}/stack.XXXXXXXX")} || exit 2
mkdir -p -- "$out" || exit 2
resolved=$(realpath -- "$out") || exit 2
# Command substitution strips trailing newlines, which can name a different directory.
if ! [ "$out" -ef "$resolved" ]; then
  echo "rattle.sh: could not resolve the output directory" >&2
  exit 2
fi
out=$resolved
mkdir -p "$out"/{lib,tests,run,log,harness,programs,rustc} || exit 2
here=$(pwd)

declare -A folder_of deps_of
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  folder_of[$name]=$folder
  deps_of[$name]=$deps
done

# On a Mac: the steps that read source take the target from #717 on, and an older compiler refuses it there. `object`
# and `link` make x86-64 alone, so `build` makes each program from the interfaces and bodies.
target=() mac=
if [ "$(uname -s)" = Darwin ]; then
  mac=yes
  if "$rattle" --print cfg --target arm64-macos > /dev/null 2>&1; then target=(--target arm64-macos); fi
fi
declare -A std_deps=([core]= [os]=,core [global]=,core [access]=,core,os [alloc]=,core,global [heap]=,core,os,access,alloc
  [std]=,core,os,access,heap,global,alloc)

# The interface options for a crate: the standard library's, and each direct dependency's from $2.
interfaces() {
  local name=$1 where=$2 dep
  for dep in core alloc std; do printf '%s\n' --interface "$std/$dep.rti" --codegen-interface "$std/$dep.rtc"; done
  for dep in ${deps_of[$name]//,/ }; do printf '%s\n' --interface "$where/$dep.rti" --codegen-interface "$where/$dep.rtc"; done
}

# The crates below one, in build order, without it.
below_seen=
below_walk() {
  local dep
  for dep in ${deps_of[$1]//,/ }; do below_walk "$dep"; done
  [[ " $below_seen " == *" $1 "* ]] || below_seen+=" $1"
}
below() { below_seen=; below_walk "$1"; local c; for c in $below_seen; do [ "$c" = "$1" ] || echo "$c"; done; }

# build_crate NAME ROOT WHERE [--tests]: interface, bodies and object of one crate into WHERE
build_crate() {
  local name=$1 root=$2 where=$3 tests=${4:-} dep
  local common=("${target[@]}" --library-crates "$libraries" --crate-name "$name" ${tests:+$tests})
  local opts=(); mapfile -t opts < <(interfaces "$name" "$out/lib")
  local exports=() lib; for lib in ${libraries//,/ }; do exports+=("$std/$lib.rtg"); done
  for dep in $(below "$name"); do exports+=("$out/lib/$dep.rtg"); done
  mkdir -p "$where"
  "$rattle" interface "${common[@]}" --output "$where/$name.rti" --codegen-output "$where/$name.rtc" "${opts[@]}" "$root" &&
  "$rattle" bodies "${common[@]}" --output "$where/$name.rtb" --export-output "$where/$name.rtg" "${opts[@]}" "$root" || return
  [ -z "$mac" ] || return 0
  "$rattle" object "${common[@]}" --output "$where/$name.rto" "$where/$name.rtb" "${exports[@]}" &&
  ln -sfn "$name.rto" "$where/$name.rts"
}

# link_program NAME ROOT DIRECT_DEPENDENCIES TESTS_CRATE_DIR: a program (or harness) crate NAME, linked to every crate below
link_program() {
  local name=$1 root=$2 direct=$3 tested=${4:-} dep lib
  local common=("${target[@]}" --library-crates "$libraries" --crate-name "$name") opts=() exports=() objects=() crates=() seen=
  for lib in core alloc std; do opts+=(--interface "$std/$lib.rti" --codegen-interface "$std/$lib.rtc"); done
  for lib in ${libraries//,/ }; do exports+=("$std/$lib.rtg"); objects+=("$std/$lib.rts"); done
  for lib in core os global access alloc heap std; do crates+=("$lib=$std/$lib.rti${std_deps[$lib]}"); done
  for dep in $direct; do
    local where=$out/lib; [ "$dep" = "$tested" ] && where=$out/tests
    opts+=(--interface "$where/$dep.rti" --codegen-interface "$where/$dep.rtc")
    for lib in $(below "$dep") "$dep"; do
      [[ " $seen " == *" $lib "* ]] && continue
      seen+=" $lib"
      where=$out/lib; [ "$lib" = "$tested" ] && where=$out/tests
      exports+=("$where/$lib.rtg"); objects+=("$where/$lib.rts")
      crates+=("$lib=$where/$lib.rti,core,alloc,std${deps_of[$lib]:+,${deps_of[$lib]}}")
    done
  done
  "$rattle" interface "${common[@]}" --output "$out/programs/$name.rti" --codegen-output "$out/programs/$name.rtc" "${opts[@]}" "$root" &&
  "$rattle" bodies "${common[@]}" --output "$out/programs/$name.rtb" --export-output "$out/programs/$name.rtg" "${opts[@]}" "$root" || return
  if [ -n "$mac" ]; then
    "$rattle" build --unproved --target arm64-macos --library-crates "$libraries" --crate-name "$name" \
      --output "$out/programs/$name" "${crates[@]}" "$name=$out/programs/$name.rti,core,alloc,std$(printf ',%s' $direct)"
    return
  fi
  "$rattle" object "${common[@]}" --output "$out/programs/$name.rto" "$out/programs/$name.rtb" "${exports[@]}" &&
  link_objects "$name" "${objects[@]}" "$out/programs/$name.rto"
}

# link_objects NAME OBJECTS...: the program. One that calls C is refused without an image, so
# for that one the C compiler first links an image with libc, as rattle/compiler/backend/abi/ffi/README.md says.
link_objects() {
  local name=$1 said; shift
  local link=("$rattle" link --unproved --library-crates "$libraries" --crate-name "$name" --output "$out/programs/$name")
  said=$("${link[@]}" "$@" 2>&1) && return 0
  case $said in
    *'needs an `--image`'*) ;;
    *) printf '%s\n' "$said"; return 1 ;;
  esac
  "$rattle" imports --crate-name "$name" --output "$out/programs/$name.imports.o" "$@" &&
  cc "$out/programs/$name.imports.o" -o "$out/programs/$name.image" &&
  "${link[@]}" --image "$out/programs/$name.image" "$@"
}

first_error() { grep -m1 '^error' "$1" | cut -c1-200; }
selected() { [ -z "${want// /}" ] || [[ $want == *" $1 "* ]]; }

# ---- the libraries, in order ------------------------------------------------------------------------------
echo "== libraries"
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  blocked=
  for dep in ${deps//,/ }; do
    [ "$(cat "$out/log/$dep.lib" 2>/dev/null)" = ok ] || blocked=$dep
  done
  if [ -n "$blocked" ]; then
    echo "blocked:$blocked" > "$out/log/$name.lib" || exit 2
    echo "  $folder: not built, since $blocked did not build"
    continue
  fi
  if build_crate "$name" "$here/$folder/src/lib.rs" "$out/lib" > "$out/log/$name.lib.log" 2>&1; then
    echo ok > "$out/log/$name.lib" || exit 2
    echo "  $folder: ok"
  else
    echo failed > "$out/log/$name.lib" || exit 2
    echo "  $folder: FAILED: $(first_error "$out/log/$name.lib.log")"
  fi
done

# rustc_crate NAME [--test]: the library of a crate, or its test program, built by rustc as test.sh builds them
rustc_crate() {
  local name=$1 dep flags=(--edition 2024 --cap-lints allow -C debuginfo=0 -L "$out/rustc")
  for dep in ${deps_of[$name]//,/ }; do flags+=(--extern "$dep=$out/rustc/lib$dep.rlib"); done
  if [ "${2:-}" = --test ]; then
    flags+=(--test -o "$out/rustc/$name-tests")
  else
    flags+=(--crate-type rlib -o "$out/rustc/lib$name.rlib")
  fi
  rustc "${flags[@]}" --crate-name "$name" "$here/${folder_of[$name]}/src/lib.rs"
}

# rustc_names NAME: the names of the tests of rustc's build, sorted, into log/NAME.rustc
rustc_names() {
  local name=$1 log=$out/log/$1
  rustc_crate "$name" --test > "$log.rustc.log" 2>&1 &&
  "$out/rustc/$name-tests" --list 2>> "$log.rustc.log" | sed -n 's/: test$//p' | LC_ALL=C sort > "$log.rustc.tmp" &&
  mv "$log.rustc.tmp" "$log.rustc"
}

# Rattle's `include_str!` reads nothing outside the folder of the crate's root, and the tests of these crates read
# files beside src/ (ui-web: hydrate.js). Their tests are built from a copy, whose root is lib.rs
# with a `#[path]` for each module, one folder above the crate: from there, what they read is inside.
copied_test_root() {
  local folder=$1 root=$out/roots/$1/test_root.rs
  mkdir -p "$out/roots/$folder/$folder"
  cp -R "$here/$folder/." "$out/roots/$folder/$folder/"
  # A file that `#[path]` loads owns its folder, as under rustc: `mod geo;` in src/tests.rs would then read
  # src/geo.rs, the library's module, and the tests of src/tests/geo.rs would be left out without a word. So the
  # copy names the file under the module's own folder.
  local parent child
  for parent in "$out/roots/$folder/$folder/src"/*/; do
    parent=${parent%/}
    child=${parent##*/}
    [ -f "$parent.rs" ] && grep -qE "^(pub(\(crate\))? )?mod $child;" "$here/$folder/src/lib.rs" || continue
    awk -v dir="$child" -v at="$parent" '/^(pub(\(crate\))? )?mod [a-z0-9_]+;/ { name = $NF; sub(";\r?$", "", name)
      if ((getline line < (at "/" name ".rs")) >= 0) printf "#[path = \"%s/%s.rs\"] ", dir, name } { print }' "$here/$folder/src/$child.rs" > "$parent.rs"
  done
  # (lib.rs takes ui.js with include_str!, which is looked for beside the root that is written here)
  [ "$folder" != ui-web ] || cp "$here/ui-web/src/ui.js" "$out/roots/ui-web/"
  awk -v dir="$folder/src" '/^(pub(\(crate\))? )?mod [a-z0-9_]+;/ { name = $NF; sub(";", "", name)
    printf "#[path = \"%s/%s.rs\"]\n", dir, name } { print }' "$here/$folder/src/lib.rs" > "$root"
  echo "$root"
}

# ---- one crate's tests: build with --tests, list, build the harness, run each test -----------------------
run_crate() {
  local folder=$1 name=$2 deps=$3 id test expected text status reason passed=0 failed=0
  local log=$out/log/$name root=$here/$folder/src/lib.rs
  [ "$folder" != http ] || root=$here/http/test_root.rs
  case $folder in crypto|ui-web) root=$(copied_test_root "$folder") ;; esac
  [ "$(cat "$out/log/$name.lib")" = ok ] || { echo "no library" > "$log.tests"; return; }
  if ! build_crate "$name" "$root" "$out/tests" --tests > "$log.tests.log" 2>&1; then
    echo "failed to build" > "$log.tests"; first_error "$log.tests.log" >> "$log.tests"; return
  fi
  local opts=(); mapfile -t opts < <(interfaces "$name" "$out/lib")
  if ! "$rattle" test-list "${target[@]}" --library-crates "$libraries" --crate-name "$name" --tests --output "$log.list" "${opts[@]}" "$root" > "$log.list.log" 2>&1; then
    echo "failed to list" > "$log.tests"; first_error "$log.list.log" >> "$log.tests"; return
  fi
  # The harness of `cargo rattle test`, which also reads the arguments that a test starting itself gives.
  if ! python3 -c 'import importlib.machinery as m, sys
rattle = m.SourceFileLoader("cargo_rattle", "cargo-rattle/cargo-rattle").load_module()
tests = rattle.parse_test_list(open(sys.argv[1], encoding="utf-8").read())
open(sys.argv[2], "w", encoding="utf-8", newline="\n").write(rattle._harness_text(False, tests))' \
      "$log.list" "$out/harness/$name.rt" 2> "$log.harness.log" ||
    ! link_program "${name}_tests" "$out/harness/$name.rt" "$name" "$name" > "$log.harness.log" 2>&1; then
    echo "failed to link the harness" > "$log.tests"; first_error "$log.harness.log" >> "$log.tests"; return
  fi
  : > "$log.results"
  while read -r id test expected text; do
    if [ "$expected" = ignored ]; then echo "ignored $test" >> "$log.results"; continue; fi
    status=0
    { timeout "${STACK_TEST_TIMEOUT:-60}" "$out/programs/${name}_tests" "$id" < /dev/null > "$log.$id.out" 2>&1; } 2> /dev/null || status=$?
    reason=
    case $status in
      50) ;;
      132) reason=panicked ;;
      133) reason="ran out of room" ;;
      124) reason="timed out" ;;
      51) reason="returned an error" ;;
      *) reason="status $status" ;;
    esac
    # #[should_panic]: a panic passes, and with a text, the text has to be in the message (the text is in hexadecimal)
    if [ "$expected" = panics ]; then
      if [ $status = 132 ] && grep -qF -- "$(printf "$(sed 's/../\\x&/g' <<< "$text")")" "$log.$id.out"; then reason=; else reason=${reason:-"did not panic"}; fi
    fi
    if [ -z "$reason" ]; then echo "ok $test" >> "$log.results"; else echo "FAILED $test: $reason" >> "$log.results"; fi
  done < "$log.list"
  rustc_names "$name"
  echo ran > "$log.tests"
}

# The libraries that rustc needs for the tests' names: the selected crates and everything below them.
rustc_needs=" "
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  selected "$folder" || continue
  for dep in $(below "$name") "$name"; do rustc_needs+="$dep "; done
done
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  # (a name of an earlier run in the same STACK_OUT must not stand in for one of this run)
  rm -f -- "$out/log/$name.rustc" "$out/rustc/lib$name.rlib"
  [[ $rustc_needs == *" $name "* && $(cat "$out/log/$name.lib") == ok ]] || continue
  rustc_crate "$name" > "$out/log/$name.rustc.lib.log" 2>&1
done

echo "== tests"
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  selected "$folder" || continue
  run_crate "$folder" "$name" "$deps" &
  # a few at a time
  while [ "$(jobs -rp | wc -l)" -ge "$jobs_limit" ]; do wait -n; done
done
wait

# ---- programs ---------------------------------------------------------------------------------------------
echo "== programs"
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  selected "$folder" || continue
  [ -f "$folder/src/main.rs" ] || continue
  [ "$(cat "$out/log/$name.lib")" = ok ] || continue
  direct="$name ${deps//,/ }"
  if link_program "${name}_main" "$here/$folder/src/main.rs" "$direct" > "$out/log/$name.main.log" 2>&1; then
    echo ok > "$out/log/$name.main"; echo "  $folder: built"
  else
    echo failed > "$out/log/$name.main"; echo "  $folder: FAILED: $(first_error "$out/log/$name.main.log")"
  fi
done

# notes: start it and ask for /health
if [ "$(cat "$out/log/notes.main" 2>/dev/null)" = ok ]; then
  port=$((20000 + RANDOM % 20000))
  NOTES_DB="$out/run/notes.db" "$out/programs/notes_main" "127.0.0.1:$port" > "$out/log/notes.run" 2>&1 &
  server=$!
  answer=
  for _ in $(seq 1 50); do
    if exec 3<> "/dev/tcp/127.0.0.1/$port" 2> /dev/null; then
      printf 'GET /health HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n' >&3
      answer=$(timeout 5 cat <&3); exec 3>&-
      break
    fi
    sleep 0.1
  done
  kill "$server" 2> /dev/null; wait "$server" 2> /dev/null
  if [[ $answer == "HTTP/1.1 200 OK"* && $answer == *$'\r\n\r\nok' ]]; then echo "  notes: answers GET /health"; echo ok > "$out/log/notes.smoke"
  else echo "  notes: FAILED to answer GET /health: ${answer:0:80}"; echo failed > "$out/log/notes.smoke"; fi
fi

# ---- the verdict ------------------------------------------------------------------------------------------
echo "== results"
problems=0
problem() { echo "ERROR: $*"; problems=$((problems + 1)); }
listed() { local entry; for entry in "${@:2}"; do [ "${entry%%|*}" = "$1" ] && { echo "${entry#*|}"; return 0; }; done; return 1; }

printf '%-14s %-9s %-26s %s\n' crate library tests "passed/failed"
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  selected "$folder" || continue
  IFS= read -r lib < "$out/log/$name.lib" || exit 2
  tests=$(head -1 "$out/log/$name.tests" 2> /dev/null || echo "-")
  counts=-
  if reason=$(listed "$name" "${KNOWN_LIBRARY[@]}"); then
    [ "$lib" = failed ] || problem "$name: listed in KNOWN_LIBRARY, but its library is $lib: delete the line if it builds ($reason)"
  else
    # In a run of every crate, one that is blocked by another is no news: the one below is judged on its own. A run of
    # named crates judges those alone, so there it is an error: nothing of the crate was tested.
    [ "$lib" = failed ] && problem "$name: the library does not build and is not listed: $(first_error "$out/log/$name.lib.log")"
    [[ -n ${want// /} && $lib == blocked:* ]] && problem "$name: not built, since ${lib#blocked:} did not build, so no test of it ran"
  fi
  # The one below is not judged when it was not asked for. Without this, `rattle.sh PACKAGE guide` passed with
  # nothing of the guide built.
  below_failed=$name
  below_status=$lib
  while [[ $below_status == blocked:* ]]; do
    below_failed=${below_status#blocked:}
    IFS= read -r below_status < "$out/log/$below_failed.lib" || exit 2
  done
  if [ "$below_failed" != "$name" ] && ! selected "${folder_of[$below_failed]}" && ! listed "$below_failed" "${KNOWN_LIBRARY[@]}" > /dev/null; then
    problem "$name: not built, since ${folder_of[$below_failed]} does not build: $(first_error "$out/log/$below_failed.lib.log")"
  fi
  if [ "$lib" = ok ]; then
    if reason=$(listed "$name" "${KNOWN_TESTS_DO_NOT_BUILD[@]}"); then
      [ "$tests" = ran ] && problem "$name: the tests build and run now: delete it from KNOWN_TESTS_DO_NOT_BUILD ($reason)"
    else
      [ "$tests" = ran ] || problem "$name: the tests did not run and the crate is not listed: $(sed -n 2p "$out/log/$name.tests" 2> /dev/null)"
    fi
  fi
  if [ "$tests" = ran ] && [ ! -f "$out/log/$name.rustc" ]; then
    problem "$name: rustc did not list its tests: $(first_error "$out/log/$name.rustc.lib.log")$(first_error "$out/log/$name.rustc.log")"
  elif [ "$tests" = ran ]; then
    missing=$(LC_ALL=C comm -13 <(awk -v crate="$name::" '{ t = $2; if (index(t, crate) == 1) t = substr(t, length(crate) + 1); print t }' \
      "$out/log/$name.list" | LC_ALL=C sort) "$out/log/$name.rustc")
    while read -r test; do
      [ -z "$test" ] || listed "$name::$test" "${KNOWN_LEFT_OUT[@]}" > /dev/null ||
        problem "$name::$test is a test of rustc's build and not of Rattle's, and is not in KNOWN_LEFT_OUT"
    done <<< "$missing"
    for entry in "${KNOWN_LEFT_OUT[@]}"; do
      test=${entry%%|*}
      [[ $test == "$name"::* ]] || continue
      grep -qxF -- "${test#"$name"::}" <<< "$missing" || problem "$test is in KNOWN_LEFT_OUT and is not left out: delete the line"
    done
  fi
  if [ "$tests" = ran ]; then
    p=$(grep -c '^ok ' "$out/log/$name.results"); f=$(grep -c '^FAILED ' "$out/log/$name.results"); counts="$p/$f"
    while read -r line; do
      test=${line#FAILED }; test=${test%%: *}
      listed "$test" "${KNOWN_TEST_FAILS[@]}" > /dev/null || problem "$test fails and is not listed (see $out/log/$name.results)"
    done < <(grep '^FAILED ' "$out/log/$name.results")
    for entry in "${KNOWN_TEST_FAILS[@]}"; do
      test=${entry%%|*}
      [[ $test == "$name"::* ]] || continue
      if grep -qF "ok $test" "$out/log/$name.results"; then problem "$test passes now: delete it from KNOWN_TEST_FAILS"
      elif ! grep -qF "FAILED $test: " "$out/log/$name.results"; then problem "$test is listed but is not one of the crate's tests"; fi
    done
  fi
  printf '%-14s %-9s %-26s %s\n' "$folder" "${lib/blocked:/blocked by }" "${tests:0:26}" "$counts"
done
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  selected "$folder" || continue
  [ -f "$out/log/$name.main" ] && [ "$(cat "$out/log/$name.main")" != ok ] && problem "$name: the program does not build"
done
[ -f "$out/log/notes.smoke" ] && [ "$(cat "$out/log/notes.smoke")" != ok ] && problem "notes does not answer GET /health"
if [ $problems -ne 0 ]; then echo "rattle.sh: $problems problem(s); outputs are in $out"; exit 1; fi
echo "rattle.sh: everything is as listed (outputs: $out)"
