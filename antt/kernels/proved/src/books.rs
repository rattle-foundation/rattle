// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Costs, reads, ranks and heights, the bytes of an answer, and the built-in definitions.
use crate::grammar::{Res, want};
use crate::*;
use kernel::advice::door::{BODY, INTERFACE, NATIVE};
use std::collections::{BinaryHeap, HashMap};
use std::sync::atomic::Ordering::Relaxed;
use store::{T, aux, kid, len, tag};

/// Units of work in a step of the wire.
const A_STEP: u64 = 7;

pub fn key_of(p: &Part) -> u64 {
    match p.body {
        Body::Data(..) => key(DATA, p.id),
        Body::Record(..) => key(RECORD, p.id),
        Body::BindSort(x) => key(NAT, x),
        Body::BindOp(..) => key(APP, p.id),
        _ => key(DEF, p.id),
    }
}

/// A definition's rank, the data declarations that a part's texts eliminate or have literals of, and what a symbol's bound entails.
pub struct Notes(Option<u128>, Vec<u64>, Option<advice::cof::Rows>);

pub fn notes(a: &mut Advice, items: &Items, p: &Part, row: T, frame: &[u8]) -> Notes {
    let used = |n: &wire::Node| {
        if n.tag == 48 {
            items.sorts[n.a as usize]
        } else {
            (n.tag == 13).then_some(n.a)
        }
    };
    let mut all = Vec::from_iter(p.nodes.iter().filter_map(used));
    all.sort_unstable();
    all.dedup();
    let below = match p.body {
        Body::Def(_, 3, ..) => advice::cof::entailed(a, kid(row, 0)),
        _ => None,
    };
    Notes(rank(p, frame), all, below)
}

fn learn(t: &Table, key: u64, rank: Option<u128>, mut used: Vec<u64>) {
    let (table, id) = ((key % 6) as usize, key / 6);
    if let Some(rank) = rank {
        t.m.adv
            .door
            .ranks
            .at(id)
            .iter()
            .zip([rank >> 64, rank])
            .for_each(|(half, n)| half.store(n as u64, Relaxed));
    }
    if !used.is_empty() {
        used.splice(..0, uses(&t.items, table, id).iter().copied());
        t.items.uses.set(table, id, used.into());
    }
}

fn uses(items: &Items, table: usize, id: u64) -> &[u64] {
    items.uses.get(table, id).map_or(&[], |all| all)
}

/// Gives a new hand's advice what the session shares.
pub fn join(a: &mut Advice, t: &Table) -> Items {
    (a.cof.symbols, a.door.ranks) = (t.m.adv.cof.symbols.clone(), t.m.adv.door.ranks.clone());
    a.door.late = t.m.adv.door.late.clone();
    t.items.share()
}

/// Of the part and all below it: the bits of the widest numeral that is written, if it takes 8 bytes or more (else 0;
/// advice::native::met_numeral). Each item keeps its own, so that it turns on what a part names alone.
pub fn reach(items: &Items, p: &Part) -> u64 {
    let written = p.nodes.iter().filter(|n| n.tag == 48 && n.a == 0);
    let mut bits = written
        .filter(|n| n.xs.len() >= 8)
        .map(|n| n.xs.len() as u64 * 8)
        .max()
        .unwrap_or(0);
    // (a gift also has what the type of its definition has)
    let own = matches!(p.body, Body::Gift(_)).then_some((0, p.id));
    // (a stated type is named apart from the others)
    let stated = p.nodes.iter().filter(|n| n.tag == 53).map(|n| (0, n.a));
    for (table, id) in named(p).chain(stated).chain(own) {
        bits = bits.max(items.reach.get(table as usize, id).map_or(0, |&it| it));
    }
    bits
}

/// The bytes of a definition's rank.
fn rank_bytes<'f>(p: &Part, frame: &'f [u8]) -> Option<&'f [u8]> {
    let Body::Def(at, ..) = p.body else {
        return None;
    };
    Some(&frame[at..=at + frame[at..].iter().position(|&b| b < 128)?])
}

/// A rank is below 2^128 (wire.md). The proof reads past it, so it is held to that here.
pub fn rank_fits(p: &Part, frame: &[u8]) -> bool {
    rank_bytes(p, frame).is_none_or(|it| it.len() < 19 || it.len() == 19 && it[18] < 4)
}

fn rank(p: &Part, frame: &[u8]) -> Option<u128> {
    let Body::Def(_, kind, ..) = p.body else {
        return None;
    };
    let bytes = rank_bytes(p, frame)?;
    // (a seal that is open is looked through first)
    Some(if kind == 2 {
        u128::MAX
    } else {
        bytes
            .iter()
            .rev()
            .fold(0, |n, &b| n << 7 | u128::from(b & 127))
    })
}

