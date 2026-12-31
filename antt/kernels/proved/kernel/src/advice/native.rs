// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! What an operation may cost, and where the helpers of a bound definition are found.
use super::*;
// (no work of this module is a walk: native::walked)
use super::spend as tick;
use crate::{globals, laws};
use std::collections::{HashMap, HashSet, VecDeque};

#[derive(Default)]
pub struct State {
    /// the aux of the sorts of the three extensions
    sorts: [u64; 3],
    used: u128,
    /// of each operation, a definition whose reads this task has noted, by its id and 1 (0: none)
    noted: [u64; 15],
    seen: HashSet<u64>,
    ways: VecDeque<(usize, usize)>,
    now: (usize, usize),
    /// of each definition that was met, its type as laws.rs writes it
    types: HashMap<u64, u64>,
    /// the root's body, if that is another definition
    alias: Option<u64>,
    /// what this task's operations were charged
    ops: u64,
    /// how many steps one other step counts for, from the widest numeral that the task has met (0: one)
    weight: u64,
    /// the task's limit before any weight
    full: u64,
    /// the task's work counted in bulk, which counts more once such a numeral is met
    bulk: u64,
}

impl State {
    pub fn begin_task(&mut self) {
        self.noted = [0; 15];
        (self.ops, self.weight, self.bulk) = (0, 0, 0);
    }

    /// Whether this task has not yet noted the reads of the definition `def` for the operation, which it does now.
    fn first_note(&mut self, op: u8, def: u64) -> bool {
        std::mem::replace(&mut self.noted[op as usize], def + 1) != def + 1
    }
}

/// The names of the definitions for which an extension's operations are meant, by number.
pub fn operations(extension: &str) -> Vec<&'static str> {
    macro_rules! names { ($($n:literal)*) => { vec![$(concat!("Prim.Native.", $n)),*] } }
    match extension {
        "nat" => {
            names!("Nat.◌+◌" "Nat.◌*◌" "Nat.◌-◌" "Nat.◌/◌" "Nat.◌%◌" "Nat.compare" "Nat.◌^◌" "Nat.min" "Nat.max"
            "Nat.bit_and" "Nat.bit_or" "Nat.bit_xor" "Nat.shift_left" "Nat.shift_right" "Nat.log2")
        }
        "char" => names!("Char.len_utf8"),
        "string" => {
            names!("String.◌++◌" "String.len" "String.count" "String.compare" "String.char_at" "String.slice" "String.find")
        }
        _ => vec![],
    }
}

pub fn operation(g: &G, ext: u64, k: u64) -> u8 {
    match (ext, k) {
        _ if is_none(globals::find(g, NAT, ext)) => stop(Stop::No(INTERNAL)),
        (EXT_NAT, 0..=14) => OP_ADD + k as u8,
        (EXT_CHAR, 0) => OP_WIDTH,
        (EXT_STRING, 0..=6) => OP_APPEND + k as u8,
        _ => stop(Stop::No(INTERNAL)),
    }
}

#[inline(always)]
pub fn arity(bound: u64) -> usize {
    match (bound % 32) as u8 {
        0 => 0,
        OP_LOG2 | OP_WIDTH | OP_LEN | OP_COUNT => 1,
        OP_SLICE => 3,
        _ => 2,
    }
}

#[inline(always)]
pub fn is_short(op: u8, x: u64, y: u64) -> bool {
    match op {
        OP_ADD => x.checked_add(y).is_some(),
        OP_MUL => x.checked_mul(y).is_some(),
        OP_POW => x == 2 && y < 64,
        OP_SHL => y < 64 && y <= x.leading_zeros().into(),
        OP_SHR => y < 64,
        OP_LOG2 => false,
        _ => true,
    }
}

#[inline(always)]
pub fn answered(a: &mut Advice, c: T, answer: T) {
    if !is_none(answer) {
        door::read(a, APP, aux(c));
        door::read(a, NAT, EXT_NAT);
    }
    // (a text that was looked up or put together: a short one is walked for no charge of its own)
    if matches!(tag(answer), CHAR | STR) {
        walked(a, 4);
    }
}

/// A literal of this extension was met.
#[inline(always)]
pub fn met(a: &mut Advice, ext: u64) {
    door::read(a, NAT, ext)
}

/// The place and value of a numeral's highest digit that is not 0.
fn highest(v: T) -> (usize, u64) {
    if tag(v) == NAT {
        return (0, aux(v));
    }
    (0..len(kid(v, 0)))
        .map(|k| (k, aux(kid(kid(v, 0), k))))
        .rfind(|it| it.1 != 0)
        .unwrap_or((0, 0))
}

fn bits(v: T) -> u64 {
    let (below, last) = highest(v);
    48 * below as u64 + 64 - u64::from(last.leading_zeros())
}

