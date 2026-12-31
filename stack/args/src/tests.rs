// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use std::ffi::OsStr;
#[cfg(any(unix, windows))]
use std::ffi::OsString;

use crate::{Arg, Command, Matches, Stop};

fn tool() -> Command {
    Command::new("tool")
        .about("Copies files.")
        .version("1.2.0")
        .arg(Arg::flag("verbose").short('v').repeated().help("say more"))
        .arg(Arg::flag("force").short('f'))
        .arg(Arg::option("jobs", "N").short('j').default("4").help("at once"))
        .arg(Arg::option("exclude", "NAME").short('x').repeated())
        .arg(Arg::option("log", "FILE").os())
        .arg(Arg::positional("SOURCE").required().repeated().os())
        .arg(Arg::positional("TARGET").required().os())
}

fn parse(command: &Command, line: &str) -> Result<Matches, Stop> {
    command.parse(line.split_whitespace())
}

fn ok(line: &str) -> Matches {
    parse(&tool(), line).unwrap_or_else(|stop| panic!("{line}: {stop:?}"))
}

/// The first line of the error.
fn fails(command: &Command, line: &str) -> String {
    match parse(command, line) {
        Err(Stop::Error(text)) => text.lines().next().unwrap_or_default().to_string(),
        other => panic!("{line}: {other:?}"),
    }
}

#[test]
fn flags_are_long_short_or_clustered_and_counted() {
    let m = ok("--verbose a b");
    assert_eq!((m.flag("verbose"), m.flag("force"), m.count("verbose")), (true, false, 1));
    let m = ok("-vfv -v a b");
    assert_eq!((m.count("verbose"), m.flag("force")), (3, true));
}

#[test]
fn an_option_takes_its_value_in_every_written_form() {
    for line in ["--jobs 8 a b", "--jobs=8 a b", "-j 8 a b", "-j8 a b", "-j=8 a b", "-fj8 a b", "-fj 8 a b"] {
        let m = ok(line);
        assert_eq!(m.value("jobs"), Some("8"), "{line}");
        assert_eq!(m.get::<u32>("jobs"), Ok(Some(8)), "{line}");
        assert_eq!(m.os_values("SOURCE"), ["a"], "{line}");
    }
    assert!(ok("-fj8 a b").flag("force"));
    assert_eq!(ok("--jobs= a b").value("jobs"), Some(""));
    assert_eq!(ok("--jobs=a=b a b").value("jobs"), Some("a=b"));
    assert_eq!(ok("-j -5 a b").value("jobs"), Some("-5"), "a word that is no declared option is a value");
    assert_eq!(ok("--jobs=--force a b").value("jobs"), Some("--force"));
    assert_eq!(ok("--jobs - a b").value("jobs"), Some("-"));
}

#[test]
fn defaults_apply_only_when_the_line_says_nothing() {
    let m = ok("a b");
    assert_eq!((m.value("jobs"), m.count("jobs"), m.flag("jobs")), (Some("4"), 0, false));
    assert_eq!(m.value("log"), None);
    assert_eq!(m.values("exclude"), Vec::<&str>::new());
}

#[test]
fn a_repeated_option_keeps_each_value_in_order() {
    let m = ok("-x one --exclude two -xthree a b");
    assert_eq!(m.values("exclude"), ["one", "two", "three"]);
    assert_eq!(m.value("exclude"), Some("three"));
}

#[test]
fn a_repeated_argument_leaves_the_required_ones_after_it() {
    let m = ok("a b c d");
    assert_eq!((m.os_values("SOURCE"), m.os_value("TARGET")), (vec![OsStr::new("a"), OsStr::new("b"), OsStr::new("c")], Some(OsStr::new("d"))));
    assert_eq!(fails(&tool(), "a"), "tool: missing <TARGET>: add it");
    assert_eq!(fails(&tool(), ""), "tool: missing <SOURCE>: add it");
}

#[test]
fn nothing_after_two_dashes_is_an_option() {
    let m = ok("-- --force -j -- b");
    assert_eq!(m.os_values("SOURCE"), ["--force", "-j", "--"]);
    assert_eq!((m.flag("force"), m.value("jobs")), (false, Some("4")));
    assert_eq!(ok("- b").os_values("SOURCE"), ["-"], "a lone dash is an argument");
}

#[test]
fn a_forgotten_value_is_not_taken_from_the_next_option() {
    let want = "tool: --jobs needs a value: write --jobs N, or --jobs=N if it starts with `-`";
    for line in ["a b --jobs", "a b -j", "--jobs --force a b", "-j -f a b", "--jobs -- a b", "--jobs --jobs=2 a b", "-fj"] {
        assert_eq!(fails(&tool(), line), want, "{line}");
    }
}

