// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `str` and `String`: the split family, trim, find, replace, case, and `parse` with its errors.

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

const PIECES: [&str; 18] = ["a", "b", " ", "  ", ",", "\n", "\r\n", "\t", "é", "ß", "Σ", "İ", "😀", "ab", "::", "1", "-", "\u{a0}"];
const PATTERNS: [&str; 9] = ["", "a", "ab", " ", ",", "::", "é", "aa", "\r\n"];

fn text(rng: &mut Rng) -> String {
    let mut s = String::new();
    for _ in 0..rng.below(12) {
        s.push_str(PIECES[rng.below(PIECES.len() as u64) as usize]);
    }
    s
}

fn splits(s: &str, p: &str) {
    println!("split {:?}", s.split(p).collect::<Vec<_>>());
    println!("rsplit {:?}", s.rsplit(p).collect::<Vec<_>>());
    println!("splitn {:?} {:?}", s.splitn(3, p).collect::<Vec<_>>(), s.rsplitn(2, p).collect::<Vec<_>>());
    println!("term {:?} {:?}", s.split_terminator(p).collect::<Vec<_>>(), s.rsplit_terminator(p).collect::<Vec<_>>());
    println!("incl {:?}", s.split_inclusive(p).collect::<Vec<_>>());
    println!("once {:?} {:?}", s.split_once(p), s.rsplit_once(p));
    println!("matches {:?} {:?}", s.matches(p).count(), s.match_indices(p).map(|(i, _)| i).collect::<Vec<_>>());
    println!("rmatch {:?}", s.rmatch_indices(p).map(|(i, _)| i).collect::<Vec<_>>());
    println!("find {:?} {:?} {} {} {}", s.find(p), s.rfind(p), s.contains(p), s.starts_with(p), s.ends_with(p));
    println!("replace {:?} {:?}", s.replace(p, "_"), s.replacen(p, "<>", 2));
    println!("strip {:?} {:?}", s.strip_prefix(p), s.strip_suffix(p));
    println!("trim_matches {:?} {:?}", s.trim_start_matches(p), s.trim_end_matches(p));
}

fn whole(s: &str) {
    println!("s {s:?} {} {}", s.len(), s.chars().count());
    println!("trim {:?} {:?} {:?}", s.trim(), s.trim_start(), s.trim_end());
    println!("trim_matches {:?} {:?}", s.trim_matches(' '), s.trim_matches(|c: char| !c.is_alphabetic()));
    println!("trim_ascii {:?}", s.trim_ascii());
    println!("white {:?} {:?}", s.split_whitespace().collect::<Vec<_>>(), s.split_ascii_whitespace().collect::<Vec<_>>());
    println!("lines {:?}", s.lines().collect::<Vec<_>>());
    println!("case {:?} {:?} {:?} {:?}", s.to_uppercase(), s.to_lowercase(), s.to_ascii_uppercase(), s.to_ascii_lowercase());
    println!("eq {}", s.eq_ignore_ascii_case(&s.to_ascii_uppercase()));
    println!("char pattern {:?}", s.split(char::is_whitespace).collect::<Vec<_>>());
    println!("closure {:?} {:?}", s.split(|c| c == 'a' || c == ',').collect::<Vec<_>>(), s.find(|c: char| c.is_uppercase()));
    println!("chars {:?} {:?}", s.split(['a', ' ']).collect::<Vec<_>>(), s.rfind('a'));
    println!("indices {:?}", s.char_indices().rev().collect::<Vec<_>>());
    println!("rev {}", s.chars().rev().collect::<String>());
    println!("repeat {:?}", s.repeat(2));
    for at in 0..s.len().min(5) {
        print!("{}{:?}{:?} ", s.is_char_boundary(at), s.get(at..), s.get(..at));
    }
    println!("{:?}", s.bytes().map(|b| b as u32).sum::<u32>());
}

fn edits(rng: &mut Rng, s: &str) {
    let mut t = String::from(s);
    for _ in 0..8 {
        let mut at = rng.below(t.len() as u64 + 1) as usize;
        while !t.is_char_boundary(at) {
            at -= 1;
        }
        match rng.below(8) {
            0 => t.insert(at, 'x'),
            1 => t.insert_str(at, "é,"),
            2 => {
                if at < t.len() {
                    println!("removed {:?}", t.remove(at));
                }
            }
            3 => t.truncate(at),
            4 => println!("popped {:?}", t.pop()),
            5 => {
                let tail = t.split_off(at);
                println!("tail {tail:?}");
                t.push_str(&tail);
                t.push('.');
            }
            6 => {
                let head: String = t.drain(..at).collect();
                println!("drained {head:?}");
                t.push_str(&head);
            }
            _ => t.replace_range(at.., "R"),
        }
        println!("now {t:?}");
    }
    t.retain(|c| c != 'x');
    println!("retain {t:?} {:?}", t.cmp(&s.to_string()));
    t.clear();
    println!("clear {t:?} {}", t.is_empty());
}

