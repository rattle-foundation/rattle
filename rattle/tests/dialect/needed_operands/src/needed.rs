// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The type of an operand that waits is needed before the body ends, so the comparison is settled then.

mod through {
    #[derive(Debug, Default)]
    struct Window {
        low: u32,
        width: u32,
    }
    type Fault = std::num::ParseIntError;
    fn difference(window: &mut Window, a: &str, b: &str) -> Result<bool, Fault> {
        let low = a.parse()?;
        let high = b.parse()?;
        if low > high {
            return Ok(false);
        }
        window.low = low;
        window.width = (high - low).min(100);
        Ok(true)
    }
    fn difference_by_let(window: &mut Window, a: &str, b: &str) -> Result<u32, Fault> {
        let low = a.parse()?;
        let high = b.parse()?;
        if low == high {
            return Ok(0);
        }
        window.low = low;
        let width = high - low;
        Ok(width.count_ones())
    }
    fn sum(window: &mut Window, a: &str, b: &str) -> Result<u32, Fault> {
        let low = a.parse()?;
        let high = b.parse()?;
        if low >= high {
            return Ok(0);
        }
        window.low = low;
        let sum = window.low + high;
        Ok(sum.leading_zeros())
    }
    fn negated(start: i64, a: &str, b: &str) -> Option<i64> {
        let mut low = a.parse().ok()?;
        let high = b.parse().ok()?;
        if low >= high {
            low = start;
        }
        let sum: i64 = low;
        Some((-high).abs() + sum)
    }
    fn inverted(start: u8, a: &str, b: &str) -> Option<u32> {
        let mut low = a.parse().ok()?;
        let high = b.parse().ok()?;
        if low >= high {
            low = start;
        }
        Some((!high).count_ones() + u32::from(low))
    }
    fn element(names: &[&str], a: &str, b: &str) -> Option<usize> {
        let first = a.parse().ok()?;
        let last = b.parse().ok()?;
        if first > last {
            return None;
        }
        let first: usize = first;
        Some(names[first].len() * names[last].len())
    }
    pub fn run() {
        let mut window = Window::default();
        println!("{:?} {window:?}", difference(&mut window, "3", "500"));
        println!("{:?}", difference_by_let(&mut window, "3", "10"));
        println!("{:?} {window:?}", sum(&mut window, "4", "10"));
        println!("{:?}", negated(4, "5", "3"));
        println!("{:?}", inverted(4, "5", "3"));
        println!("{:?}", element(&["a", "bb", "ccc"], "1", "2"));
    }
}

mod behind_reference {
    use std::collections::BTreeMap;
    #[derive(Debug, Clone, PartialEq, PartialOrd)]
    enum Shape {
        Round(u32),
        Square { side: u32 },
    }
    type Known<'a> = Option<&'a Shape>;
    #[derive(Default)]
    struct Pair<'a>(Known<'a>, u32);
    /// Finds under a name what the caller asks for.
    trait Find<'a>: Sized {
        fn find(all: &'a BTreeMap<&str, Shape>, name: &str) -> Option<Self>;
    }
    impl<'a> Find<'a> for &'a Shape {
        fn find(all: &'a BTreeMap<&str, Shape>, name: &str) -> Option<&'a Shape> {
            all.get(name)
        }
    }
    impl<'a> Find<'a> for Shape {
        fn find(all: &'a BTreeMap<&str, Shape>, name: &str) -> Option<Shape> {
            all.get(name).cloned()
        }
    }
    fn find<'a, T: Find<'a>>(all: &'a BTreeMap<&str, Shape>, name: &str) -> Option<T> {
        T::find(all, name)
    }
    fn by_match<'a>(all: &'a BTreeMap<&str, Shape>, pair: &mut Pair<'a>) -> Option<u32> {
        let one = find(all, "one")?;
        let two = find(all, "two")?;
        if one >= two {
            return None;
        }
        pair.0 = Some(one);
        match two {
            Shape::Round(size) => Some(size.pow(2)),
            Shape::Square { side } => Some(side.count_ones()),
        }
    }
    fn by_if_let<'a>(all: &'a BTreeMap<&str, Shape>, pair: &mut Pair<'a>) -> Option<u32> {
        let one = find(all, "one")?;
        let two = find(all, "two")?;
        if one > two {
            return None;
        }
        pair.0 = Some(one);
        if let Shape::Square { side } = two {
            pair.1 = *side;
        }
        Some(pair.1)
    }
    pub fn run() {
        let all = BTreeMap::from([("one", Shape::Round(3)), ("two", Shape::Square { side: 7 })]);
        let mut pair = Pair::default();
        println!("{:?}", by_match(&all, &mut pair));
        println!("{:?} {:?}", by_if_let(&all, &mut pair), pair.0);
    }
}

