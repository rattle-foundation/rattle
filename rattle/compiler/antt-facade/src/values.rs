// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Values at which a goal fails, in the words of the host's language.
//!
//! antt finds them, and its kernel has checked that all hypotheses hold there and that the goal doesn't. It
//! names them by the terms of the goal. In a goal of the host's those are the fields of one record, `known`:
//! `args` has the function's arguments, `loop-i` a loop's variables, and any other a step's.

use std::collections::BTreeSet;

use antt_elab::elab::error::ElabError;
use antt_elab::elab::forms::grind::told::Finding;
use antt_elab::elab::forms::grind::told::TermAt;
use antt_elab::matter::ShownTerm;
use antt_text::show::Item;
use antt_text::show::Node;
use antt_text::show::NodeId;
use antt_text::show::Term;

/// What the line of values begins with. Tools look for it.
const START: &str = "all that is known holds, and the goal fails, at ";

/// The variable that has a goal's facts.
const KNOWN: &str = "known";

/// How deep a value is shown, and how many elements of a list.
const DEEPEST: usize = 8;
const LONGEST: usize = 16;

/// Whether the error gives such values.
pub(crate) fn are_in(error: &ElabError) -> bool {
    found(error).is_some()
}

/// The line that says them, unless no name or no value can be put in the host's words.
pub(crate) fn line(error: &ElabError) -> Option<String> {
    let mut rows = Vec::from_iter(found(error)?.iter().filter_map(Row::of));
    tell_apart(&mut rows);
    let whole = Vec::from_iter(rows.iter().filter(|it| it.is_whole() && it.value.is_some()).map(|it| it.of.clone()));
    rows.retain(|it| it.is_whole() || !whole.contains(&it.of));
    rows.sort_by_key(|it| it.rank);

    let mut shown = Vec::new();
    for Row { of, part, value, .. } in rows {
        let Some(value) = value else { continue };
        let row = format!("{of}{part} = {value}");
        if !shown.contains(&row) {
            shown.push(row);
        }
    }
    (!shown.is_empty()).then(|| format!("{START}{}", shown.join(", ")))
}

/// Of `omega`'s and `grind`'s other findings, none was checked by the kernel.
fn found(error: &ElabError) -> Option<&[TermAt]> {
    match error.message.matter()?.by_a_tactic()?.as_a()? {
        Finding::GoalFails { at, .. } => Some(&at.values),
        _ => None,
    }
}

/// Two terms may have one name, as `x` of a parameter `now: Point` and `x` of a loop. Such a one is then named by its
/// path in `known`: `args.now.x`, `loop-x.x`.
fn tell_apart(rows: &mut [Row]) {
    loop {
        let shares = |it: &&Row| it.of != it.path && rows.iter().any(|other| it.is_taken_for(other));
        let shared = BTreeSet::from_iter(rows.iter().filter(shares).map(|it| it.of.clone()));
        if shared.is_empty() {
            return;
        }
        for row in rows.iter_mut().filter(|it| shared.contains(&it.of)) {
            row.of.clone_from(&row.path);
        }
    }
}

/// In the order in which they are shown.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Rank {
    Argument,
    Loop,
    Step,
    Bound,
    Target,
}

struct Name {
    rank: Rank,
    of: String,
    path: String,
}

struct Row {
    rank: Rank,
    /// The name of a variable, or of a part of one.
    of: String,
    /// The same by its path in `known`, if it is there. No two terms share that.
    path: String,
    /// What is told of that: its length, one of its elements, or all of it if this is empty.
    part: String,
    /// It is missing if it can't be put in the host's words.
    value: Option<String>,
}

