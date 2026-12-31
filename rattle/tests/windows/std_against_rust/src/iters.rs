// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! Iterator adapters in chains with random lengths and steps: `size_hint`, `next`, `next_back`, `nth` and
//! `nth_back` in the middle, then what is left.

/// The same numbers on every run.
#[derive(Clone, Copy)]
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }

    /// Any 128 bits, often near an edge of some type.
    fn wide(&mut self) -> u128 {
        let any = ((self.next() as u128) << 64) | self.next() as u128;
        let bits = [7, 8, 15, 16, 31, 32, 63, 64, 127][self.below(9) as usize];
        match self.below(6) {
            0 => any,
            1 => any >> self.below(128),
            2 => (1u128 << bits).wrapping_add(self.below(5) as u128).wrapping_sub(2),
            3 => (self.below(9) as u128).wrapping_sub(4),
            4 => 0u128.wrapping_sub(1u128 << bits).wrapping_add(self.below(5) as u128).wrapping_sub(2),
            _ => u128::MAX >> self.below(128),
        }
    }
}

macro_rules! forward {
    ($rng:ident, $it:expr) => {{
        let mut it = $it;
        for _ in 0..4 {
            let k = $rng.below(4) as usize;
            match $rng.below(3) {
                0 => println!("  next {:?} {:?}", it.next(), it.size_hint()),
                1 => println!("  nth {k} {:?} {:?}", it.nth(k), it.size_hint()),
                _ => println!("  hint {:?}", it.size_hint()),
            }
        }
        println!("  rest {:?}", it.collect::<Vec<_>>());
    }};
}

macro_rules! double {
    ($rng:ident, $it:expr) => {{
        let mut it = $it;
        for _ in 0..6 {
            let k = $rng.below(4) as usize;
            match $rng.below(4) {
                0 => println!("  next {:?} {:?}", it.next(), it.size_hint()),
                1 => println!("  back {:?} {:?}", it.next_back(), it.size_hint()),
                2 => println!("  nth {k} {:?} {:?}", it.nth(k), it.size_hint()),
                _ => println!("  nth_back {k} {:?} {:?}", it.nth_back(k), it.size_hint()),
            }
        }
        println!("  rest {:?}", it.collect::<Vec<_>>());
    }};
}