#[test]
fn each_mistake_says_what_to_write() {
    let t = tool();
    assert_eq!(fails(&t, "--forse a b"), "tool: unknown option --forse: did you mean --force?");
    assert_eq!(fails(&t, "--froce a b"), "tool: unknown option --froce: did you mean --force?");
    assert_eq!(fails(&t, "--excl=1 a b"), "tool: unknown option --excl: did you mean --exclude?");
    assert_eq!(fails(&t, "--zzz a b"), "tool: unknown option --zzz: to pass \"--zzz\" as an argument, write `-- --zzz`");
    assert_eq!(fails(&t, "-fz a b"), "tool: unknown option -z in \"-fz\": to pass the word as an argument, write `-- -fz`");
    assert_eq!(fails(&t, "-é a b"), "tool: unknown option -é in \"-é\": to pass the word as an argument, write `-- -é`");
    assert_eq!(fails(&t, "--force=yes a b"), "tool: --force takes no value: write --force alone, not \"--force=yes\"");
    assert_eq!(fails(&t, "-f=yes a b"), "tool: --force takes no value: write --force alone, not \"-f=yes\"");
    assert_eq!(fails(&t, "-f -f a b"), "tool: --force is given twice: write it once");
    assert_eq!(fails(&t, "-j1 --jobs 2 a b"), "tool: --jobs <N> is given twice: write it once");
}

#[test]
fn an_error_ends_with_the_usage_and_where_to_read_more() {
    let Err(Stop::Error(text)) = parse(&tool(), "--zzz") else { panic!() };
    assert_eq!(
        text.lines().skip(1).collect::<Vec<_>>(),
        ["usage: tool [options] <SOURCE>... <TARGET>", "see `tool --help`"]
    );
}

#[test]
fn the_first_mistake_of_the_line_is_the_one_told() {
    assert_eq!(fails(&tool(), "-f -f --zzz a b"), "tool: --force is given twice: write it once");
    assert_eq!(fails(&tool(), "--zzz -f -f a b"), "tool: unknown option --zzz: to pass \"--zzz\" as an argument, write `-- --zzz`");
}

#[test]
fn a_typed_value_is_read_or_refused_with_its_name() {
    let m = ok("-j x a b");
    let Err(Stop::Error(text)) = m.get::<u32>("jobs") else { panic!() };
    assert_eq!(text.lines().next(), Some("tool: invalid value \"x\" for --jobs <N>: invalid digit found in string"));
    let even = |text: &str| if text == "2" { Ok(2) } else { Err("write an even number, as 2") };
    assert_eq!(ok("-j 2 a b").read("jobs", even), Ok(Some(2)));
    let Err(Stop::Error(text)) = m.read("jobs", even) else { panic!() };
    assert!(text.starts_with("tool: invalid value \"x\" for --jobs <N>: write an even number, as 2\n"), "{text}");
    assert_eq!(ok("a b").need::<u32>("jobs"), Ok(4));
    let Err(Stop::Error(text)) = ok("a b").need::<String>("log") else { panic!() };
    assert!(text.starts_with("tool: missing --log <FILE>: add it\n"), "{text}");
}

#[test]
fn help_lists_every_argument() {
    let Err(Stop::Help(text)) = parse(&tool(), "--help") else { panic!() };
    assert_eq!(
        text,
        "Copies files.

usage: tool [options] <SOURCE>... <TARGET>

arguments:
  <SOURCE>
  <TARGET>

options:
  -v, --verbose         say more
  -f, --force
  -j, --jobs <N>        at once [default: 4]
  -x, --exclude <NAME>
      --log <FILE>
  -h, --help            print this help
  -V, --version         print the version"
    );
}

#[test]
fn help_and_the_version_answer_before_what_is_missing_and_after_no_mistake() {
    assert!(matches!(parse(&tool(), "-h"), Err(Stop::Help(_))));
    assert!(matches!(parse(&tool(), "-fh --zzz"), Err(Stop::Help(_))));
    assert_eq!(parse(&tool(), "--version").err(), Some(Stop::Version("tool 1.2.0".to_string())));
    assert_eq!(parse(&tool(), "-V").err(), Some(Stop::Version("tool 1.2.0".to_string())));
    assert!(fails(&tool(), "--zzz --help").contains("--zzz"));
    assert_eq!(ok("-- --help b").os_values("SOURCE"), ["--help"]);
    assert_eq!(ok("--jobs=--help a b").value("jobs"), Some("--help"));
}

#[test]
fn a_declared_h_and_help_are_the_programs_own() {
    let t = Command::new("t").arg(Arg::option("host", "HOST").short('h'));
    assert_eq!(parse(&t, "-h x").unwrap().value("host"), Some("x"));
    let Err(Stop::Help(text)) = parse(&t, "--help") else { panic!() };
    assert!(text.contains("      --help"), "{text}");
    let t = Command::new("t").arg(Arg::flag("help"));
    assert_eq!(parse(&t, "--help").map(|m| m.flag("help")), Ok(true));
    assert!(fails(&Command::new("t"), "--version").contains("unknown option --version"), "no version was declared");
}

fn repo() -> Command {
    Command::new("repo")
        .arg(Arg::flag("quiet").short('q'))
        .command(Command::new("add").about("adds a file").arg(Arg::positional("FILE").required()))
        .command(Command::new("remove").arg(Arg::flag("force")))
}

