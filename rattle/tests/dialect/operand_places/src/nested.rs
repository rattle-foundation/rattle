// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Lists in lists, in boxes and behind calls. Each index runs once and in its turn, and an outer list's elements are
//! found before the inner index runs.

struct Row {
    cells: Vec<u64>,
}

fn say(number: usize) -> usize {
    println!("  say {number}");
    number
}

fn grow(list: *mut Vec<u64>) -> usize {
    let list = unsafe { &mut *list };
    list.extend(0..64);
    list[0] = 42;
    0
}

fn add(to: &mut u64, by: u64) {
    *to += by;
}

fn redirect(at: *mut u8, to: *mut u64) -> u64 {
    unsafe { *(at as *mut &mut u64) = &mut *to };
    5
}

fn made(first: usize) -> Box<[usize; 3]> {
    println!("  made {first}");
    Box::new([first, first + 1, first + 2])
}

fn lent(boxed: &mut Box<[usize; 3]>) -> &mut Box<[usize; 3]> {
    println!("  lent");
    boxed
}

fn inner_lists() {
    let mut rows = vec![Row { cells: vec![1; 4] }];
    let at = &raw mut rows[0].cells;
    println!("a list's field: {}", rows[0].cells[grow(at)]);

    let mut lists = [vec![1; 4]];
    let at = &raw mut lists[0];
    println!("an array's list: {}", lists[0][grow(at)]);

    let mut pair = (1, vec![1; 4]);
    let at = &raw mut pair.1;
    println!("a tuple's list: {}", pair.1[grow(at)]);

    let mut list = vec![1; 4];
    let at = &raw mut list;
    let lent = &mut list;
    println!("a lent list: {}", lent[grow(at)]);

    let mut lists = vec![vec![1; 4], vec![2; 4]];
    let at = &raw mut lists[1];
    println!("a list's list: {}", lists[{ 1 }][grow(at)]);
    lists[1][grow(at)] = 7;
    lists[{ 1 }][grow(at)] += 1;
    println!("written: {} {}", lists[1][0], lists[1].len());
}

fn elements_that_are_borrows() {
    let (mut a, mut b) = (1, 10);
    let to = &raw mut b;
    {
        let mut numbers = vec![&mut a];
        let at = (&raw mut numbers[0]) as *mut u8;
        add(numbers[0], redirect(at, to));
    }
    {
        let mut numbers = [&mut a];
        let at = (&raw mut numbers[0]) as *mut u8;
        add(numbers[0], redirect(at, to));
    }
    {
        let mut numbers = vec![&mut a];
        let at = (&raw mut numbers[0]) as *mut u8;
        add(numbers.last_mut().unwrap(), redirect(at, to));
    }
    println!("borrows: {a} {b}");
}

fn tables() {
    let mut table = [[1, 2], [3, 4]];
    let at = &raw mut table;
    let mut turns = 0;
    let mut turn = || {
        turns += 1;
        unsafe { (*at)[1][1] += 10 };
        turns % 2
    };
    println!("table: {}", table[turn()][turn()]);
    table[turn()][turn()] = turn() + 20;
    println!("{table:?}");
    table[turn() * 0][turn()] += turn();
    println!("{table:?} {turns}");
}

fn boxes() {
    println!("made and indexed: {}", made(say(4))[say(2)]);
    let mut one = made(10);
    lent(&mut one)[say(1)] = say(5);
    lent(&mut one)[say(2)] += lent(&mut made(20))[say(0)];
    println!("{one:?}");

    let mut deep = Box::new(Box::new([made(30), made(40)]));
    deep[say(1)][say(0)] -= deep[say(0)][say(1)];
    *deep[say(0)] = *made(70);
    println!("{deep:?}");

    let mut list = Box::new(vec![1, 2]);
    list.push(say(6));
    list[say(0)] = list[say(1)] + list[say(2)];
    println!("{list:?}");
}

/// The box is borrowed for one field, and then a pointer from a function's result puts another box there.
fn replaced_after_a_borrow() {
    struct Pair {
        left: u64,
        right: u64,
    }

    unsafe fn put(at: *mut Box<Pair>) {
        let new = Box::new(Pair {
            left: 100,
            right: 200,
        });
        std::mem::forget(unsafe { std::ptr::replace(at, new) });
    }

    let mut pair = Box::new(Pair { left: 1, right: 2 });
    let at = std::ptr::from_mut(&mut pair);
    let replace = move || unsafe { put(at) };
    let left = &mut pair.left;
    *left += 1;
    replace();
    pair.right += 1;
    println!("replaced: {} {}", pair.left, pair.right);

    let at = std::ptr::NonNull::from(&mut pair);
    let replace = move || unsafe { put(at.as_ptr()) };
    let left = &mut pair.left;
    *left += 1;
    replace();
    pair.right += 2;
    println!("replaced again: {} {}", pair.left, pair.right);

    // No pointer to the box itself, so both borrows may last.
    let mut lists = Box::new((vec![1], vec![2, 3]));
    let first = lists.0.as_mut_ptr();
    let (left, right) = (&mut lists.0, &mut lists.1);
    std::mem::swap(left, right);
    println!("swapped: {:?} {:?} {}", lists.0, lists.1, first.is_null());
}

pub fn run() {
    inner_lists();
    replaced_after_a_borrow();
    elements_that_are_borrows();
    tables();
    boxes();
}