fn is_power_of_two(v: T) -> bool {
    let (below, last) = highest(v);
    last.is_power_of_two() && (0..below).all(|k| aux(kid(kid(v, 0), k)) == 0)
}

/// The most bits that the answer of an operation may have, where `cost` has a work for it.
fn answer_bits(op: u8, x: T, y: T) -> u64 {
    let (m, n) = (bits(x), bits(y));
    let count = if tag(y) == NAT { aux(y) } else { u64::MAX };
    match op {
        OP_ADD => m.max(n) + 1,
        OP_MUL => m + n,
        OP_POW if m > 1 => (if is_power_of_two(x) { m - 1 } else { m }).saturating_mul(count) + 1,
        OP_SHL if m > 0 => m.saturating_add(count),
        _ => m.max(n),
    }
}

/// How many more times a unit of bulk work counts, in a task with a wide numeral.
const WALK: u64 = 128;

/// From this many bits a numeral is wide. `suc` makes numerals that no operation answers, one step each, so the line is one bit
/// below two words: from below it no `suc` leads to two words.
pub const WIDE: u64 = 64;

/// The task has met a numeral of this many bits, at an operation that is charged `work` (or at a literal, at no charge).
///
/// The kernel reads a wide numeral again, without a tick, in two places. So from the first numeral of `WIDE` bits on, the
/// task's limit of work is lower. It only lowers that limit, which nothing but `tick` reads, so that a task runs as
/// before until it stops. At the default limit of 50 million steps, a task that is made against either walk then ends
/// within about half a minute (35 s at the most on a busy machine, at 65 bits to 8 million).
///
/// Where the tubes of a composite are compared, about two numerals are read for each step, some 27 ns a digit. So
/// each unit of work but an operation's own counts for an eighth as many as the numeral has digits, and for one below 16
/// digits: the arithmetic of `u64`, `u128` and of 512 bits counts as it did.
///
/// Where a text is walked to a place, each character converts the place, up to 0.6 µs for two words and 63 ns a digit
/// beyond. The walk is charged a sixteenth of a unit a character, in one tick before it. So a tick of 4 units or more,
/// which the other steps do not make, counts 128 times more (`walked`). A shorter text has a charge of 3 units or less,
/// which other steps have too, so each character or text that an operation answers counts as 4 units of such work
/// (`answered`). What charges an operation does not come this way. Those from before the numeral count as well: a text
/// is charged before the place in it is computed, and the charge of that computation then meets the limit.
pub fn met_numeral(a: &mut Advice, bits: u64, work: u64) {
    a.native.ops = a.native.ops.saturating_add(work);
    if bits >= WIDE {
        let weight = (bits.div_ceil(48) / 8).max(1);
        if a.native.weight == 0 {
            a.native.full = a.most;
        }
        a.native.weight = a.native.weight.max(weight);
    }
    lower(a);
}

/// A tick of this much work.
pub fn walked(a: &mut Advice, work: u64) {
    if work >= 4 {
        a.native.bulk = a.native.bulk.saturating_add(work);
        lower(a);
    }
}

fn lower(a: &mut Advice) {
    let s = &a.native;
    if s.weight > 0 {
        let ops = s.ops.min(s.full);
        let left = ops + (s.full - ops) / s.weight;
        a.most = left.saturating_sub(s.bulk.saturating_mul(WALK));
    }
}

/// The work of the task as its limit counts it, which a yes and a limit report.
pub fn charged(a: &Advice) -> u64 {
    if a.native.weight == 0 {
        return a.spent;
    }
    let ops = a.native.ops.min(a.spent);
    (a.spent - ops)
        .saturating_add(a.native.bulk.saturating_mul(WALK))
        .saturating_mul(a.native.weight.max(1))
        .saturating_add(ops)
}

/// The work of an operation; none if its answer or its count is too wide.
fn cost(op: u8, x: T, y: T) -> Option<u64> {
    let (m, n) = (bits(x) / 64 + 1, bits(y) / 64 + 1);
    let count = (tag(y) == NAT).then(|| aux(y));
    let words = |bits: Option<u64>| bits.filter(|&all| all <= 1 << 30).map(|all| all / 64 + 1);
    Some(match op {
        OP_MUL | OP_DIV | OP_MOD if !is_power_of_two(y) => m + n + m * n / 16,
        OP_POW if bits(x) == 2 && is_power_of_two(x) => words(count)?,
        OP_POW if bits(x) > 1 => power(bits(x), count?, m + n)?,
        OP_SHL if bits(x) > 0 => words(bits(x).checked_add(count?))?,
        // (wide::arith panics at a count past 32 bits)
        OP_SHR if count.is_some_and(|by| (1 << 32..bits(x)).contains(&by)) => return None,
        _ => m + n,
    })
}