#[test]
fn a_subcommand_has_arguments_of_its_own() {
    let m = parse(&repo(), "-q add x").unwrap();
    assert!(m.flag("quiet"));
    let (name, sub) = m.command().unwrap();
    assert_eq!((name, sub.value("FILE")), ("add", Some("x")));
    assert!(parse(&repo(), "").unwrap().command().is_none());
    assert_eq!(fails(&repo(), "add"), "repo add: missing <FILE>: add it");
    assert_eq!(fails(&repo(), "add x --quiet"), "repo add: --quiet is an option of `repo`: write it before `add`");
    assert_eq!(fails(&repo(), "remvoe"), "repo: unknown command \"remvoe\": did you mean `remove`?");
    assert_eq!(fails(&repo(), "zz"), "repo: unknown command \"zz\": write one of: add, remove");
    assert_eq!(fails(&repo(), "-- add x"), "repo: unknown command \"add\": write `add` without `--` before it");
    assert_eq!(fails(&repo(), "--force"), "repo: --force is an option of `repo remove`: write `repo remove` first");
    let Err(Stop::Help(text)) = parse(&repo(), "add --help") else { panic!() };
    assert!(text.contains("usage: repo add <FILE>\n"), "{text}");
    let Err(Stop::Help(text)) = parse(&repo(), "--help") else { panic!() };
    assert!(text.starts_with("usage: repo [options] <command>\n\ncommands:\n  add     adds a file\n  remove\n\noptions:"), "{text}");
}

#[test]
fn beside_an_argument_of_its_own_a_subcommand_is_only_the_first_word() {
    let t = Command::new("load")
        .arg(Arg::option("connections", "N").short('c'))
        .arg(Arg::positional("URL").required())
        .command(Command::new("soak").arg(Arg::positional("URL").required()));
    assert_eq!(parse(&t, "soak u").unwrap().command().map(|(n, m)| (n, m.value("URL"))), Some(("soak", Some("u"))));
    assert_eq!(parse(&t, "u").unwrap().value("URL"), Some("u"));
    assert_eq!(
        fails(&t, "-c 2 soak u"),
        "load: unexpected argument \"u\": `soak` is a subcommand only as the first word, write `load soak` and then the rest"
    );
    let Err(Stop::Help(text)) = parse(&t, "--help") else { panic!() };
    assert!(text.starts_with("usage: load [options] <URL>\n       load soak ..."), "{text}");
}

#[cfg(unix)]
fn not_utf8(before: &str) -> OsString {
    use std::os::unix::ffi::OsStringExt;
    let mut bytes = before.as_bytes().to_vec();
    bytes.push(0xff);
    OsString::from_vec(bytes)
}

#[cfg(windows)]
fn not_utf8(before: &str) -> OsString {
    use std::os::windows::ffi::OsStringExt;
    let mut units: Vec<u16> = before.encode_utf16().collect();
    units.push(0xd800);
    OsString::from_wide(&units)
}

#[cfg(any(unix, windows))]
#[test]
fn a_path_that_is_not_utf8_is_kept_in_every_written_form() {
    let odd = not_utf8("p");
    let t = tool();
    for before in ["--log=", "-fj2"] {
        let words = if before == "--log=" { vec![not_utf8("--log=p")] } else { vec!["--log".into(), odd.clone()] };
        let m = t.parse(words.into_iter().chain(["a".into(), "b".into()])).unwrap();
        assert_eq!(m.os_value("log"), Some(odd.as_os_str()), "{before}");
    }
    let m = t.parse([odd.clone(), "b".into()]).unwrap();
    assert_eq!(m.os_values("SOURCE"), [odd.as_os_str()]);
}

#[cfg(any(unix, windows))]
#[test]
fn a_text_that_is_not_utf8_is_an_error_and_no_panic() {
    let t = tool();
    let first = |words: Vec<OsString>| match t.parse(words) {
        Err(Stop::Error(text)) => text.lines().next().unwrap_or_default().to_string(),
        other => panic!("{other:?}"),
    };
    for words in [vec![not_utf8("--jobs=")], vec!["-j".into(), not_utf8("")], vec![not_utf8("-j")]] {
        let text = first(words);
        assert!(text.starts_with("tool: the value of --jobs <N> is not UTF-8: "), "{text}");
    }
    assert!(first(vec![not_utf8("--")]).starts_with("tool: unknown option --"));
    assert!(first(vec![not_utf8("-")]).starts_with("tool: unknown option -"));
    assert!(first(vec![not_utf8("-f")]).starts_with("tool: unknown option -"));
    let t = repo();
    assert!(matches!(t.parse([not_utf8("")]), Err(Stop::Error(_))));
}

#[test]
fn a_message_sends_no_control_character_of_the_line_to_the_terminal() {
    let t = tool();
    for word in ["--\u{1b}[2J", "--x\u{7}=1", "-\u{1b}", "-f\u{9b}x", "--force=\u{1b}", "\u{202e}--", "-\u{202e}"] {
        for command in [&t, &repo()] {
            let Err(Stop::Error(text)) = command.parse([word, "a", "b", "c"]) else { continue };
            assert!(text.chars().all(|c| c == '\n' || (!c.is_control() && c != '\u{202e}')), "{word:?}: {text:?}");
        }
    }
    assert_eq!(
        fails(&t, "--a\u{7}b a b"),
        r#"tool: unknown option --a\u{7}b: to pass "--a\u{7}b" as an argument, write `-- --a\u{7}b`"#
    );
}

#[test]
fn a_third_dash_is_a_slip_of_two() {
    assert_eq!(fails(&tool(), "---force a b"), "tool: unknown option ---force: did you mean --force?");
}

/// On Windows the value is cut in UTF-16 units, which a letter beyond ASCII in the name makes fewer than the bytes.
#[test]
fn an_attached_value_is_whole_after_a_name_beyond_ascii() {
    let t = Command::new("t").arg(Arg::option("größe", "N"));
    assert_eq!(parse(&t, "--größe=abc").unwrap().value("größe"), Some("abc"));
}