impl Row {
    fn of(it: &TermAt) -> Option<Row> {
        let (term, value) = (term_of(&it.term)?, term_of(&it.value)?);
        let known = |id| name_of(term, id);

        let (head, args) = applied(term, term.root());
        let (name, part, value) = match (item_name(head), &args[..]) {
            (Some("native.List.length"), [list]) => {
                (known(*list)?, ".len()".to_string(), say(value, value.root(), 0))
            }
            (Some("native.List.get_elem?"), [list, index]) => {
                let index = say(term, *index, 0).filter(|it| it.parse::<u128>().is_ok())?;
                let (some, element) = applied(value, value.root());
                let [element] = element[..] else { return None };
                let is_there = item_name(some) == Some("std.Option.some");
                is_there.then_some(())?;
                (known(*list)?, format!("[{index}]"), say(value, element, 0))
            }
            // On a target that few authors have in mind, so it is told.
            (Some("RattleSpecs.ThisTarget.usize_bits"), []) => {
                let bits = say(value, value.root(), 0).filter(|it| it == "32")?;
                let name = "usize::BITS".to_string();
                (Name { rank: Rank::Target, path: name.clone(), of: name }, String::new(), Some(bits))
            }
            _ => (known(term.root())?, String::new(), say(value, value.root(), 0)),
        };
        let Name { rank, of, path } = name;
        Some(Row { rank, of, path, part, value })
    }

    /// Whether an author would take the two for one, and it matters: they are of different kinds, or what is told of
    /// the one can't be told of the other. A loop's facts may name an argument too, and then the two mostly agree.
    fn is_taken_for(&self, other: &Row) -> bool {
        let disagree = match self.part == other.part {
            true => self.value != other.value,
            false => self.is_whole() || other.is_whole(),
        };
        self.of == other.of && self.path != other.path && (self.rank != other.rank || disagree)
    }

    fn is_whole(&self) -> bool {
        self.part.is_empty()
    }
}

fn term_of(shown: &ShownTerm) -> Option<&Term> {
    match shown {
        ShownTerm::Term(term) | ShownTerm::Clipped(term, _) => Some(term),
        _ => None,
    }
}

/// The name that an author knows a term by, unless it is none of theirs.
fn name_of(term: &Term, mut id: NodeId) -> Option<Name> {
    let mut fields = Vec::new();
    while let Node::Proj(record, field) = term.node(id) {
        // A step's facts open those of the steps before it, and no author names that.
        if !term.leaves_out_label(id) {
            fields.push(&**field);
        }
        id = *record;
    }
    let Node::Var(_, variable) = term.node(id) else {
        return None;
    };
    fields.reverse();

    let (rank, start, rest) = match (&*variable.name, &fields[..]) {
        (KNOWN, ["args", name, rest @ ..]) => (Rank::Argument, name.to_string(), rest),
        (KNOWN, ["target" | "this-call" | "args", ..] | []) => return None,
        (KNOWN, [step, name, rest @ ..]) if step.starts_with("loop-") => match (*name, rest) {
            // An invariant is about the state now, and sees the rest as it was before the loop.
            ("args", [name, rest @ ..]) => (Rank::Argument, name.to_string(), rest),
            ("args" | "target" | "this-call", _) => return None,
            (name, _) if name.ends_with("-initial") => return None,
            _ => (Rank::Loop, format!("now.{name}"), rest),
        },
        (KNOWN, [step, rest @ ..]) => (Rank::Step, step.to_string(), rest),
        // antt calls the variables so that nobody named.
        (name, []) if name.trim_end_matches('\'') != "x" => (Rank::Bound, name.to_string(), &[][..]),
        _ => return None,
    };

    let path = match rank {
        Rank::Bound => start.clone(),
        _ => fields.join("."),
    };
    // `x.now` is the value of an `x: &T`, as a contract writes it.
    let rest = rest.iter().map(|it| format!(".{it}"));
    Some(Name { rank, of: start + &String::from_iter(rest), path })
}

/// The head of an application, and its arguments that are written.
fn applied(term: &Term, mut id: NodeId) -> (&Node, Vec<NodeId>) {
    let mut args = Vec::new();
    while let Node::App(function, arg) = term.node(id) {
        args.push(*arg);
        id = *function;
    }
    args.reverse();
    if let Node::Con(_, fields) = term.node(id) {
        args.splice(0..0, fields.iter().copied());
    }
    args.retain(|it| !matches!(term.node(*it), Node::Implicit(..)));
    (term.node(id), args)
}