/// The work of a power of a base that is wider than one bit; `read` is what reading the two takes, which is all that
/// remains where the answer is 1.
fn power(base: u64, count: u64, read: u64) -> Option<u64> {
    let bits = base.checked_mul(count).filter(|&all| all <= 1 << 30)?;
    let words = bits / 64 + 1;
    Some(if count == 0 {
        read
    } else {
        words + words * words / 48
    })
}

#[inline(never)]
fn is_cheap(a: &mut Advice, op: u8, x: T, y: T) -> bool {
    cost(op, x, y)
        .filter(|&work| work < 32)
        .inspect(|&work| {
            met_numeral(a, answer_bits(op, x, y), 2 + work);
            a.spent += 2 + work
        })
        .is_some()
}

#[inline(always)]
pub fn at_sight(a: &mut Advice, c: T, bound: u64, x: T, y: T) -> bool {
    let op = (bound % 32) as u8;
    let short = tag(x) == NAT && tag(y) == NAT && is_short(op, aux(x), aux(y));
    // (a short answer may be wide too)
    if short && answer_bits(op, x, y) >= WIDE {
        met_numeral(a, WIDE, 0);
    }
    let cheap = short || is_cheap(a, op, x, y);
    if cheap && a.native.first_note(op, aux(c)) {
        answered(a, c, c);
    }
    cheap
}

/// Charges for the operation. False: a trial is cut short by it.
pub fn affords(a: &mut Advice, bound: u64, x: T, y: T) -> bool {
    let op = (bound % 32) as u8;
    match cost(op, x, y) {
        Some(work) if work < 64 || a.spent.saturating_add(work) <= a.until => {
            met_numeral(a, answer_bits(op, x, y), work);
            tick(a, work);
            true
        }
        None if a.until == u64::MAX => stop(Stop::Limit(2)),
        _ => {
            a.spent = a.spent.max(a.until + 1);
            false
        }
    }
}

pub fn begin_binding(a: &mut Advice, g: &G, ext: u64, own: u64, op: u8, root: T) {
    let row = |x| globals::find(g, NAT, x);
    let mut sorts = [0, 1, 2].map(|x| {
        if is_none(row(x)) {
            u64::MAX
        } else {
            aux(row(x)) * PAIR
        }
    });
    if if op == 0 {
        sorts.contains(&own) || !is_none(row(ext))
    } else {
        crate::native::binding(g, root) != 0
    } {
        refuse(INTERNAL)
    }
    sorts[ext as usize] = own;
    let text = [laws::of_sort(ext), laws::of_operation(op)].concat();
    let used = text
        .iter()
        .filter(|c| !b" ()=NOCTU".contains(c))
        .fold(0, |all, c| all | 1 << c);
    a.native = State {
        sorts,
        used,
        ..State::default()
    };
}

pub fn is_used(a: &Advice, ch: u8) -> bool {
    a.native.used >> ch & 1 == 1
}

fn code_of(s: &State, ty: T, depth: u32) -> u64 {
    match tag(ty) {
        DATA => s
            .sorts
            .iter()
            .position(|&x| x == aux(ty))
            .map_or(2, |x| [1, 3, 4][x]),
        UNIV => 5,
        PI if depth < 8 => {
            let dom = match code_of(s, kid(ty, 0), depth + 1) {
                11 => 6,
                111 => 7,
                other => other.min(9),
            };
            dom + 10 * code_of(s, kid(ty, 1), depth + 1)
        }
        _ => 9,
    }
}

/// Looks at the text that was found last. False if no way is left.
pub fn explores(a: &mut Advice, g: &G, near: &Vec<T>) -> bool {
    let (s, at) = (&mut a.native, near.len() - 1);
    let (t, from) = (near[at], near[s.now.0]);
    if at > 0 && tag(from) == DEF && s.now.1 == 0 {
        s.types.insert(aux(from), code_of(s, t, 0));
    }
    if s.now == (0, 1) && tag(t) == DEF {
        s.alias = Some(aux(t));
    }
    let ways = match tag(t) {
        _ if !s.seen.insert(store::word(t)) || at > 1 << 14 => 0..0,
        DEF => {
            0..if crate::native::binding(g, t) == 0 {
                2
            } else {
                1
            }
        }
        DATA if aux(t) == s.sorts[1] => 0..1,
        DATA if aux(t) == s.sorts[2] => 1..2,
        CLO | WCLO => 0..1,
        APP | CASES | PI | LAM | LAMP | LET | THE | CON | CON1 | TUPLE => 0..len(t),
        _ => 0..0,
    };
    s.ways.extend(ways.map(|k| (at, k)));
    s.ways.pop_front().map(|way| s.now = way).is_some()
}

pub fn source(a: &Advice) -> usize {
    a.native.now.0
}

pub fn way(a: &Advice) -> usize {
    a.native.now.1
}