/// Every line of up to four words from an alphabet of the forms that matter: none panics, and what `scan` returns
/// accounts for every word it went through.
#[test]
fn every_short_line_is_accounted_for_word_by_word() {
    use crate::scan::{Fault, Role, Rule, scan};
    let rules = [Rule { long: b"f".to_vec(), short: b'f', value: false }, Rule { long: b"o".to_vec(), short: b'o', value: true }];
    let commands = [b"c".to_vec()];
    let alphabet: Vec<Vec<u8>> = ["", "a", "c", "-", "--", "---", "-f", "-o", "-ff", "-fo", "-of", "-f=", "-o=", "-x", "-fx", "--f", "--o", "--f=", "--o=v", "--x", "="]
        .iter()
        .map(|w| w.as_bytes().to_vec())
        .collect();
    let mut lines: Vec<Vec<Vec<u8>>> = vec![Vec::new()];
    let mut start = 0;
    for _ in 0..4 {
        let end = lines.len();
        for l in start..end {
            for word in &alphabet {
                let mut line = lines[l].clone();
                line.push(word.clone());
                lines.push(line);
            }
        }
        start = end;
    }
    for words in &lines {
        for first_only in [false, true] {
            let s = scan(words, &rules, &commands, first_only);
            // The pieces tile the words: in order, none left out, none twice, and every byte of a cluster.
            let (mut word, mut at, mut ended) = (0, 0, false);
            for p in &s.pieces {
                assert_eq!(p.word, word, "{words:?}: {s:?}");
                let w = &words[word];
                let cluster = w.len() >= 2 && w[0] == b'-' && w[1] != b'-';
                assert!(!ended || p.role == Role::Argument, "{words:?}: an option after `--`");
                match p.role {
                    Role::Argument => assert!(p.from == 0 && (ended || w.len() < 2 || w[0] != b'-'), "{words:?}"),
                    Role::End => assert!(w == b"--" && p.from == 0, "{words:?}"),
                    Role::Command(c) => assert!(w == &commands[c] && s.next == word + 1, "{words:?}"),
                    Role::Flag(r) => {
                        assert!(!rules[r].value, "{words:?}");
                        if cluster {
                            assert!(p.from == at.max(1) && w[p.from] == rules[r].short, "{words:?}: {s:?}");
                            if p.from + 1 < w.len() {
                                at = p.from + 1;
                                continue;
                            }
                        } else {
                            assert!(w[2..] == rules[r].long[..], "{words:?}");
                        }
                    }
                    Role::Name(r) => {
                        assert!(rules[r].value, "{words:?}");
                        if cluster {
                            assert!(p.from == at.max(1) && p.from + 1 == w.len() && w[p.from] == rules[r].short, "{words:?}");
                        } else {
                            assert!(w[2..] == rules[r].long[..], "{words:?}");
                        }
                    }
                    Role::Value(r) => {
                        assert!(rules[r].value && p.from <= w.len(), "{words:?}");
                        if p.from > 0 && cluster {
                            let letter = at.max(1);
                            assert!(w[letter] == rules[r].short, "{words:?}");
                            assert_eq!(p.from, letter + 1 + usize::from(w.get(letter + 1) == Some(&b'=')), "{words:?}");
                        } else if p.from > 0 {
                            let mut name = b"--".to_vec();
                            name.extend_from_slice(&rules[r].long);
                            name.push(b'=');
                            assert!(w.starts_with(&name) && p.from == name.len(), "{words:?}");
                        }
                    }
                }
                ended |= p.role == Role::End;
                word += 1;
                at = 0;
            }
            match s.fault {
                None => assert!(word == s.next && at == 0, "{words:?}: {s:?}"),
                Some((fault, i, from)) => {
                    assert!(i == word && s.next == word && from >= at, "{words:?}: {s:?}");
                    assert!(words[i].len() >= 2 && words[i][0] == b'-' && !ended, "{words:?}: a plain word is no fault");
                    assert!(fault != Fault::Unknown || from <= words[i].len(), "{words:?}");
                }
            }
        }
    }
}

/// Whether the line is one attribute or one clause, with no code after it.
fn alone(line: &str) -> bool {
    if line.starts_with('#') {
        return line.ends_with(']') && line.matches(']').count() == 1;
    }
    let Some(open) = line.find('{') else { return false };
    let mut depth = 0;
    for (i, byte) in line.bytes().enumerate().skip(open) {
        match byte {
            b'{' => depth += 1,
            b'}' => depth -= 1,
            _ => {}
        }
        if depth == 0 {
            return matches!(&line[i + 1..], "" | ";");
        }
    }
    false
}

/// The lines of code of `scan.rt` without what only a proof reads: the first lines, `ghost`, `prove!`, `#[total]`,
/// `requires` and `ensures`; and, of both files, no comment of the module and no blank line.
fn code(text: &str, proved: bool) -> Vec<String> {
    let mut lines: Vec<String> = Vec::new();
    for line in text.lines() {
        let trimmed = line.trim_start();
        if line.is_empty() || line.starts_with("//") {
            continue;
        }
        let clause = ["#![", "ghost {", "#[total]", "prove! {", "requires ", "ensures "];
        if proved && clause.iter().any(|start| trimmed.starts_with(start)) && alone(trimmed) {
            continue;
        }
        match lines.last_mut() {
            // A signature with clauses has its `{` on a line of its own.
            Some(before) if proved && line == "{" => before.push_str(" {"),
            _ => lines.push(line.to_string()),
        }
    }
    lines
}

