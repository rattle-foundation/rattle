// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Values at which a refused goal fails, in the names and the notation of a host's authors.

use std::collections::BTreeMap;
use std::path::PathBuf;

use antt_facade::Error;
use antt_facade::Fields;
use antt_facade::Files;
use antt_facade::Module;
use antt_facade::NO_LOCATION;
use antt_facade::Path;
use antt_facade::Project;
use antt_facade::Term;

/// By their names in antt, by which the facade knows the values of the host's types.
const LIBRARIES: [(&str, &str, &str); 8] = [
    ("std", "Path", "infix 4 ◌≡◌
abbrev pub ◌≡◌ {ℓ} : {A : Type ℓ} → A → A → Type ℓ
◌≡◌ {A} a b = Path A a b
"),
    ("std", "Bool", "pub data Bool : Type 0 where
  false true : Bool
"),
    ("std", "List/Defs", "infixr 5 ◌∷◌
pub data List {ℓ} (A : Type ℓ) : Type ℓ where
  [] : List A
  ◌∷◌ : A → List A → List A
"),
    ("std", "List", "pub mod Defs
pub from std.List.Defs use List, [], ◌∷◌
"),
    ("std", "Option", "pub data Option {ℓ} (A : Type ℓ) : Type ℓ where
  none : Option A
  some : A → Option A
"),
    ("native", "List", "from Prim.Native.Nat use suc, zero, ℕ
from std.List use List, [], ◌∷◌
from std.Option use Option, none, some

abbrev pub length {ℓ} : {A : Type ℓ} → List A → ℕ
length [] = zero
length (_ ∷ rest) = suc (length rest)

abbrev pub get_elem? {ℓ} : {A : Type ℓ} → List A → ℕ → Option A
get_elem? [] _ = none
get_elem? (first ∷ _) zero = some first
get_elem? (_ ∷ rest) (suc i) = get_elem? rest i
"),
    ("RattleIntegers", "Integer", "from Prim.Native.Nat use ℕ
pub data ℤ : Type 0 where
  pos negsuc : ℕ → ℤ
"),
    ("RattleIeee", "Float", "from Prim.Native.Nat use ℕ
from RattleIntegers.Integer use ℤ
from std.Bool use Bool
pub data Float : Type 0 where
  nan : Bool → Bool → ℕ → Float
  inf : Bool → Float
  fin : Bool → ℕ → ℤ → Float
"),
];

const NAMES: &str = "pub from Prim.Native.Nat use ℕ, ◌+◌, ◌≤◌, ◌<◌
pub from RattleIntegers.Integer use ℤ, negsuc, pos
pub from RattleIeee.Float use Float, fin, inf, nan
pub from native.List use get_elem?, length
pub from std.Bool use Bool, false, true
pub from std.List use List, [], ◌∷◌
pub from std.Option use Option, none, some
pub from std.Path use ◌≡◌

pub data Low : Type 0 where
  near middle : Low

pub data High : Type 0 where
  near top : High

unfoldable pub shut : ℕ → ℕ
shut n = n
";

const START: &str = "all that is known holds, and the goal fails, at ";

fn path(names: &[&str]) -> Path {
    let mut path = Path::default();
    names.iter().for_each(|name| path.push(name));
    path
}

fn cache(test: &str) -> PathBuf {
    std::env::temp_dir().join(format!("antt-facade-values-{}-{test}", std::process::id()))
}

/// The libraries that the host's goals mention.
fn add_logic(project: &mut Project) {
    for library in ["std", "native", "RattleIntegers", "RattleIeee"] {
        let (mut files, mut lines) = (Files::default(), String::new());
        for (_, module, text) in LIBRARIES.iter().filter(|it| it.0 == library) {
            files.add(&format!("{module}.antt"), text, NO_LOCATION);
            if !module.contains('/') {
                lines.push_str(&format!("pub mod {module}\n"));
            }
        }
        files.add("Lib.antt", &lines, NO_LOCATION);
        project.add_files(&path(&[library]), files);
    }

    let mut files = Files::default();
    files.add("Lib.antt", NAMES, NO_LOCATION);
    project.add_files(&path(&["Host", "names"]), files);
}

/// Adds the calls that the host's default tactic makes for each claim.
fn add_calls(project: &mut Project, claims: &[&str], unfolds: bool) {
    add_calls_at(project, claims, unfolds, |index| index);
}

fn add_calls_at(project: &mut Project, claims: &[&str], unfolds: bool, location: impl Fn(u32) -> u32) {
    let names = path(&["Host", "names"]);

    // The host puts each step's facts in a record that opens the one of the step before.
    let steps = path(&["Host", "steps"]);
    let mut records = Module::default();
    records.open(names.clone());
    let text = |it| Term::snippet(it, 0, NO_LOCATION, "");
    let mut first = Fields::default();
    first.push("args", text("record {a : ℕ}"));
    first.push("if-a", text("record {value : ℕ}"));
    records.define("First", Term::Universe(0), Term::Declared(first), false, NO_LOCATION);
    let mut second = Fields::default();
    second.push("before", Term::opened(Term::global(steps.clone(), "First")));
    second.push("is", text("before.if-a.value ≡ before.args.a"));
    records.define("Second", Term::Universe(0), Term::Declared(second), false, NO_LOCATION);

    let mut calls = Module::default();
    calls.open(names.clone());
    calls.open(steps.clone());
    if unfolds {
        calls.unfold_for_values(names.clone(), "shut");
    }
    for (claim, at) in claims.iter().zip(0..) {
        let ty = Term::snippet(claim, 0, NO_LOCATION, "");
        let call = |name: &str| Term::tactic(name, Fields::default());
        let mut both = Fields::default();
        for name in ["grind_qf", "omega"] {
            both.push("", call(name));
        }
        let mut call = Term::tactic("first_of", both);
        if claim.starts_with("(known") {
            call = Term::lambda("known", call);
        }
        calls.define(&format!("goal-{at}"), ty, call, true, location(at));
    }

    project.add_module(&steps, records);
    project.add_module(&path(&["Host", "calls"]), calls);
}

/// Has those calls prove each claim, and returns the errors in their order.
fn refusals(test: &str, claims: &[&str], unfolds: bool) -> Vec<Error> {
    let mut project = Project::default();
    add_logic(&mut project);
    add_calls(&mut project, claims, unfolds);
    errors_of(project, test)
}

fn errors_of(project: Project, test: &str) -> Vec<Error> {
    let report = antt_facade::check(project, cache(test).to_str().unwrap(), 2);
    let mut errors = Vec::from_iter((0..report.error_count()).map(|index| report.error(index)));
    errors.sort_by_key(Error::location_id);
    errors
}

/// The values in the first line of each refusal, where it has them.
fn values(errors: &[Error]) -> Vec<Option<&str>> {
    let first = errors.iter().map(|it| it.message().lines().next());
    first.map(|it| it?.strip_prefix(START)).collect()
}

fn goal(args: &str, facts: &str, claim: &str) -> String {
    format!("(known : record {{args : record {{{args}}}{facts}}}) → {claim}")
}

#[test]
fn says_values_as_an_author_writes_them() {
    let cases = [
        (goal("a : ℕ", "; small : args.a ≤ 4", "known.args.a ≤ 3"), "a = 4"),
        (goal("o : Option ℕ", "", "known.args.o ≡ some 0"), "o = None"),
        (goal("o : Option ℕ", "; is : args.o ≡ some 2", "known.args.o ≡ none"), "o = Some(2)"),
        (
            goal("v : record {now : List ℕ}", "; is : args.v.now ≡ 7 ∷ 9 ∷ []", "known.args.v.now ≡ []"),
            "v.now = [7, 9]",
        ),
        (
            goal("b : Bool; n : ℤ", "; is : args.n ≡ negsuc 1", "(known.args.b ≡ true) × (known.args.n ≡ pos 1)"),
            "b = false, n = -2",
        ),
        (
            goal("x : Float", "; is : args.x ≡ fin true 3 (negsuc 0)", "known.args.x ≡ inf false"),
            "x = -1.5",
        ),
        (
            goal("x : Float", "; is : args.x ≡ nan false true 0", "known.args.x ≡ inf true"),
            "x = NaN (quiet, payload 0)",
        ),
        (goal("x : Float", "; is : args.x ≡ inf true", "known.args.x ≡ inf false"), "x = -inf"),
        (
            goal("", "; loop-i : record {i : ℕ; i-initial : ℕ; same : i ≡ i-initial}", "known.loop-i.i ≤ 5"),
            "now.i = 6",
        ),
        (goal("", "; if-a : record {value : ℕ}", "known.if-a.value ≤ 5"), "if-a.value = 6"),
    ];

    let claims = Vec::from_iter(cases.iter().map(|it| it.0.as_str()));
    let errors = refusals("notation", &claims, false);
    let expected = Vec::from_iter(cases.iter().map(|it| Some(it.1)));
    assert_eq!(values(&errors), expected, "{errors:#?}");
}

/// The length and the elements that a goal names, where it doesn't name the list itself.
#[test]
fn says_the_parts_of_a_list() {
    let facts = "; three : length args.v.now ≡ 3; first : get_elem? args.v.now 0 ≡ some 7; at : ℕ";
    let claims = [goal("v : record {now : List ℕ}", facts, "known.at ≤ 5")];
    let errors = refusals("parts", &claims.each_ref().map(String::as_str), false);
    assert_eq!(values(&errors), [Some("v.now.len() = 3, v.now[0] = 7, at = 6")], "{errors:#?}");
}

#[test]
fn leaves_out_the_records_that_a_goal_opens() {
    let claim = "(known : Second) → known.if-a.value ≤ 5";
    let errors = refusals("opened", &[claim], false);
    assert_eq!(values(&errors), [Some("a = 6, if-a.value = 6")], "{errors:#?}");
}

/// A struct may have a field of the name that a reference has for its value.
#[test]
fn keeps_every_field_of_an_author() {
    let clock = goal("c : record {now : ℕ; end : ℕ}", "; is : args.c.end ≡ 3", "known.args.c.now ≤ 4");
    let lone = goal("o : Option (record {now : ℕ})", "; is : args.o ≡ some record {now = 7}", "known.args.o ≡ none");
    let errors = refusals("fields", &[&clock, &lone], false);
    let expected = [Some("c.now = 5, c.end = 3"), Some("o = Some({ now: 7 })")];
    assert_eq!(values(&errors), expected, "{errors:#?}");
}

/// A loop's variable is told as `now.i`, and so would be the field `i` of an argument `now`.
#[test]
fn tells_apart_two_terms_of_one_name() {
    let state = "; loop-i : record {i : ℕ; is : i ≡ 6}";
    let cases = [
        (
            goal("now : record {i : ℕ}", &format!("; is : args.now.i ≡ 5{state}"), "known.loop-i.i ≤ known.args.now.i"),
            "args.now.i = 5, loop-i.i = 6",
        ),
        // They stay apart if their values are the same.
        (
            goal("now : record {i : ℕ}", &format!("; is : args.now.i ≡ 6{state}"), "known.loop-i.i < known.args.now.i"),
            "args.now.i = 6, loop-i.i = 6",
        ),
        // Two loops may have a variable of one name.
        (
            goal("", "; loop-a : record {i : ℕ; is : i ≡ 6}; loop-b : record {i : ℕ; is : i ≡ 7}", "known.loop-b.i ≤ known.loop-a.i"),
            "loop-b.i = 7, loop-a.i = 6",
        ),
        // An argument that a loop's facts name too is one thing to an author, if it is told once.
        (
            goal("a : ℕ", "; is : args.a ≡ 5; loop-i : record {args : record {a : ℕ}; is : args.a ≡ 5}", "known.loop-i.args.a < known.args.a"),
            "a = 5",
        ),
    ];
    let claims = Vec::from_iter(cases.iter().map(|it| it.0.as_str()));
    let errors = refusals("apart", &claims, false);
    let expected = Vec::from_iter(cases.iter().map(|it| Some(it.1)));
    assert_eq!(values(&errors), expected, "{errors:#?}");
}

/// A constructor is told by its own name, also where another in sight has that name too.
#[test]
fn says_the_constructor_and_not_its_type() {
    let claim = goal("s : Low", "; is : args.s ≡ Low.near", "known.args.s ≡ middle");
    let errors = refusals("constructors", &[&claim], false);
    assert_eq!(values(&errors), [Some("s = near")], "{errors:#?}");
}

/// Two definitions may have one location, and each keeps an error of its own.
#[test]
fn keeps_apart_what_shares_a_location() {
    let fact = "; small : args.a ≤ shut 4";
    let claims = [
        goal("a : ℕ", fact, "known.args.a ≤ 3"),
        goal("a : ℕ", fact, "known.args.a ≤ 4"),
        goal("b : ℕ", "; small : args.b ≤ shut 9", "known.args.b ≤ 8"),
    ];
    let mut project = Project::default();
    add_logic(&mut project);
    add_calls_at(&mut project, &claims.each_ref().map(String::as_str), true, |_| 0);
    let errors = errors_of(project, "shared");
    assert_eq!(values(&errors), [Some("a = 4"), None, Some("b = 9")], "{errors:#?}");
}

/// The second run repeats the errors in an author's files. None may take another's place.
#[test]
fn keeps_the_errors_of_a_file_apart() {
    let proofs = "from Host.names use ℕ, true, ◌≤◌
wrong : ℕ
wrong = true

short : (a : ℕ) → a ≤ 4 → a ≤ 3
short a small = grind_qf
";
    let mut project = Project::default();
    add_logic(&mut project);
    let mut files = Files::default();
    files.add("Lib.antt", proofs, 5);
    project.add_files(&path(&["Host", "proofs"]), files);
    let claim = goal("a : ℕ", "; small : args.a ≤ shut 4", "known.args.a ≤ 3");
    add_calls(&mut project, &[&claim], true);

    let errors = errors_of(project, "written");
    assert_eq!(values(&errors), [Some("a = 4"), None, Some("a = 4")], "{errors:#?}");
    assert!(errors[1].message().contains("true"), "{errors:#?}");
}

/// With `shut` unfolded, the first of these goals is proved. The values of the second are not for the first.
#[test]
fn keeps_two_errors_of_one_definition() {
    let claim = goal("a : ℕ", "; small : args.a ≤ shut 4", "(known.args.a ≤ 4) × (known.args.a ≤ 3)");
    let call = || Term::tactic("grind_qf", Fields::default());
    let mut project = Project::default();
    add_logic(&mut project);
    let names = path(&["Host", "names"]);
    let mut calls = Module::default();
    calls.open(names.clone());
    calls.unfold_for_values(names, "shut");
    let ty = Term::snippet(&claim, 0, NO_LOCATION, "");
    calls.define("both", ty, Term::lambda("known", Term::pair(call(), call())), true, 0);
    project.add_module(&path(&["Host", "calls"]), calls);

    let errors = errors_of(project, "both");
    assert_eq!(values(&errors), [None, None], "{errors:#?}");
    for (error, goal) in errors.iter().zip(["known.args.a ≤ 4", "known.args.a ≤ 3"]) {
        assert!(error.message().contains(goal), "{errors:#?}");
    }
}

/// antt computes nothing with `shut` until it unfolds.
#[test]
fn unfolds_only_to_look_for_values() {
    let fact = "; small : args.a ≤ shut 4";
    let (is_false, is_true) = (
        goal("a : ℕ", fact, "known.args.a ≤ 3"),
        goal("a : ℕ", fact, "known.args.a ≤ 4"),
    );
    let claims = [is_false.as_str(), &is_true, "0 ≤ 1"];

    let plain = refusals("shut", &claims, false);
    assert_eq!(values(&plain), [None, None], "{plain:#?}");

    // What would be proved with more unfolded is still refused, in the same words.
    let errors = refusals("unfolded", &claims, true);
    assert_eq!(values(&errors), [Some("a = 4"), None], "{errors:#?}");
    assert_eq!(errors[1], plain[1]);
}

/// A step of a build gets the logic from a lower step, and hands its own goals on.
#[test]
fn unfolds_over_an_interface() {
    let mut lower = Project::default();
    add_logic(&mut lower);
    for library in ["std", "native", "RattleIntegers", "RattleIeee"] {
        lower.export(&path(&[library]));
    }
    lower.export(&path(&["Host", "names"]));
    let logic = antt_facade::check(lower, cache("lower").to_str().unwrap(), 2);
    assert_eq!(logic.error_count(), 0, "{:?}", logic.error(0));

    let mut step = Project::default();
    step.add_interface(logic.interface());
    let claim = goal("a : ℕ", "; small : args.a ≤ shut 4", "known.args.a ≤ 3");
    add_calls(&mut step, &[&claim], true);
    step.export(&path(&["Host", "calls"]));
    let errors = errors_of(step, "step");
    assert_eq!(values(&errors), [Some("a = 4")], "{errors:#?}");
}

/// The run that looks for values leaves the cache as it was, so the next check still finds all in it.
#[test]
fn leaves_the_cache_alone() {
    let claim = goal("a : ℕ", "; small : args.a ≤ shut 4", "known.args.a ≤ 3");
    let files_after = |looks: bool| {
        let test = format!("cache-{looks}");
        let mut project = Project::default();
        add_logic(&mut project);
        let mut files = Files::default();
        files.add("Lib.antt", "from Host.names use ℕ, true\nwrong : ℕ\nwrong = true\n", 5);
        project.add_files(&path(&["Host", "proofs"]), files);
        add_calls(&mut project, &[&claim, "0 ≤ 1"], true);
        // Then the refused call isn't reported, so nothing looks for its values. antt checks the same either way.
        if !looks {
            project.report_alone(&path(&["Host", "proofs"]));
        }
        let errors = errors_of(project, &test);
        let expected = if looks { vec![Some("a = 4"), None] } else { vec![None] };
        assert_eq!(values(&errors), expected, "{errors:#?}");

        let (root, mut files) = (cache(&test), BTreeMap::new());
        let mut open = vec![root.clone()];
        while let Some(folder) = open.pop() {
            for entry in std::fs::read_dir(folder).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    open.push(path);
                } else {
                    let name = path.strip_prefix(&root).unwrap().to_owned();
                    files.insert(name, std::fs::read(&path).unwrap());
                }
            }
        }
        files
    };
    let (looked, plain) = (files_after(true), files_after(false));
    assert_eq!(looked.keys().collect::<Vec<_>>(), plain.keys().collect::<Vec<_>>());
    let changed = Vec::from_iter(looked.keys().filter(|it| looked[*it] != plain[*it]));
    assert!(changed.is_empty(), "{changed:?}");
    assert!(looked.contains_key(std::path::Path::new("judged")));
}