mod reference_plus {
    use std::collections::BTreeMap;
    trait Find<'a>: Sized {
        fn find(all: &'a BTreeMap<&str, u32>, name: &str) -> Option<Self>;
    }
    impl<'a> Find<'a> for &'a u32 {
        fn find(all: &'a BTreeMap<&str, u32>, name: &str) -> Option<&'a u32> {
            all.get(name)
        }
    }
    impl<'a> Find<'a> for u32 {
        fn find(all: &'a BTreeMap<&str, u32>, name: &str) -> Option<u32> {
            all.get(name).copied()
        }
    }
    fn find<'a, T: Find<'a>>(all: &'a BTreeMap<&str, u32>, name: &str) -> Option<T> {
        T::find(all, name)
    }
    struct Range<'a> {
        low: &'a u32,
        end: u32,
    }
    fn range<'a>(all: &'a BTreeMap<&str, u32>) -> Option<Range<'a>> {
        let low = find(all, "low")?;
        let high = find(all, "high")?;
        if low > high {
            return None;
        }
        let mut range = Range { low, end: 0 };
        range.end = high + 1;
        let past = high + 2;
        range.end += past.count_ones();
        Some(range)
    }
    pub fn run() {
        let all = BTreeMap::from([("low", 3), ("high", 7)]);
        println!("{:?}", range(&all).map(|it| (*it.low, it.end)));
    }
}