#[test]
fn code_on_the_line_of_a_clause_is_compared() {
    assert_eq!(code("    prove! { a };\n#[total]\n    ensures b { c }\n", true), Vec::<String>::new());
    for line in ["    prove! { a }; at += 1;", "#[total] fn f() {}", "    ghost { a }; b();"] {
        assert_eq!(code(line, true), [line]);
    }
}

#[test]
fn text_is_that_of_scan_rt() {
    let built = code(include_str!("scan.rs"), false);
    let proved = code(include_str!("scan.rt"), true);
    for (i, (a, b)) in built.iter().zip(&proved).enumerate() {
        assert_eq!(a, b, "line {} of code of scan.rs differs from scan.rt", i + 1);
    }
    assert_eq!(built.len(), proved.len(), "scan.rs and scan.rt have different lengths");
}

#[test]
fn a_value_for_help_or_the_version_is_refused_by_letter_as_by_name() {
    let tool = crate::Command::new("tool").version("1");
    for line in ["-h=1", "--help=1", "-V=1", "--version=1"] {
        assert!(matches!(tool.parse([line]), Err(crate::Stop::Error(_))), "{line}");
    }
}

#[test]
fn an_error_goes_through_question_mark() {
    fn through<E: std::error::Error + 'static>(error: E) -> Result<(), Box<dyn std::error::Error>> {
        Err::<(), E>(error)?;
        Ok(())
    }
    fn text<E: std::error::Error + 'static>(error: E) -> String {
        through(error).unwrap_err().to_string()
    }
    assert_eq!(text(crate::Stop::Error("x is missing".to_string())), "x is missing");
}

/// What a hint says to write has to work. `--` helps only a command that takes arguments by their place.
#[test]
fn an_unknown_option_is_offered_two_dashes_only_where_an_argument_can_follow() {
    let t = Command::new("serve").arg(Arg::flag("verbose").short('v'));
    assert_eq!(fails(&t, "--zzz"), "serve: unknown option --zzz");
    assert_eq!(fails(&t, "-vz"), "serve: unknown option -z in \"-vz\"");
    assert_eq!(fails(&repo(), "--zzz"), "repo: unknown option --zzz");
    assert_eq!(fails(&repo(), "-z"), "repo: unknown option -z in \"-z\"");
}

#[test]
fn an_option_of_the_command_above_is_said_to_go_before_the_subcommand() {
    let t = Command::new("vc")
        .version("1")
        .arg(Arg::flag("verbose").short('v'))
        .arg(Arg::option("dir", "PATH").short('C'))
        .command(Command::new("remote").command(Command::new("add").arg(Arg::positional("URL").required())));
    let before = |option: &str, name: &str| format!("vc remote add: {option} is an option of `vc`: write it before `{name}`");
    assert_eq!(fails(&t, "remote add --verbose u"), before("--verbose", "remote"));
    assert_eq!(fails(&t, "remote add -v u"), before("-v", "remote"));
    assert_eq!(fails(&t, "remote add --dir=x u"), before("--dir", "remote"));
    assert_eq!(fails(&t, "remote add -C x u"), before("-C", "remote"));
    assert_eq!(fails(&t, "remote add -V u"), before("-V", "remote"));
    // The nearest command that has it is named.
    let t = Command::new("a").arg(Arg::flag("x")).command(Command::new("b").arg(Arg::flag("x")).command(Command::new("c")));
    assert_eq!(fails(&t, "b c --x"), "a b c: --x is an option of `a b`: write it before `c`");
    assert!(parse(&t, "b --x c").is_ok(), "and there it is read");
}

/// Where the command above takes arguments by their place, its subcommand is only the first word: nothing goes before it.
#[test]
fn no_option_is_said_to_go_before_a_name_that_must_come_first() {
    let t = Command::new("load")
        .arg(Arg::flag("quiet").short('q'))
        .arg(Arg::positional("URL"))
        .command(Command::new("soak"));
    assert_eq!(fails(&t, "soak --quiet"), "load soak: unknown option --quiet");
    assert_eq!(fails(&t, "soak -q"), "load soak: unknown option -q in \"-q\"");
}

#[cfg(any(unix, windows))]
#[test]
fn a_hint_does_not_ask_to_type_a_word_that_is_not_utf8() {
    let t = tool();
    for before in ["--a", "-a"] {
        let Err(Stop::Error(text)) = t.parse([not_utf8(before)]) else { panic!("{before}") };
        let first = text.lines().next().unwrap_or_default();
        assert!(first.ends_with(": to pass the word as an argument, write `--` before it"), "{first}");
    }
}

fn colored() -> Command {
    Command::new("show")
        .arg(Arg::option("color", "WHEN").default("auto").one_of(&["auto", "always", "never"]).help("when to color"))
        .arg(Arg::positional("WHAT").one_of(&["log", "diff"]).repeated())
}