/// The place of the text that a letter is likely to mean.
pub fn pick(a: &Advice, g: &G, near: &Vec<T>, ch: u8) -> usize {
    let s = &a.native;
    let first = |test: &dyn Fn(T) -> bool| near.iter().position(|&t| test(t));
    let sort = |k| first(&|t| tag(t) == DATA && code_of(s, t, 0) == k);
    let typed = |t, code| tag(t) == DEF && s.types.get(&aux(t)) == Some(&code);
    let bound = |t| crate::native::binding(g, t);
    let found = match ch {
        b'O' if let Some(at) = first(&|t| bound(t) % 32 == 6) => {
            first(&|t| tag(t) == DATA && aux(t) == bound(near[at]) / 32 * PAIR)
        }
        b'N' | b'O' | b'C' | b'T' => sort(laws::sort(ch)).or(sort(1)),
        b'u' => first(&|t| matches!(tag(t), RECORD | RECTY) && !has_params(t)),
        b'Z' | b'F' => first(&|t| tag(t) == APP && len(t) > 2 && typed(kid(t, 0), 11176))
            .and_then(|at| first(&|t| same(t, kid(near[at], if ch == b'Z' { 1 } else { 2 })))),
        _ => match laws::letter(ch) {
            (3, _, op) => first(&|t| bound(t) % 32 == op),
            (_, code, _) => first(&|t| {
                typed(t, code) && bound(t) == 0 && !same(t, near[0]) && s.alias != Some(aux(t))
            }),
        },
    };
    found.unwrap_or_else(|| stop(Stop::No(INVALID_SIGNATURE)))
}

/// Counts the steps of `chars::find`, which tries `t` at each place of `s`.
pub fn search(a: &mut Advice, s: &Vec<u64>, t: &Vec<u64>) {
    for k in 0..s.len() {
        let alike = s[k..].iter().zip(t).take_while(|(x, y)| x == y).count();
        tick(a, alike as u64 / 16);
        if alike == t.len() {
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One step counts for one below 16 digits, and from there for an eighth as many as there are digits.
    #[test]
    fn the_weight_starts_at_sixteen_digits() {
        let weights = [
            (WIDE - 1, 0),
            (WIDE, 1),
            (48 * 15, 1),
            (48 * 15 + 1, 2),
            (48 * 23, 2),
            (48 * 23 + 1, 3),
        ];
        for (bits, weight) in weights {
            let mut a = Advice {
                most: 1000,
                ..Advice::default()
            };
            met_numeral(&mut a, bits, 0);
            assert_eq!(a.native.weight, weight, "{bits}");
        }
    }

    /// The answer is 1, and the base is still converted in full.
    #[test]
    fn a_power_with_exponent_zero_costs_the_reading_of_its_base() {
        let words = 1 << 20;
        assert_eq!(power(64 * words, 0, words + 2), Some(words + 2));
        assert_eq!(power(2, 3, 2), Some(1));
        assert_eq!(power(1 << 20, 1 << 20, 2), None);
    }

    #[test]
    fn a_wide_numeral_lowers_the_limit_of_the_other_work() {
        let mut a = Advice {
            most: 10_000_000,
            ..Advice::default()
        };
        met_numeral(&mut a, 63, 5);
        walked(&mut a, 100);
        assert_eq!(a.most, 10_000_000);
        // (`suc` leads from 64 bits to two words, unseen)
        let mut near = Advice {
            most: 10_000_000,
            ..Advice::default()
        };
        walked(&mut near, 100);
        met_numeral(&mut near, 64, 0);
        assert_eq!(near.most, 10_000_000 - 12800);
        // (without texts, a few words are not weighted, but the walk from before counts)
        met_numeral(&mut a, 512, 0);
        assert_eq!(a.most, 10_000_000 - 12800);
        walked(&mut a, 3);
        assert_eq!(a.most, 10_000_000 - 12800);
        walked(&mut a, 100);
        assert_eq!(a.most, 10_000_000 - 25600);
        met_numeral(&mut a, 48 * 512, 995);
        assert_eq!(a.most, 1000 + 9_999_000 / 64 - 25600);
        // (the walks count 128 times more, and they and the 500 of other work 64 times, beside the 1000 of the operations)
        a.spent = 1500;
        assert_eq!(charged(&a), 1000 + (500 + 200 * 128) * 64);
        // (a narrower one later takes nothing back)
        met_numeral(&mut a, 128, 0);
        assert_eq!(a.most, 1000 + 9_999_000 / 64 - 25600);
    }

    #[test]
    fn the_first_definition_is_noted_once_in_a_task() {
        let mut state = State::default();
        assert!(state.first_note(0, 0));
        assert!(!state.first_note(0, 0));
        assert!(state.first_note(1, 0));
        assert!(state.first_note(0, 7));
        state.begin_task();
        assert!(state.first_note(0, 0));
    }
}
