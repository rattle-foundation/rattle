// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `BTreeMap`, `BTreeSet`, `VecDeque` and `BinaryHeap`: ranges, entries and the order of iteration.

use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet, BinaryHeap, VecDeque};

/// The same numbers on every run.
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
}

fn map(rng: &mut Rng, rounds: usize, spread: u64) {
    let mut m = BTreeMap::new();
    let mut s = BTreeSet::new();
    for step in 0..rounds {
        let k = rng.below(spread) as i32;
        let other = rng.below(spread) as i32;
        let (lo, hi) = if k < other { (k, other) } else { (other, k) };
        match rng.below(14) {
            0 | 1 | 2 => println!("insert {k} {:?}", m.insert(k, step)),
            3 => println!("remove {k} {:?} {:?}", m.remove(&k), m.get(&k)),
            4 => *m.entry(k).or_insert(0) += 1,
            5 => {
                m.entry(k).and_modify(|v| *v *= 2).or_insert_with(|| step + 1);
            }
            6 => println!("range {lo}..{hi} {:?}", m.range(lo..hi).collect::<Vec<_>>()),
            7 => println!("range back {:?} {:?}", m.range(..=k).next_back(), m.range(k..).next()),
            8 => println!("ends {:?} {:?}", m.first_key_value(), m.last_key_value()),
            9 => println!("pop {:?} {:?}", m.pop_first(), m.pop_last()),
            10 => {
                for (_, v) in m.range_mut(lo..=hi) {
                    *v += 100;
                }
            }
            11 => {
                let tail = m.split_off(&k);
                println!("split {m:?} | {tail:?}");
                let mut tail = tail;
                m.append(&mut tail);
            }
            12 => println!("get {:?} {} {:?}", m.get_key_value(&k), m.contains_key(&k), m.len()),
            _ => m.retain(|a, _| (*a + k) % 5 != 0),
        }
        if rng.below(2) == 0 {
            println!("set insert {}", s.insert(k));
        } else if rng.below(3) == 0 {
            println!("set remove {}", s.remove(&k));
        }
        if step % 17 == 0 {
            let t: BTreeSet<i32> = (0..6).map(|_| rng.below(spread) as i32).collect();
            println!("{m:?}");
            println!("{s:?} {t:?}");
            println!("union {:?}", s.union(&t).collect::<Vec<_>>());
            println!("inter {:?}", s.intersection(&t).collect::<Vec<_>>());
            println!("diff {:?}", s.difference(&t).collect::<Vec<_>>());
            println!("sym {:?}", s.symmetric_difference(&t).collect::<Vec<_>>());
            println!("sub {} {} {}", s.is_subset(&t), s.is_disjoint(&t), t.is_superset(&s));
            println!("range {:?}", s.range(lo..).rev().collect::<Vec<_>>());
            println!("keys {:?} {:?}", m.keys().rev().collect::<Vec<_>>(), m.values().collect::<Vec<_>>());
            println!("ends {:?} {:?} {:?}", s.first(), s.last(), s.get(&k));
        }
    }
    println!("{:?}", m.into_iter().collect::<Vec<_>>());
}

fn deque(rng: &mut Rng, rounds: usize) {
    let mut q: VecDeque<i32> = VecDeque::new();
    for step in 0..rounds {
        let n = q.len() as u64;
        let i = rng.below(n + 1) as usize;
        let j = i + rng.below(n - i as u64 + 1) as usize;
        match rng.below(16) {
            0 | 1 => q.push_back(step as i32),
            2 | 3 => q.push_front(step as i32),
            4 => println!("pop {:?} {:?}", q.pop_front(), q.pop_back()),
            5 => q.insert(i, -5),
            6 => println!("remove {:?}", q.remove(i)),
            7 => println!("drain {:?}", q.drain(i..j).collect::<Vec<_>>()),
            8 => q.rotate_left(i),
            9 => q.rotate_right(i),
            10 => {
                let mut tail = q.split_off(i);
                tail.append(&mut q);
                q = tail;
            }
            11 => println!("range {:?}", q.range(i..j).collect::<Vec<_>>()),
            12 => q.make_contiguous().sort(),
            13 => q.retain(|x| x % 3 != 0),
            14 => println!("ends {:?} {:?} {:?} {:?}", q.front(), q.back(), q.get(i), q.contains(&-5)),
            _ => {
                if i < q.len() {
                    println!("swap {:?} {:?}", q.swap_remove_back(i), q.swap_remove_front(0));
                }
            }
        }
        println!("q {q:?}");
    }
    println!("{:?}", q.iter().rev().collect::<Vec<_>>());
    println!("{:?}", q.binary_search(&5).is_ok());
}

fn heap(rng: &mut Rng, rounds: usize) {
    let mut h = BinaryHeap::new();
    let mut r = BinaryHeap::new();
    for step in 0..rounds {
        let k = rng.below(30) as i32;
        match rng.below(7) {
            0 | 1 | 2 => {
                h.push((k, step % 4));
                r.push(Reverse(k));
            }
            3 => println!("pop {:?} {:?}", h.pop(), r.pop()),
            4 => println!("peek {:?} {:?} {}", h.peek(), r.peek(), h.len()),
            5 => h.retain(|p| p.0 % 4 != 0),
            _ => h.extend([(k, 9), (k + 1, 9)]),
        }
    }
    println!("sorted {:?}", h.clone().into_sorted_vec());
    let mut order = Vec::new();
    while let Some(p) = h.pop() {
        order.push(p);
    }
    println!("{order:?}");
    let from: BinaryHeap<i32> = vec![3, 1, 4, 1, 5, 9, 2, 6].into();
    println!("{:?}", from.into_sorted_vec());
}

fn main() {
    let mut rng = Rng(0xfeedface12345678);
    for (rounds, spread) in [(60, 8), (300, 40), (900, 1000), (400, 4)] {
        println!("== map {rounds} {spread}");
        map(&mut rng, rounds, spread);
    }
    for rounds in [40, 500] {
        println!("== deque {rounds}");
        deque(&mut rng, rounds);
    }
    for rounds in [20, 600] {
        println!("== heap {rounds}");
        heap(&mut rng, rounds);
    }
    println!("== big");
    let mut m = BTreeMap::new();
    for _ in 0..20_000 {
        m.insert(rng.below(5_000), 1u64);
        m.remove(&rng.below(5_000));
    }
    println!("{} {:?} {:?}", m.len(), m.keys().sum::<u64>(), m.range(100..140).map(|p| *p.0).collect::<Vec<_>>());
}