#[test]
fn a_value_is_one_of_the_allowed_ones_written_in_full() {
    let m = parse(&colored(), "--color=never log diff").unwrap();
    assert_eq!((m.value("color"), m.values("WHAT")), (Some("never"), vec!["log", "diff"]));
    assert_eq!(parse(&colored(), "").unwrap().value("color"), Some("auto"));
    let refused = "show: invalid value \"sometimes\" for --color <WHEN>: write one of: auto, always, never";
    assert_eq!(fails(&colored(), "--color sometimes"), refused);
    for (line, near) in [("--color=alway", "always"), ("--color=alw", "always"), ("--color nevr", "never")] {
        assert!(fails(&colored(), line).ends_with(&format!(": did you mean `{near}`?")), "{line}");
    }
    assert!(fails(&colored(), "--color=Auto").contains("invalid value \"Auto\""), "the case counts");
    assert!(fails(&colored(), "--color=").contains("invalid value \"\""));
    assert!(fails(&colored(), "log lgo").starts_with("show: invalid value \"lgo\" for <WHAT>: "));
    // It is the first mistake of the line that is told, also before the help that follows it.
    assert!(fails(&colored(), "--color=x --help").contains("invalid value"));
}

#[cfg(any(unix, windows))]
#[test]
fn a_value_that_is_not_utf8_is_none_of_the_allowed_ones() {
    let t = Command::new("t").arg(Arg::positional("MODE").one_of(&["a"]).os());
    let Err(Stop::Error(text)) = t.parse([not_utf8("a")]) else { panic!() };
    assert!(text.starts_with("t: invalid value \"a"), "{text}");
}

#[test]
fn help_lists_the_allowed_values_after_the_default() {
    let Err(Stop::Help(text)) = parse(&colored(), "--help") else { panic!() };
    assert!(text.contains("when to color [default: auto] [possible values: auto, always, never]\n"), "{text}");
    assert!(text.contains("arguments:\n  [WHAT]  [possible values: log, diff]\n"), "{text}");
}

#[test]
fn every_value_of_a_repeated_option_is_read_as_its_type() {
    let t = Command::new("t").arg(Arg::option("port", "PORT").short('p').repeated());
    assert_eq!(parse(&t, "-p 80 --port=443 -p8080").unwrap().get_all::<u16>("port"), Ok(vec![80, 443, 8080]));
    assert_eq!(parse(&t, "").unwrap().get_all::<u16>("port"), Ok(vec![]));
    let Err(Stop::Error(text)) = parse(&t, "-p 80 -p 70000 -p x").unwrap().get_all::<u16>("port") else { panic!() };
    assert!(text.starts_with("t: invalid value \"70000\" for --port <PORT>: number too large"), "{text}");
    let t = Command::new("t").arg(Arg::option("port", "PORT").default("80").repeated());
    assert_eq!(parse(&t, "").unwrap().get_all::<u16>("port"), Ok(vec![80]));
}

/// Five programs as they would be written, each with lines that its users type.
mod programs {
    use super::*;

    fn lines(command: &Command, line: &str) -> Matches {
        parse(command, line).unwrap_or_else(|stop| panic!("{line}: {stop}"))
    }