macro_rules! parse {
    ($s:expr, $($t:ty),*) => {
        $(match $s.parse::<$t>() {
            Ok(v) => println!("{} {:?} ok {v:?}", stringify!($t), $s),
            Err(e) => println!("{} {:?} {e:?} | {e}", stringify!($t), $s),
        })*
    };
}

const NUMBERS: [&str; 46] = [
    "", " ", "0", "-0", "+0", "+", "-", "1", " 1", "1 ", "127", "128", "-128", "-129", "255", "256", "65536",
    "2147483648", "-2147483649", "18446744073709551615", "18446744073709551616", "00012", "1_000", "0x10", "1.0", "1.",
    ".5", ".", "1e5", "1E-3", "1e", "e1", "inf", "-infinity", "NaN", "nan", "+inf", "1e400", "-1e-400", "true", "false",
    "True", "a", "é", "ab", "340282366920938463463374607431768211456",
];

fn numbers(s: &str) {
    parse!(s, i8, u8, i16, u16, i32, u32, i64, u64, i128, u128, usize, isize);
    parse!(s, f32, f64, bool, char);
}

fn main() {
    let mut rng = Rng(0x2545f4914f6cdd1d);
    println!("== fixed");
    for s in ["", "a", "a,b,c", ",a,,b,", "  a  b  ", "aaaa", "a\r\nb\nc\r\n", "a\rb\r", "ὈΔΥΣΣΕΎΣ ΣΑΣ Σ", "İSTANBUL ǅ ﬁ ß"] {
        whole(s);
        for p in PATTERNS {
            println!("-- {p:?}");
            splits(s, p);
        }
        edits(&mut rng, s);
    }
    println!("== random");
    for _ in 0..150 {
        let s = text(&mut rng);
        let p = PATTERNS[rng.below(PATTERNS.len() as u64) as usize];
        whole(&s);
        println!("-- {p:?}");
        splits(&s, p);
        edits(&mut rng, &s);
    }
    println!("== parse");
    for s in NUMBERS {
        numbers(s);
    }
    for _ in 0..200 {
        let mut s = String::new();
        for _ in 0..rng.below(22) {
            let from = if rng.below(5) == 0 { "+-.eE x_infa" } else { "0123456789" };
            let at = rng.below(from.len() as u64) as usize;
            s.push_str(&from[at..at + 1]);
        }
        numbers(&s);
    }
    for radix in [2, 8, 10, 16, 36] {
        for s in ["", "+", "-1", "z", "Zz", "101", "ff", "7fffffff", "80000000", "-80000000", "12345678901234567890"] {
            println!("{radix} {s:?} {:?} {:?} {:?}", i32::from_str_radix(s, radix), u64::from_str_radix(s, radix), u8::from_str_radix(s, radix).map_err(|e| e.to_string()));
        }
    }
    println!("== utf8");
    for _ in 0..300 {
        let mut bytes = Vec::new();
        for _ in 0..rng.below(8) {
            let pick = [0x41, 0x80, 0xbf, 0xc0, 0xc3, 0xe0, 0xa0, 0xed, 0xf0, 0x90, 0xf4, 0xff, 0x20, 0x9f, 0xc2];
            bytes.push(pick[rng.below(pick.len() as u64) as usize] as u8);
        }
        println!("{bytes:?} {:?}", std::str::from_utf8(&bytes));
        println!("lossy {:?}", String::from_utf8_lossy(&bytes));
        match String::from_utf8(bytes) {
            Ok(s) => println!("ok {s:?}"),
            Err(e) => println!("{e} | {:?}", e.utf8_error()),
        }
        let units: Vec<u16> = (0..rng.below(5)).map(|_| [0x41, 0xd800, 0xdc00, 0xfffd, 0xd83d, 0xde00][rng.below(6) as usize]).collect();
        println!("utf16 {:?} {:?}", String::from_utf16(&units).map_err(|e| e.to_string()), String::from_utf16_lossy(&units));
    }
}