mod literal_meanwhile {
    trait Kind {
        fn kind(&self) -> &'static str;
    }
    macro_rules! kinds {
    ($($t:ty),*) => { $(impl Kind for $t { fn kind(&self) -> &'static str { stringify!($t) } })* };
}
    kinds!(u8, i32, i64, f32, f64);
    fn make<T: From<u8>>(n: u8) -> T {
        T::from(n)
    }
    fn literal() -> String {
        let mut a = make(1);
        let mut b = make(2);
        let same = a == b;
        a = 3u8;
        b = 4;
        format!(
            "{} {} {} {same} {a}",
            b.kind(),
            b.leading_zeros(),
            size_of_val(&b)
        )
    }
    fn literal_first() -> String {
        let mut a = make(1);
        let mut b = make(2);
        let same = a == b;
        b = 4;
        a = 3u8;
        format!("{} {} {same} {a}", b.kind(), b.leading_zeros())
    }
    fn float() -> String {
        let mut a = make(1);
        let mut b = make(2);
        let less = a < b;
        a = 3f32;
        b = 4.5;
        format!("{} {} {less} {a}", b.kind(), b.sqrt())
    }
    fn matched() -> String {
        let mut a = make(1);
        let b = make(2);
        let less = a < b;
        a = 3i64;
        match b {
            1 => "one".to_string(),
            2 => format!("{} {} {less} {a}", b.kind(), b.leading_zeros()),
            _ => b.pow(2).to_string(),
        }
    }
    fn wrapping() -> String {
        let mut a = make(1);
        let mut b = make(2);
        let same = a == b;
        a = 3u8;
        b = 0;
        format!("{:?} {same} {a}", b.checked_sub(1))
    }
    pub fn run() {
        println!("{}", literal());
        println!("{}", literal_first());
        println!("{}", float());
        println!("{}", matched());
        println!("{}", wrapping());
    }
}

mod called {
    fn make<T: From<fn(u8) -> u8>>(f: fn(u8) -> u8) -> T {
        T::from(f)
    }
    fn double(x: u8) -> u8 {
        x * 2
    }
    pub fn run() {
        let mut a = make(double);
        let b = make(double);
        // Only type-checked: Rust leaves open whether two pointers to one function are equal.
        let _same = a == b;
        a = double as fn(u8) -> u8;
        println!("{} {}", b(3), a(4));
    }
}

mod looped_over {
    use std::collections::BTreeMap;
    trait Read: Sized {
        fn read(text: &str) -> Option<Self>;
    }
    impl Read for u32 {
        fn read(text: &str) -> Option<u32> {
            text.trim().parse().ok()
        }
    }
    impl<T: Read> Read for Vec<T> {
        fn read(text: &str) -> Option<Vec<T>> {
            text.split(',').map(T::read).collect()
        }
    }
    impl<T: Read + Copy + Default, const N: usize> Read for [T; N] {
        fn read(text: &str) -> Option<[T; N]> {
            let list: Vec<T> = Read::read(text)?;
            list.try_into().ok()
        }
    }
    impl<K: Read + Ord, V: Read> Read for BTreeMap<K, V> {
        fn read(text: &str) -> Option<BTreeMap<K, V>> {
            text.split(',')
                .map(|it| {
                    it.split_once('=')
                        .and_then(|(k, v)| Some((K::read(k)?, V::read(v)?)))
                })
                .collect()
        }
    }
    fn read<T: Read>(text: &str) -> Option<T> {
        T::read(text)
    }
    #[derive(Debug, Default)]
    struct State {
        row: [u32; 3],
        list: Vec<u32>,
        names: BTreeMap<u32, u32>,
    }
    impl State {
        fn rows(&mut self, a: &str, b: &str) -> Option<u32> {
            let before = read(a)?;
            let after = read(b)?;
            if before <= after {
                return Some(0);
            }
            self.row = before;
            let mut bits = 0;
            for one in after {
                bits += one.count_ones();
            }
            Some(bits)
        }
        fn rows_lent(&mut self, a: &str, b: &str) -> Option<u32> {
            let before = read(a)?;
            let after = read(b)?;
            if before >= after {
                return Some(0);
            }
            self.row = before;
            let mut bits = 0;
            for one in &after {
                bits += one.leading_zeros();
            }
            Some(bits)
        }
        fn map(&mut self, a: &str, b: &str) -> Option<u32> {
            let before = read(a)?;
            let after = read(b)?;
            if before == after {
                return Some(0);
            }
            self.names = before;
            let mut sum = 0;
            for (key, value) in &after {
                sum += key.pow(2) + value.count_ones();
            }
            Some(sum)
        }
        fn list(&mut self, a: &str, b: &str) -> Option<u32> {
            let before = read(a)?;
            let after = read(b)?;
            if before < after {
                self.list = before;
                let mut bits = 0;
                for one in after {
                    bits += one.count_ones();
                }
                return Some(bits);
            }
            None
        }
    }
    pub fn run() {
        let mut state = State::default();
        println!("{:?} {:?}", state.rows("5,2,3", "4,5,7"), state.row);
        println!("{:?} {:?}", state.rows_lent("1,2,3", "4,5,7"), state.row);
        println!("{:?} {:?}", state.map("1=2,3=4", "4=5,7=8"), state.names);
        println!("{:?} {:?}", state.list("1,2", "4,5,7"), state.list);
    }
}

mod text_lent {
    use std::fmt::Display;
    #[derive(Debug, Default)]
    struct Range {
        first: String,
        last: String,
        size: usize,
    }
    fn width(text: &str) -> usize {
        text.chars().count()
    }
    fn show(it: &dyn Display) -> String {
        format!("<{it}>")
    }
    struct Label<'a> {
        text: &'a str,
    }
    impl Range {
        fn by_call(&mut self, first: impl Into<String>, last: &str) -> bool {
            let first = first.into();
            let last = last.parse().unwrap_or_default();
            if first > last {
                return false;
            }
            self.first = first;
            self.size = width(&last);
            self.last = last;
            true
        }
        fn by_let(&mut self, first: &str, last: &str) -> usize {
            let first = first.parse().unwrap_or_default();
            let last = last.parse().unwrap_or_default();
            let swapped = first > last;
            self.first = first;
            let text: &str = &last;
            text.len() + swapped as usize
        }
        fn by_field(&mut self, first: &str, last: &str) -> usize {
            let first = first.parse().unwrap_or_default();
            let last = last.parse().unwrap_or_default();
            if first >= last {
                return 0;
            }
            self.first = first;
            let label = Label { text: &last };
            label.text.len()
        }
        fn by_push(&mut self, first: &str, last: &str) -> String {
            let first = first.parse().unwrap_or_default();
            let last = last.parse().unwrap_or_default();
            let sign = if first < last { "-" } else { "+" };
            self.first = first;
            let mut all = self.first.clone() + sign;
            all.push_str(&last);
            all += &last;
            all
        }
        fn by_dyn(&mut self, first: &str, last: &str) -> String {
            let first = first.parse().unwrap_or_default();
            let last = last.parse().unwrap_or_default();
            let sign = if first < last { "-" } else { "+" };
            self.first = first;
            show(&last) + sign
        }
        fn by_branch(&mut self, first: &str, last: &str) -> usize {
            let first = first.parse().unwrap_or_default();
            let last = last.parse().unwrap_or_default();
            let less = first < last;
            self.first = first;
            let shown = if less { "less" } else { &last };
            shown.len()
        }
    }
    pub fn run() {
        let mut range = Range::default();
        println!("{} {range:?}", range.by_call("abc", "abde"));
        println!("{} {range:?}", range.by_let("b", "abde"));
        println!("{} {range:?}", range.by_field("a", "abde"));
        println!("{} {range:?}", range.by_push("a", "abde"));
        println!("{} {range:?}", range.by_dyn("a", "abde"));
        println!("{} {range:?}", range.by_branch("x", "abde"));
    }
}

mod own_signs {
    use std::ops::{Neg, Not};
    #[derive(Debug, Clone, Copy, PartialEq, PartialOrd, Default)]
    struct Offset(i32);
    #[derive(Debug, Clone, Copy, PartialEq, Default)]
    struct Mask(u8);
    impl Neg for Offset {
        type Output = Offset;
        fn neg(self) -> Offset {
            Offset(-self.0)
        }
    }
    impl Not for Mask {
        type Output = u32;
        fn not(self) -> u32 {
            (!self.0).count_ones()
        }
    }
    impl std::str::FromStr for Offset {
        type Err = std::num::ParseIntError;
        fn from_str(text: &str) -> Result<Offset, Self::Err> {
            Ok(Offset(text.parse()?))
        }
    }
    struct Shift {
        by: Offset,
        back: Offset,
    }
    fn read(shift: &mut Shift, a: &str, b: &str) -> Result<(), std::num::ParseIntError> {
        let by = a.parse()?;
        let back = b.parse()?;
        if by <= back {
            return Ok(());
        }
        shift.by = by;
        shift.back = -back;
        Ok(())
    }
    fn masks() -> u32 {
        let mut one = Default::default();
        let two = Default::default();
        let same = one == two;
        one = Mask(3);
        !two + !one + same as u32
    }
    pub fn run() {
        let mut shift = Shift {
            by: Offset(0),
            back: Offset(0),
        };
        println!(
            "{:?} {:?} {:?}",
            read(&mut shift, "5", "3"),
            shift.by,
            shift.back
        );
        println!("{}", masks());
    }
}

pub fn run() {
    through::run();
    behind_reference::run();
    reference_plus::run();
    literal_meanwhile::run();
    called::run();
    looped_over::run();
    text_lent::run();
    own_signs::run();
}