    fn texts<'a>(m: &'a Matches, name: &str) -> Vec<&'a str> {
        m.os_values(name).into_iter().filter_map(OsStr::to_str).collect()
    }

    /// A search tool in the manner of grep. With `-e` the first argument is a file, which the program tells apart.
    #[test]
    fn a_search_tool() {
        let t = Command::new("find-in")
            .arg(Arg::flag("recursive").short('r'))
            .arg(Arg::flag("line-number").short('n'))
            .arg(Arg::flag("invert-match").short('v'))
            .arg(Arg::option("regexp", "PATTERN").short('e').repeated())
            .arg(Arg::option("context", "LINES").short('C').default("0"))
            .arg(Arg::option("color", "WHEN").default("auto").one_of(&["auto", "always", "never"]))
            .arg(Arg::positional("PATTERN").os())
            .arg(Arg::positional("FILE").repeated().os());
        let m = lines(&t, "-rn -C3 --color=never fn src tests");
        assert_eq!((m.flag("recursive"), m.flag("line-number"), m.need::<usize>("context")), (true, true, Ok(3)));
        assert_eq!((texts(&m, "PATTERN"), texts(&m, "FILE")), (vec!["fn"], vec!["src", "tests"]));
        let m = lines(&t, "-ve one --regexp=-two -e -three a.txt");
        assert_eq!(m.values("regexp"), ["one", "-two", "-three"]);
        assert_eq!(texts(&m, "PATTERN"), ["a.txt"]);
        let m = lines(&t, "-- -x -y");
        assert_eq!((texts(&m, "PATTERN"), texts(&m, "FILE")), (vec!["-x"], vec!["-y"]));
    }

    /// Subcommands, some nested, with options of the whole tool before them.
    #[test]
    fn a_tool_with_subcommands() {
        let t = Command::new("vc")
            .version("0.1.0")
            .arg(Arg::flag("verbose").short('v').repeated())
            .arg(Arg::option("dir", "DIR").short('C').default("."))
            .command(
                Command::new("commit")
                    .arg(Arg::option("message", "TEXT").short('m').required().repeated())
                    .arg(Arg::flag("all").short('a')),
            )
            .command(
                Command::new("remote").command(
                    Command::new("add").arg(Arg::positional("NAME").required()).arg(Arg::positional("URL").required()),
                ),
            );
        let m = t.parse(["-vv", "-C", "work", "commit", "-am", "first line", "-m", "-second"]).unwrap();
        assert_eq!((m.count("verbose"), m.value("dir")), (2, Some("work")));
        let (name, commit) = m.command().unwrap();
        assert_eq!((name, commit.flag("all"), commit.values("message")), ("commit", true, vec!["first line", "-second"]));
        let m = lines(&t, "remote add origin https://example.org/x.git");
        let add = m.command().and_then(|(_, remote)| remote.command()).unwrap().1;
        assert_eq!((add.value("NAME"), add.value("URL")), (Some("origin"), Some("https://example.org/x.git")));
        assert_eq!(fails(&t, "commit"), "vc commit: missing --message <TEXT>: add it");
        assert_eq!(fails(&t, "commit -v"), "vc commit: -v is an option of `vc`: write it before `commit`");
        assert!(lines(&t, "-v").command().is_none(), "a program that needs a subcommand says so itself");
    }

    /// A server: a required address, an option given once for each port, and a level that is counted.
    #[test]
    fn a_server() {
        let t = Command::new("serve")
            .arg(Arg::option("host", "ADDR").default("127.0.0.1"))
            .arg(Arg::option("port", "PORT").short('p').required().repeated())
            .arg(Arg::option("log", "LEVEL").default("info").one_of(&["error", "info", "debug"]))
            .arg(Arg::flag("verbose").short('v').repeated())
            .arg(Arg::option("root", "DIR").os());
        let m = lines(&t, "-p 80 -p443 --port=8080 -vvv --log debug");
        assert_eq!(m.get_all::<u16>("port"), Ok(vec![80, 443, 8080]));
        assert_eq!(m.need::<std::net::Ipv4Addr>("host"), Ok(std::net::Ipv4Addr::LOCALHOST));
        assert_eq!((m.count("verbose"), m.value("log"), m.os_value("root")), (3, Some("debug"), None));
        assert_eq!(fails(&t, ""), "serve: missing --port <PORT>: add it");
        assert_eq!(fails(&t, "-p 80 public"), "serve: unexpected argument \"public\": remove it, or quote it with the one before");
        let Err(Stop::Help(text)) = parse(&t, "--help") else { panic!() };
        assert!(text.starts_with("usage: serve [options] --port <PORT>\n"), "{text}");
        assert!(text.contains("--log <LEVEL>  [default: info] [possible values: error, info, debug]\n"), "{text}");
    }

    /// A tool that removes files: names that start with `-` go after `--`.
    #[test]
    fn a_tool_for_any_file_name() {
        let t = Command::new("discard").arg(Arg::flag("force").short('f')).arg(Arg::positional("FILE").required().repeated().os());
        let m = lines(&t, "-f -- -f --force -- -");
        assert_eq!((m.flag("force"), texts(&m, "FILE")), (true, vec!["-f", "--force", "--", "-"]));
        assert_eq!(fails(&t, "-x"), "discard: unknown option -x in \"-x\": to pass the word as an argument, write `-- -x`");
        assert_eq!(fails(&t, "-f"), "discard: missing <FILE>: add it");
    }

    /// Paths and patterns that are no UTF-8, each kept as it came.
    #[cfg(any(unix, windows))]
    #[test]
    fn a_tool_for_any_bytes() {
        let t = Command::new("pack")
            .arg(Arg::option("output", "FILE").short('o').required().os())
            .arg(Arg::option("exclude", "NAME").repeated().os())
            .arg(Arg::positional("FILE").repeated().os());
        let odd = not_utf8("n");
        let m = t.parse(["-o".into(), odd.clone(), "--exclude".into(), odd.clone(), "--".into(), odd.clone()]).unwrap();
        assert_eq!(m.os_value("output"), Some(odd.as_os_str()));
        assert_eq!((m.os_values("exclude"), m.os_values("FILE")), (vec![odd.as_os_str()], vec![odd.as_os_str()]));
        assert_eq!(std::path::Path::new(m.os_value("output").unwrap()).as_os_str(), odd.as_os_str());
    }

    /// A wrapper that starts another program: what stands after `--` is that program's, unchanged.
    #[test]
    fn a_tool_that_starts_a_program() {
        let t = Command::new("process_tool").version("1").command(
            Command::new("run")
                .arg(Arg::option("cwd", "DIR").os())
                .arg(Arg::option("env", "NAME=VALUE").repeated().os())
                .arg(Arg::option("timeout-ms", "N"))
                .arg(Arg::positional("PROGRAM").required().os())
                .arg(Arg::positional("ARGS").repeated().os()),
        );
        let m = lines(&t, "run --cwd /tmp --env A=1 --env=B=x=y --timeout-ms 500 -- cargo -- --help -V -1 --env -- run");
        let run = m.command().unwrap().1;
        assert_eq!((texts(run, "env"), run.need::<u64>("timeout-ms")), (vec!["A=1", "B=x=y"], Ok(500)));
        assert_eq!(texts(run, "PROGRAM"), ["cargo"]);
        assert_eq!(texts(run, "ARGS"), ["--", "--help", "-V", "-1", "--env", "--", "run"]);
        assert!(texts(lines(&t, "run -- true").command().unwrap().1, "ARGS").is_empty());
        assert_eq!(fails(&t, "run --"), "process_tool run: missing <PROGRAM>: add it");
        assert_eq!(
            fails(&t, "run cargo --release"),
            "process_tool run: unknown option --release: to pass \"--release\" as an argument, write `-- --release`"
        );
        assert!(matches!(parse(&t, "run --help -- cargo"), Err(Stop::Help(_))), "before `--` it is ours");
        #[cfg(any(unix, windows))]
        {
            let odd = not_utf8("a");
            let words = ["run".into(), "--".into(), odd.clone(), "--".into(), odd.clone()];
            let m = t.parse(words).unwrap();
            let run = m.command().unwrap().1;
            assert_eq!(run.os_value("PROGRAM"), Some(odd.as_os_str()));
            assert_eq!(run.os_values("ARGS"), [OsStr::new("--"), odd.as_os_str()]);
        }
    }

    /// A second argument that may be left out.
    #[test]
    fn a_tool_with_an_optional_second_argument() {
        let t = Command::new("dump").arg(Arg::positional("DB").required().os()).arg(Arg::positional("WAL").os());
        let m = lines(&t, "a.db");
        assert_eq!((texts(&m, "DB"), texts(&m, "WAL")), (vec!["a.db"], vec![]));
        assert_eq!(texts(&lines(&t, "a.db a.wal"), "WAL"), ["a.wal"]);
        assert_eq!(fails(&t, ""), "dump: missing <DB>: add it");
        assert_eq!(fails(&t, "a b c"), "dump: unexpected argument \"c\": remove it, or quote it with the one before");
        let Err(Stop::Help(text)) = parse(&t, "--help") else { panic!() };
        assert!(text.starts_with("usage: dump <DB> [WAL]\n\narguments:\n  <DB>\n  [WAL]\n"), "{text}");
    }

    /// `-1` is a value after an option and an argument after `--`; it is a flag only where one is declared.
    #[test]
    fn a_number_below_zero_or_a_flag() {
        let t = Command::new("cases").arg(Arg::option("bench", "N").short('b')).arg(Arg::positional("NAME"));
        for line in ["--bench -1", "--bench=-1", "-b -1", "-b-1", "-b=-1"] {
            let m = lines(&t, line);
            assert_eq!(m.get::<i32>("bench"), Ok(Some(-1)), "{line}");
            let Err(Stop::Error(text)) = m.get::<u32>("bench") else { panic!("{line}") };
            assert!(text.starts_with("cases: invalid value \"-1\" for --bench <N>: invalid digit"), "{text}");
        }
        assert_eq!(fails(&t, "-1"), "cases: unknown option -1 in \"-1\": to pass the word as an argument, write `-- -1`");
        assert_eq!(lines(&t, "-- -1").value("NAME"), Some("-1"));
        let t = t.arg(Arg::flag("one").short('1'));
        assert!(lines(&t, "-1").flag("one"));
        let want = "cases: --bench needs a value: write --bench N, or --bench=N if it starts with `-`";
        assert_eq!(fails(&t, "--bench -1"), want);
        assert_eq!(fails(&t, "-b -1"), want);
        assert_eq!(lines(&t, "--bench=-1").value("bench"), Some("-1"));
        assert_eq!(lines(&t, "-b-1").value("bench"), Some("-1"));
        assert_eq!(lines(&t, "-- -1").value("NAME"), Some("-1"));
    }
}