fn round(rng: &mut Rng) {
    let a: Vec<i32> = (0..rng.below(14)).map(|_| rng.below(20) as i32 - 5).collect();
    let b: Vec<i32> = (0..rng.below(9)).map(|x| x as i32 * 10).collect();
    let k = 1 + rng.below(4) as usize;
    let j = rng.below(6) as usize;
    let lo = rng.below(10) as i32 - 3;
    let hi = lo + rng.below(14) as i32;
    println!("== {a:?} {b:?} {k} {j} {lo} {hi}");
    println!("zip");
    double!(rng, a.iter().zip(b.iter()));
    println!("zip rev");
    double!(rng, a.iter().zip(b.iter().skip(j)).rev());
    println!("chain");
    double!(rng, a.iter().chain(b.iter()).chain(a.iter().rev()));
    println!("chain rev skip");
    forward!(rng, a.iter().chain(&b).rev().skip(j));
    println!("step_by");
    double!(rng, a.iter().step_by(k));
    println!("step_by rev");
    double!(rng, a.iter().copied().chain(b.iter().copied()).collect::<Vec<i32>>().into_iter().step_by(k).rev());
    println!("skip take");
    double!(rng, a.iter().skip(j).take(k + 3));
    println!("take rev");
    double!(rng, a.iter().take(j).rev().enumerate());
    println!("range");
    double!(rng, (lo..hi).step_by(k));
    println!("range rev");
    forward!(rng, (lo..=hi).rev().skip(j).step_by(k));
    println!("skip_while");
    forward!(rng, a.iter().skip_while(|x| **x < 3).chain(b.iter()));
    println!("take_while");
    forward!(rng, a.iter().take_while(|x| **x != 4).zip(lo..));
    println!("map_while");
    forward!(rng, a.iter().map_while(|x| x.checked_sub(lo).filter(|y| *y >= 0)));
    println!("filter");
    double!(rng, a.iter().filter(|x| **x % 2 == 0).map(|x| x * 3));
    println!("filter_map");
    double!(rng, (lo..hi).filter_map(|x| if x % 3 != 0 { Some(x * x) } else { None }).rev());
    println!("flat_map");
    double!(rng, a.iter().flat_map(|x| 0..(*x % 4)));
    println!("flatten");
    double!(rng, a.chunks(k).map(|c| c.to_vec()).flatten());
    println!("scan");
    forward!(rng, a.iter().scan(0, |total, x| {
        *total += x;
        if *total > hi { None } else { Some(*total) }
    }));
    println!("cycle");
    forward!(rng, a.iter().cycle().skip(j).take(3 * k + 5));
    println!("windows");
    double!(rng, a.windows(k).zip(b.iter()));
    println!("chunks rev");
    double!(rng, a.chunks_exact(k).rev().skip(j % 2));
    println!("rchunks");
    double!(rng, a.rchunks(k).step_by(2));
    println!("once empty");
    double!(rng, std::iter::once(&lo).chain(std::iter::empty()).chain(b.iter()));
    println!("repeat");
    forward!(rng, std::iter::repeat_n(k, j).chain(std::iter::successors(Some(1usize), |x| x.checked_mul(10)).take(k)));
    println!("fuse");
    double!(rng, a.iter().fuse().map(|x| *x).inspect(|x| println!("    saw {x}")));
    println!("peek");
    let mut p = a.iter().chain(&b).peekable();
    while let Some(x) = p.next() {
        if p.peek() == Some(&&(x + 10)) {
            println!("  pair {x} {:?} {:?}", p.next(), p.size_hint());
        }
        println!("  if {:?} {:?}", p.next_if(|y| **y < *x), p.next_if_eq(&x));
        println!("  left {:?}", p.size_hint());
        println!("  peek {:?}", p.peek());
    }
    println!("ends");
    println!("  {:?} {:?} {:?}", a.iter().skip(j).last(), a.iter().step_by(k).count(), a.iter().chain(&b).nth(j));
    println!("  {:?} {:?}", a.iter().position(|x| *x > lo), a.iter().rposition(|x| x.abs() > lo));
    println!("  {:?} {:?} {:?}", a.iter().rev().find(|x| **x > lo), a.iter().rfind(|x| **x < 0), a.iter().find_map(|x| x.checked_div(*x - lo)));
    println!("  {} {}", a.iter().fold(String::new(), |s, x| s + &x.to_string()), a.iter().rfold(0i32, |s, x| s.wrapping_mul(3).wrapping_add(*x)));
    println!("  {:?}", a.iter().try_fold(0i8, |s, x| s.checked_add((*x as i8).wrapping_mul(10))));
    println!("  {:?} {:?}", a.iter().try_rfold(0i32, |s, x| if *x < 8 { Ok(s + x) } else { Err(*x) }), a.iter().partition::<Vec<i32>, _>(|x| **x > 0));
    let (l, r): (Vec<i32>, Vec<i32>) = a.iter().zip(&b).map(|(x, y)| (*x, *y)).unzip();
    println!("  {l:?} {r:?} {} {}", a.is_sorted(), a.iter().take(5).product::<i32>());
    println!("  {:?} {:?}", a.iter().max_by(|x, y| (*x % 5).cmp(&(*y % 5))), a.iter().min_by(|x, y| (*x % 5).cmp(&(*y % 5))));
    println!("  {:?} {:?} {}", a.iter().copied().reduce(|x, y| x * 7 % 101 + y), a.iter().cmp(b.iter()) as i8, a.iter().eq(a.iter().rev()));
    println!("  {:?} {}", a.iter().partial_cmp(a.iter().skip(1)), a.iter().any(|x| *x == lo) || a.iter().all(|x| *x > lo));
}

fn main() {
    let mut rng = Rng(0x3c6ef372fe94f82b);
    for _ in 0..120 {
        round(&mut rng);
    }
}