/// The table and id of each item that the nodes name.
pub fn named(p: &Part) -> impl Iterator<Item = (u64, u64)> + '_ {
    p.nodes
        .iter()
        .filter(|n| n.a < 1 << 31)
        .filter_map(|n| match n.tag {
            1 | 49 => Some((0, n.a)),
            11..=14 => Some((1, n.a)),
            15 => Some((2, n.a)),
            _ => None,
        })
}

pub fn note_mentions(a: &mut Advice, p: &Part) {
    if !p.trusted {
        let own = matches!(p.body, Body::Data(..)).then_some((1, p.id));
        named(p)
            .filter(|&it| Some(it) != own)
            .for_each(|(table, id)| a.door.note(table, id, INTERFACE));
    }
}

/// For `admit::commit`. Refuses what that would not take: an id that is taken, or a gift that closes a circle.
pub fn heights(t: &Table, p: &Part, named: &[T]) -> Res<Vec<u64>> {
    t.items.takes(p)?;
    let of = |key| stored(&t.session.order, key);
    match p.body {
        Body::Gift(_) | Body::NoGift => {}
        Body::Judge(..) => return Ok(Vec::new()),
        _ => {
            return want(tag(stored(&t.session.g.pages, key_of(p))) == NONE, INTERNAL)
                .map(|()| vec![(t.log.len() as u64 + 64) << 26]);
        }
    }
    // the highest first, so that all who name an item have their new heights before it gets its own
    let (mut work, mut new, mut all) = (BinaryHeap::new(), HashMap::new(), Vec::new());
    let sorts = t.items.sorts.into_iter().flatten().map(|id| key(DATA, id));
    let (mut names, mut above) = (
        Vec::from_iter(named.iter().map(|&k| aux(k)).chain(sorts)),
        aux(of(key_of(p))),
    );
    loop {
        for k in names.drain(..).filter(|&k| aux(of(k)) >= above) {
            want(k != key_of(p), UNKNOWN_DEFINITION)?;
            let height = new
                .entry(k)
                .or_insert_with(|| (work.push((aux(of(k)), k)), above).1);
            *height = (above - 1).min(*height);
        }
        let Some((_, k)) = work.pop() else { break };
        above = new[&k];
        all.extend([above, k]);
        names.extend((0..len(of(k))).map(|i| aux(kid(of(k), i))));
    }
    all.reverse();
    Ok(all)
}

pub fn enter(t: &mut Table, p: &Part, Notes(rank, used, below): Notes) -> Res {
    if let Body::Def(_, 3, ..) = p.body {
        advice::cof::install(&mut t.m.adv, p.id, below.ok_or(INVALID_SEAL)?);
    }
    // (a limit in the grammar's item tables leaves the table torn, as a commit that did not return)
    t.torn = true;
    learn(t, key_of(p), rank, used);
    let found = reach(&t.items, p);
    if found > 0 && matches!(p.body, Body::Gift(_)) {
        // (a body that comes later counts from where it is opened, so that no cost turns on when it came)
        t.m.adv.door.late.at(p.id).store(found, Relaxed);
    } else if found > 0
        && !matches!(
            p.body,
            Body::BindSort(_) | Body::BindOp(..) | Body::Judge(..)
        )
    {
        let (table, id) = ((key_of(p) % 6) as usize, key_of(p) / 6);
        t.items.reach.set(table, id, found);
    }
    t.items.add(p);
    t.items.trusted += usize::from(p.trusted);
    Ok(())
}

/// The steps that reading a part may take (wire.md), from those of its frame.
pub fn steps_of_reading(steps: u64) -> u64 {
    steps.max(1 << 25)
}

pub fn begin_reading(a: &mut Advice, steps: u64) {
    // (64 times, since a unit of the loader's work is much cheaper than one of a task's)
    (a.spent, a.most) = (0, steps.saturating_mul(64 * A_STEP));
}

pub fn begin_task(hand: &mut Hand, p: &Part) {
    let a = &mut hand.m.adv;
    advice::begin_task(a);
    // (a binding is checked here, where antt-judge spends nothing on it)
    let bind = matches!(p.body, Body::BindSort(_) | Body::BindOp(..));
    a.most = hand.limits[0]
        .saturating_mul(A_STEP)
        .max(if bind { 1 << 30 } else { 0 });
    advice::native::met_numeral(a, reach(&hand.items, p), 0);
    a.door.first.clear();
    if let Body::Judge(first, ..) = &p.body {
        a.door.first.extend(first);
        a.door.first.sort_unstable();
    }
}

