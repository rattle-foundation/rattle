// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Neither operand has a type yet, or one has only a part of it.

mod associated {
    use std::fmt::Debug;

    /// Counts how often a new record is set, and shows the old one.
    fn records<I>(items: I) -> usize
    where
        I: Iterator,
        I::Item: PartialOrd + Clone + Debug,
    {
        let mut best = None;
        let mut count = 0;
        for item in items {
            if let Some(old) = &best {
                if item <= *old {
                    continue;
                }
                let kept = old.clone();
                println!("{item:?} beats {kept:?}");
            }
            best = Some(item);
            count += 1;
        }
        count
    }

    /// Runs of equal elements, each with its length.
    fn runs<I>(items: I) -> Vec<(I::Item, usize)>
    where
        I: IntoIterator,
        I::Item: PartialEq + ToString + Clone,
    {
        let mut all = Vec::new();
        let mut last = None;
        let mut length = 0;
        for item in items {
            if let Some(old) = &last {
                if item == *old {
                    length += 1;
                    continue;
                }
                println!("end of {}", old.to_string());
                all.push((old.clone(), length));
            }
            last = Some(item);
            length = 1;
        }
        if let Some(old) = last {
            all.push((old, length));
        }
        all
    }

    pub fn run() {
        println!("{}", records([3, 1, 4, 1, 5, 9, 2, 6].into_iter()));
        println!("{}", records("some words in a line".split(' ')));
        println!("{:?}", runs("aabccc".chars()));
        println!("{:?}", runs(vec![1.5, 1.5, 2.0]));
    }
}

mod assigned {
    #[derive(Debug, Clone, Copy, Default, PartialEq, PartialOrd)]
    struct Point {
        x: i32,
        y: i32,
    }
    fn field(start: Point) -> i32 {
        let mut low = Default::default();
        let high = Default::default();
        let same = low == high;
        low = start;
        if same { high.x + low.x } else { 0 }
    }
    fn method(start: u8) -> Option<u8> {
        let mut low = Default::default();
        let high = Default::default();
        let less = low < high;
        low = start;
        if less { None } else { high.checked_add(low) }
    }
    fn tuple(start: (u8, u8)) -> u8 {
        let mut low = Default::default();
        let high = Default::default();
        let same = low == high;
        low = start;
        if same { high.1 + low.0 } else { 0 }
    }
    fn matched(start: Option<u8>) -> u8 {
        let mut low = Default::default();
        let high = Default::default();
        let same = low == high;
        low = start;
        match high {
            Some(it) if same => it,
            _ => low.unwrap_or(9),
        }
    }
    fn cast(start: u8) -> u64 {
        let mut low = Default::default();
        let high = Default::default();
        let same = low == high;
        low = start;
        if same { high as u64 + low as u64 } else { 0 }
    }
    pub fn run() {
        println!("{}", field(Point { x: 1, y: 2 }));
        println!("{:?}", method(3));
        println!("{}", tuple((4, 5)));
        println!("{}", matched(Some(6)));
        println!("{}", cast(7));
    }
}

mod associated_keys {
    use std::collections::BTreeMap;
    use std::fmt::{Debug, Display};

    trait Graph {
        type Node: Copy + PartialEq + Debug;
        type Cost: Copy + PartialOrd + Display + Into<f64>;
        fn next(&self, from: Self::Node) -> Vec<(Self::Node, Self::Cost)>;
    }

    struct Grid(i32);
    impl Graph for Grid {
        type Node = (i32, i32);
        type Cost = f32;
        fn next(&self, (x, y): (i32, i32)) -> Vec<((i32, i32), f32)> {
            let mut all = vec![];
            for (dx, dy, cost) in [(1, 0, 1.0), (0, 1, 1.5), (1, 1, 0.75)] {
                if x + dx < self.0 && y + dy < self.0 {
                    all.push(((x + dx, y + dy), cost));
                }
            }
            all
        }
    }

    /// Follows the cheapest edge, and says how much cheaper it was than the best so far.
    fn greedy<G: Graph>(graph: &G, mut at: G::Node, goal: G::Node) -> f64 {
        let mut total = 0.0;
        while at != goal {
            let mut best = None;
            for (node, cost) in graph.next(at) {
                if let Some((_, known)) = best {
                    if cost >= known {
                        continue;
                    }
                    let known: f64 = known.into();
                    println!("{cost} is cheaper than {known}");
                }
                best = Some((node, cost));
            }
            let Some((node, cost)) = best else { break };
            total += cost.into();
            at = node;
        }
        total
    }

    trait Tokens {
        type Token: PartialEq + Clone + Display;
        fn take(&mut self) -> Option<Self::Token>;
    }
    struct Words<'a>(std::str::SplitWhitespace<'a>);
    impl<'a> Tokens for Words<'a> {
        type Token = &'a str;
        fn take(&mut self) -> Option<&'a str> {
            self.0.next()
        }
    }
    /// Skips repeated tokens, and shows what it skipped.
    fn squeeze<T: Tokens>(mut tokens: T) -> Vec<T::Token> {
        let mut kept = Vec::new();
        let mut last = None;
        while let Some(token) = tokens.take() {
            if let Some(before) = last {
                if token == before {
                    let shown = before.to_string();
                    println!("again {shown}");
                }
            }
            kept.push(token.clone());
            last = Some(token);
        }
        kept
    }

    pub fn run() {
        println!("{}", greedy(&Grid(4), (0, 0), (3, 3)));
        println!("{:?}", squeeze(Words("a a b c c c d".split_whitespace())));
        let _: BTreeMap<u8, u8> = BTreeMap::new();
    }
}