/// Help is not wrapped to a terminal's width; what a long name must not do is push every other text to the right.
#[test]
fn a_long_name_has_its_text_on_the_next_line() {
    let t = Command::new("a-program-with-a-long-name")
        .arg(Arg::flag("force").help("replace"))
        .arg(Arg::option("most-bytes-of-output-per-stream", "BYTES").help("then stop\nreading"))
        .arg(Arg::flag("keep-every-file-that-was-written"));
    let Err(Stop::Help(text)) = parse(&t, "--help") else { panic!() };
    assert_eq!(
        text,
        "usage: a-program-with-a-long-name [options]

options:
      --force  replace
      --most-bytes-of-output-per-stream <BYTES>
               then stop
               reading
      --keep-every-file-that-was-written
  -h, --help   print this help"
    );
}

/// The process's status, in a process of its own. Not with Rattle: its standard library has no `Command`.
#[cfg(panic = "unwind")]
#[test]
fn help_and_the_version_exit_with_0_and_a_mistake_with_2() {
    let command = Command::new("t").version("1").arg(Arg::option("bench", "N"));
    if let Ok(line) = std::env::var("ARGS_EXIT") {
        let read = parse(&command, &line).and_then(|m| m.get::<u32>("bench"));
        read.map_or_else(Stop::exit, |_| std::process::exit(9));
    }
    let name = "tests::help_and_the_version_exit_with_0_and_a_mistake_with_2";
    let cases = [("--help", 0, "usage: t", ""), ("--version", 0, "t 1", ""), ("--zzz", 2, "", "t: unknown option --zzz"),
        ("--bench x", 2, "", "t: invalid value \"x\" for --bench <N>"), ("--bench 1", 9, "", "")];
    for (line, status, out, error) in cases {
        let run = std::process::Command::new(std::env::current_exe().unwrap())
            .args([name, "--exact", "--nocapture"])
            .env("ARGS_EXIT", line)
            .output()
            .unwrap();
        assert_eq!(run.status.code(), Some(status), "{line}");
        assert!(String::from_utf8_lossy(&run.stdout).contains(out), "{line}: {run:?}");
        assert!(String::from_utf8_lossy(&run.stderr).contains(error), "{line}: {run:?}");
    }
}