pub fn end_task(hand: &mut Hand, p: &Part) {
    if !p.trusted {
        let charged = advice::native::charged(&hand.m.adv);
        let Advice { cof, door, .. } = &mut hand.m.adv;
        hand.cost = [charged / A_STEP, store::used(&hand.m.h) as u64];
        cof.assumed.iter().for_each(|&id| {
            [INTERFACE, BODY]
                .into_iter()
                .for_each(|kind| door.note(0, id, kind))
        });
        // (evaluation looks at these without noting it)
        for k in 0..door.reads.len() {
            let it = door.reads[k];
            uses(&hand.items, it as usize & 3, it >> 2)
                .iter()
                .for_each(|&id| door.note(1, id, INTERFACE));
        }
        // (a literal may have been met wherever its declaration was)
        for id in door.sorts.into_iter().flatten() {
            if *door.seen.at(id << 2 | 1) != 0 {
                [INTERFACE, NATIVE]
                    .into_iter()
                    .for_each(|kind| door.note(1, id, kind));
            }
        }
        if let Body::Data(..) = p.body {
            *door.seen.at(p.id << 2 | 1) = 0;
        }
    }
}

pub fn put(out: &mut Vec<u8>, numbers: &[u64]) {
    for &(mut n) in numbers {
        while n >= 128 {
            out.push(n as u8 | 128);
            n >>= 7;
        }
        out.push(n as u8);
    }
}

pub fn answer(hand: &mut Hand, said: Result<(), Said>, out: &mut Vec<u8>) {
    let [steps, bytes] = hand.cost;
    match said {
        Ok(()) => out.push(0),
        Err(Said::Differ) => out.push(1),
        Err(Said::No(kind)) => {
            let words = advice::KINDS[usize::from(kind)];
            out.extend([2, words.len() as u8].into_iter().chain(words.bytes()));
        }
        Err(Said::Limit(kind)) => put(
            out,
            &[
                3,
                kind.into(),
                bytes,
                hand.limits[usize::from(kind != 2)],
                steps,
            ],
        ),
        Err(Said::Broke) => unreachable!(),
    }
    put(out, &[0, steps, bytes, bytes]);
    let door = &mut hand.m.adv.door;
    for it in door.reads.drain(..) {
        let kinds = std::mem::take(door.seen.at(it));
        (0..4)
            .filter(|k| kinds >> k & 1 == 1)
            .for_each(|k| put(out, &[(it & 3) << 2 | k, it >> 2]));
    }
    for (h, memo) in [
        (&mut hand.m.h, &mut hand.m.memo),
        (&mut hand.draft.h, &mut hand.draft.memo),
    ] {
        if store::used(h) > 1 << 24 {
            store::reset(h, memo, 0);
        }
    }
}

/// The part that defines a built-in name. It is checked like any other.
pub fn built_in(id: u64, name: &[u8]) -> Res<Vec<u8>> {
    let path = |ty: &str, a: &str, b: &str| format!("Ext i Body {ty} Sys = i 0 {a} = i 1 {b}");
    let fiber = format!("Σ a A {}", path("B", "@ f a", "b"));
    let contractible = |ty: &str| format!("Σ c {ty} Π d {ty} {}", path(ty, "d", "c"));
    let (rank, text) = match name {
        b"Prim.Fiber" => (
            0,
            format!("Π A U Π B U Π f Π _ A B Π b B U  λ A λ B λ f λ b {fiber}"),
        ),
        b"Prim.IsContr" => (1, format!("Π C U U  λ C {}", contractible("C"))),
        b"Prim.Equiv" => (
            2,
            format!(
                "Π A U Π B U U  λ A λ B Σ f Π _ A B Π b B {}",
                contractible(&fiber)
            ),
        ),
        _ => return Err(NO_FRAME),
    };
    // (the first two nodes tell the level, and the names "0" and "1")
    let mut nodes = vec![vec![4, 0, 0, 1, 0, 0], vec![9, 2, 0, 1, 48, 1, 1, 1, 49, 1]];
    let words = &mut text.split_whitespace();
    let (ty, body, mut out) = (
        term(words, &[], &mut nodes),
        term(words, &[], &mut nodes),
        Vec::new(),
    );
    put(
        &mut out,
        &[
            &[1, id, nodes.len() as u64],
            &nodes.concat()[..],
            &[1, 0, rank, 0, ty, body],
        ]
        .concat(),
    );
    Ok(out)
}