mod parsed {
    use std::num::ParseIntError;
    #[derive(Debug)]
    struct Window {
        low: u32,
        high: u32,
        most: u32,
    }
    #[derive(Debug)]
    enum Fault {
        Number(ParseIntError),
        Order,
        Shape,
    }
    impl From<ParseIntError> for Fault {
        fn from(error: ParseIntError) -> Fault {
            Fault::Number(error)
        }
    }
    impl Window {
        fn set(&mut self, text: &str) -> Result<(), Fault> {
            let (low, high) = text.split_once("..").ok_or(Fault::Shape)?;
            let low = low.trim().parse()?;
            let high = high.trim().parse()?;
            if low > high {
                return Err(Fault::Order);
            }
            self.low = low;
            self.high = high.min(self.most);
            Ok(())
        }
    }
    fn steps(text: &str) -> Option<u64> {
        let mut parts = text.split('/');
        let from = parts.next()?.parse().ok()?;
        let to = parts.next()?.parse().ok()?;
        if from == to {
            return Some(0);
        }
        let from: i64 = from;
        Some(to.abs_diff(from))
    }
    pub fn run() {
        let mut window = Window {
            low: 0,
            high: 0,
            most: 50,
        };
        for text in ["3..10", "5..90", "9..2", "x..1", "4"] {
            println!("{:?}", window.set(text));
            println!("{window:?}");
        }
        println!("{:?} {:?} {:?}", steps("3/10"), steps("10/3"), steps("7/7"));
    }
}

mod stored_text {
    pub fn run() {
        let same = |a, b| a == b;
        println!("{}", same(String::from("a"), "a"));
        let same = |a, b| a == b;
        println!("{}", same("a", String::from("a")));
        let same = |a, b| a == b;
        println!("{}", same(vec![1, 2], [1, 2]));
        let same = |a, b| a == b;
        println!("{}", same(&[1u8, 2][..], vec![1, 2]));
        let find = |list: &Vec<_>, x| list.iter().position(|it| it == x);
        println!(
            "{:?}",
            find(&vec![String::from("a"), String::from("b")], "b")
        );
    }
}

mod stored_text_each {
    pub fn run() {
        let names = vec![String::from("ann"), String::from("bob")];
        let same = |a, b| a == b;
        println!("{}", same(&names[0], "ann"));
        let is = |a, b| a == b;
        println!(
            "{}",
            names.iter().filter(|it| is(it.as_str(), "bob")).count()
        );
        let differs = |a, b| a != b;
        println!("{}", differs(names[1].clone(), names[0].clone()));
        let check =
            |what, got, wanted| println!("{what}: {}", if got == wanted { "ok" } else { "failed" });
        check("text", String::from("x").repeat(2), "xx");
    }
}

mod at_the_end {
    #[derive(Debug, Default)]
    struct Names {
        first: String,
        count: usize,
    }
    fn set(names: &mut Names, first: &str, last: &str) -> bool {
        let first = first.into();
        let last = last.into();
        if first > last {
            return false;
        }
        if last == "none" {
            names.count += 1;
        }
        names.first = first;
        true
    }
    pub fn run() {
        let mut names = Names::default();
        println!("{} {names:?}", set(&mut names, "a", "none"));
    }
}

mod generic {
    use std::ops::{Add, Sub};
    trait Clock {
        type Time: Copy + PartialOrd + Sub<Output = Self::Span> + Default;
        type Span: Copy + PartialOrd + Add<Output = Self::Span> + Default + Into<u64>;
        fn now(&mut self) -> Self::Time;
    }
    struct Steps(u32);
    impl Clock for Steps {
        type Time = u32;
        type Span = u32;
        fn now(&mut self) -> u32 {
            self.0 += 3;
            self.0
        }
    }
    fn longest<C: Clock>(clock: &mut C, rounds: u32) -> u64 {
        let mut last = Default::default();
        let mut longest: C::Span = Default::default();
        for _ in 0..rounds {
            let now = clock.now();
            if now > last {
                let gap = now - last;
                if gap > longest {
                    longest = gap;
                }
            }
            last = now;
        }
        longest.into()
    }
    fn longest_kept<C: Clock>(clock: &mut C, rounds: u32) -> u64 {
        let mut kept = None;
        let mut sum = C::Span::default();
        for _ in 0..rounds {
            let now = clock.now();
            if let Some(before) = kept
                && now >= before
            {
                let back = before - now + (now - before);
                sum = sum + back;
            }
            kept = Some(now);
        }
        sum.into()
    }
    fn spans<C: Clock>(clock: &mut C) -> u64 {
        let start = clock.now();
        let end = Default::default();
        if start < end {
            return 0;
        }
        let turned = end - end;
        let doubled = turned + turned;
        doubled.into()
    }
    fn lists<I>(all: I) -> u32
    where
        I: Iterator,
        I::Item: PartialOrd + Default + IntoIterator<Item = u32> + Clone,
    {
        let mut last = Default::default();
        let mut sum = 0;
        for list in all {
            if list > last {
                for one in last {
                    sum += one.count_ones();
                }
            }
            last = list;
        }
        sum
    }
    pub fn run() {
        println!("{}", longest(&mut Steps(0), 4));
        println!("{}", spans(&mut Steps(0)));
        println!("{}", lists([vec![1, 2], vec![3], vec![4]].into_iter()));
        if false {
            println!("{}", longest_kept(&mut Steps(0), 4));
        }
    }
}

pub fn run() {
    associated::run();
    assigned::run();
    associated_keys::run();
    parsed::run();
    stored_text::run();
    stored_text_each::run();
    at_the_end::run();
    generic::run();
}