/// An item's name in antt.
fn item_name(node: &Node) -> Option<&str> {
    match node {
        Node::Def(Item::Known(it), _) | Node::Con(Item::Known(it), _) => Some(&it.name),
        // The first is the type, where its constructor's name alone doesn't tell which is meant.
        Node::Def(Item::BySort(_, name), _) | Node::Con(Item::BySort(_, name), _) => Some(name),
        _ => None,
    }
}

/// A closed value, as the host's language writes it.
fn say(term: &Term, id: NodeId, depth: usize) -> Option<String> {
    if depth > DEEPEST {
        return Some("..".to_string());
    }
    let say = |id: &NodeId| say(term, *id, depth + 1);
    let all = |ids: &[NodeId]| Some(ids.iter().map(say).collect::<Option<Vec<_>>>()?.join(", "));

    match term.node(id) {
        Node::Numeral(digits, _) | Node::Lit(digits) => return Some(digits.to_string()),
        Node::Rec(fields) => {
            let (names, values): (Vec<_>, Vec<_>) = fields.iter().map(|it| (&*it.0, it.1)).unzip();
            if names.iter().all(|it| it.parse::<usize>().is_ok()) {
                return Some(format!("({})", all(&values)?));
            }
            let each = names.iter().zip(&values).map(|(name, it)| Some(format!("{name}: {}", say(it)?)));
            return Some(format!("{{ {} }}", each.collect::<Option<Vec<_>>>()?.join(", ")));
        }
        _ => {}
    }

    let (head, args) = applied(term, id);
    let is = |it: &NodeId| match item_name(term.node(*it))? {
        "std.Bool.true" => Some(true),
        "std.Bool.false" => Some(false),
        _ => None,
    };
    let name = item_name(head)?;
    Some(match (name, &args[..]) {
        ("std.List.Defs.[]" | "std.List.Defs.◌∷◌", _) => list(term, id, &say)?,
        ("std.Option.none", []) => "None".to_string(),
        ("std.Option.some", [value]) => format!("Some({})", say(value)?),
        ("RattleIntegers.Integer.pos", [value]) => say(value)?,
        ("RattleIntegers.Integer.negsuc", [below]) => {
            format!("-{}", say(below)?.parse::<u128>().ok()?.checked_add(1)?)
        }
        ("RattleIeee.Float.nan", [negative, quiet, payload]) => {
            let sign = if is(negative)? { "-" } else { "" };
            let kind = if is(quiet)? { "quiet" } else { "signaling" };
            format!("{sign}NaN ({kind}, payload {})", say(payload)?)
        }
        ("RattleIeee.Float.inf", [negative]) => {
            let sign = if is(negative)? { "-" } else { "" };
            format!("{sign}inf")
        }
        ("RattleIeee.Float.fin", [negative, digits, exponent]) => {
            let sign = if is(negative)? { "-" } else { "" };
            format!("{sign}{}", binary(&say(digits)?, &say(exponent)?)?)
        }
        (name, args) => {
            let name = name.rsplit('.').next().unwrap_or(name);
            match args {
                [] => name.to_string(),
                _ => format!("{name}({})", all(args)?),
            }
        }
    })
}

fn list(term: &Term, mut id: NodeId, say: &dyn Fn(&NodeId) -> Option<String>) -> Option<String> {
    let mut elements = Vec::new();
    while let (_, [first, rest]) = (applied(term, id).0, &applied(term, id).1[..]) {
        if elements.len() == LONGEST {
            elements.push("..".to_string());
            break;
        }
        elements.push(say(first)?);
        id = *rest;
    }
    Some(format!("[{}]", elements.join(", ")))
}

/// `digits * 2 ^ exponent` as the shortest decimal that reads as it, or that product where a number of 64 bits
/// can't be sure to hold it.
fn binary(digits: &str, exponent: &str) -> Option<String> {
    let product = || Some(format!("{digits} * 2^{exponent}"));
    let (Ok(digits), Ok(exponent)) = (digits.parse::<u64>(), exponent.parse::<i32>()) else {
        return product();
    };
    if digits >= 1 << 53 || exponent.unsigned_abs() > 60 {
        return if digits == 0 { Some("0.0".to_string()) } else { product() };
    }
    Some(format!("{:?}", digits as f64 * f64::from(exponent).exp2()))
}