fn term<'a>(
    words: &mut impl Iterator<Item = &'a str>,
    scope: &[&'a str],
    nodes: &mut Vec<Vec<u64>>,
) -> u64 {
    let word = words.next().expect("a term");
    let (mut node, count) = match word {
        "U" => return 0,
        "Π" => (vec![5, 0], 2),
        "Σ" => (vec![8, 2], 2),
        "λ" => (vec![6, 0], 1),
        "Ext" => (vec![31, 0], 1),
        "Body" => (vec![32], 2),
        "Sys" => (vec![38, 4], 4),
        "@" => (vec![7], 2),
        "=" => (vec![20], 2),
        "0" => (vec![17], 0),
        "1" => (vec![18], 0),
        _ => (
            vec![
                0,
                scope
                    .iter()
                    .rev()
                    .position(|&x| x == word)
                    .expect("a variable") as u64,
            ],
            0,
        ),
    };
    let bound = matches!(word, "Π" | "Σ" | "λ" | "Ext")
        .then(|| words.next())
        .flatten();
    let inner = [scope, bound.as_slice()].concat();
    let kids = Vec::from_iter(
        (1..=count).map(|k| term(words, if k == count { &inner } else { scope }, nodes)),
    );
    for (label, k) in (0..).zip(kids) {
        node.extend(
            (word == "Σ")
                .then_some(label)
                .into_iter()
                .chain([nodes.len() as u64 - k]),
        );
    }
    nodes.push(node);
    nodes.len() as u64 - 1
}

#[cfg(test)]
mod tests {
    use super::put;
    use crate::Kernel;

    /// The answer to a part under a limit of `most` steps.
    fn ask(kernel: &Kernel, most: u64, part: &[u8]) -> Vec<u8> {
        let (mut frame, mut answer) = (Vec::new(), Vec::new());
        put(&mut frame, &[most, 1 << 30]);
        frame.extend(part);
        assert!(kernel.connect().exchange(&frame, 0, &mut answer));
        answer
    }

    /// The steps that the answer to a part reports, which must be a yes.
    fn steps(kernel: &Kernel, part: &[u8]) -> u64 {
        let answer = ask(kernel, 1 << 30, part);
        // (a yes, the toil, and the steps)
        assert_eq!(answer[..2], [0, 0]);
        let digits = &answer[2..];
        let end = digits
            .iter()
            .position(|&b| b < 128)
            .expect("the end of a number");
        digits[..=end]
            .iter()
            .rev()
            .fold(0, |n, &b| n << 7 | u64::from(b & 127))
    }

    /// Gives the definition `id` the numeral 2 to the power of 8 times `bytes`.
    fn give(id: u64, bytes: u64) -> Vec<u8> {
        let mut out = Vec::new();
        put(&mut out, &[4, id, 1, 48, 3]);
        out.extend(b"nat");
        put(&mut out, &[bytes + 1]);
        out.extend((0..bytes).map(|_| 0).chain([1]));
        put(&mut out, &[0]);
        out
    }

    /// The reach of a part does not hold what a body that comes later has, so it is counted where the body is opened.
    #[test]
    #[cfg_attr(miri, ignore = "too many for Miri")]
    fn a_numeral_in_a_body_that_came_later_counts() {
        let cost = |bytes, bodies_first: bool| {
            let kernel = Kernel::open();
            // data 0 with `zero` and `suc n`; nat literals are its own
            let nat = [
                2, 0, 0, 0, 0, 0, 0, 1, 0, 2, 0, 0, 0, 0, 0, 1, 1, 1, b'n', 0, 0, 0, 0, 0, 0, 0,
            ];
            let bind = [6, 3, b'n', b'a', b't', 0];
            // 1 and 2 : data 0, their bodies to come
            let late = |id| [1, id, 1, 11, 0, 0, 0, 0, 0, 4, 0];
            for part in [&nat[..], &bind, &late(1), &late(2)] {
                steps(&kernel, part);
            }
            // 3 := 1 and 4 := 2, which may be checked before the bodies come or after
            let outer = |id, of| [1, id, 2, 11, 0, 0, 0, 1, of, 0, 0, 1, 0, 0, 1];
            let outer = [outer(3, 1), outer(4, 2)];
            let gifts = [give(1, bytes), give(2, bytes)];
            for k in 0..2 {
                if bodies_first {
                    steps(&kernel, &gifts[k]);
                    steps(&kernel, &outer[k]);
                } else {
                    steps(&kernel, &outer[k]);
                    steps(&kernel, &gifts[k]);
                }
            }
            // 3 = 4 : data 0
            let judged = [5, 3, 11, 0, 0, 0, 1, 3, 0, 1, 4, 0, 0, 0, 2, 1, 2, 0];
            let cost = steps(&kernel, &judged);
            // (the report divides by `A_STEP` downward, so a limit of one step more is surely enough)
            assert_eq!(ask(&kernel, cost + 1, &judged)[..2], [0, 0], "{cost}");
            assert_ne!(ask(&kernel, cost - 1, &judged)[..2], [0, 0], "{cost}");
            cost
        };
        let (narrow, wide) = (cost(16, false), cost(6144, false));
        assert!(wide > 100 + narrow * 16, "{narrow} {wide}");
        assert_eq!(wide, cost(6144, true));
    }
}
