// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `Vec` and slices: the sorts, `dedup`, `chunks`, `rotate`, `binary_search`, `drain`, `splice`, `retain`.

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

fn list(rng: &mut Rng) -> Vec<i32> {
    let n = if rng.below(10) == 0 { 20 + rng.below(200) } else { rng.below(12) };
    let spread = 1 + rng.below(20);
    (0..n).map(|_| rng.below(spread) as i32 - 3).collect()
}

fn sorts(v: &[i32]) {
    let mut a = v.to_vec();
    a.sort();
    println!("sort {a:?} {}", a.is_sorted());
    let mut b = v.to_vec();
    b.sort_unstable();
    println!("unstable {}", a == b);
    let mut c: Vec<(i32, usize)> = v.iter().copied().zip(0..).collect();
    c.sort_by_key(|p| p.0);
    println!("by_key {c:?}");
    c.sort_by(|x, y| y.0.cmp(&x.0).then(x.1.cmp(&y.1)));
    println!("by {c:?}");
    let mut d = v.to_vec();
    d.sort_by_cached_key(|x| x.to_string());
    println!("cached {d:?}");
    let mut e = v.to_vec();
    e.sort_unstable_by_key(|x| (-x, *x));
    println!("unstable_by_key {e:?}");
    let mut f = v.to_vec();
    f.reverse();
    println!("reverse {f:?}");
    if !v.is_empty() {
        let mut g = v.to_vec();
        let at = v.len() / 2;
        let (_, mid, _) = g.select_nth_unstable(at);
        println!("nth {mid}");
    }
    for x in [-4, -3, 0, 2, 7, 100] {
        print!("{x}:{:?} ", a.binary_search(&x).map_err(|i| i));
        print!("{} {} ", a.partition_point(|y| *y < x), v.contains(&x));
        print!("{:?} {:?} ", a.binary_search_by_key(&x, |y| *y).is_ok(), a.binary_search_by(|y| y.cmp(&x)).is_ok());
    }
    println!();
}

fn views(v: &[i32], k: usize) {
    println!("chunks {:?}", v.chunks(k).collect::<Vec<_>>());
    println!("rchunks {:?}", v.rchunks(k).collect::<Vec<_>>());
    println!("exact {:?} {:?}", v.chunks_exact(k).collect::<Vec<_>>(), v.chunks_exact(k).remainder());
    println!("windows {:?}", v.windows(k).collect::<Vec<_>>());
    println!("split {:?}", v.split(|x| *x == 0).collect::<Vec<_>>());
    println!("splitn {:?}", v.splitn(2, |x| *x == 0).collect::<Vec<_>>());
    println!("first {:?} {:?} {:?}", v.first(), v.last(), v.get(k));
    println!("split_first {:?} {:?}", v.split_first(), v.split_last());
    println!("at {:?} {:?}", v.split_at_checked(k), v.iter().position(|x| *x == 1));
    println!("rpos {:?}", v.iter().rposition(|x| *x == 1));
    println!("max {:?} {:?} {:?}", v.iter().max(), v.iter().min(), v.iter().max_by_key(|x| (**x).abs()));
    println!("min {:?} {:?}", v.iter().min_by_key(|x| (**x).abs()), v.iter().sum::<i32>());
    println!("starts {} {}", v.starts_with(&v[..v.len() / 2]), v.ends_with(&[1]));
    println!("concat {:?}", v.chunks(k).map(|c| c.to_vec()).collect::<Vec<_>>().concat());
    let words: Vec<String> = v.iter().map(|x| x.to_string()).collect();
    println!("join {:?} {:?}", words.join(", "), words.concat());
    println!("repeat {:?}", v[..v.len().min(3)].repeat(2));
    println!("cmp {:?}", v.cmp(&v[..v.len() / 2]));
}

fn edits(rng: &mut Rng, v: &[i32]) {
    let mut a = v.to_vec();
    for _ in 0..12 {
        let n = a.len() as u64;
        let i = rng.below(n + 1) as usize;
        let j = i + rng.below(n - i as u64 + 1) as usize;
        match rng.below(16) {
            0 => a.dedup(),
            1 => a.dedup_by_key(|x| *x / 2),
            2 => a.dedup_by(|x, y| (*x - *y).abs() < 2),
            3 => a.rotate_left(i),
            4 => a.rotate_right(i),
            5 => println!("drain {:?}", a.drain(i..j).collect::<Vec<_>>()),
            6 => println!("splice {:?}", a.splice(i..j, [7, 8, 9]).collect::<Vec<_>>()),
            7 => println!("splice0 {:?}", a.splice(i..j, std::iter::empty()).collect::<Vec<_>>()),
            8 => a.retain(|x| x % 3 != 0),
            9 => a.retain_mut(|x| {
                *x += 1;
                *x % 4 != 0
            }),
            10 => {
                let mut tail = a.split_off(i);
                tail.append(&mut a);
                a = tail;
            }
            11 => a.insert(i, -1),
            12 => {
                if i < a.len() {
                    println!("swap_remove {}", a.swap_remove(i));
                }
            }
            13 => a.truncate(i),
            14 => {
                a.extend_from_slice(v);
                a.extend_from_within(i..j);
            }
            _ => a.resize(j + 2, 5),
        }
        if a.len() > 300 {
            a.truncate(20);
        }
        println!("a {a:?}");
    }
    a.fill(2);
    println!("fill {a:?} {:?}", a.pop());
}

fn main() {
    let mut rng = Rng(0x123456789abcdef1);
    for round in 0..250 {
        let v = match round {
            0 => Vec::new(),
            1 => vec![1],
            2 => vec![2, 2, 2, 2],
            3 => (0..100).rev().collect(),
            _ => list(&mut rng),
        };
        println!("== {round} {v:?}");
        sorts(&v);
        views(&v, 1 + rng.below(5) as usize);
        edits(&mut rng, &v);
    }
    println!("== strings");
    let mut names = vec!["b", "a", "B", "é", "aa", "", "Z"];
    names.sort();
    println!("{names:?}");
    names.sort_by_key(|s| s.to_lowercase());
    println!("{names:?}");
    let mut floats = [3.0, f64::NAN, -0.0, 0.0, -f64::NAN, f64::INFINITY, -1.0];
    floats.sort_by(|a, b| a.total_cmp(b));
    println!("{floats:?}");
}
