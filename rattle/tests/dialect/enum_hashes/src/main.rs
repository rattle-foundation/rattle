// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A derived `Hash` gives the hasher an enum's discriminant, in the type of its `repr`.

use std::hash::{DefaultHasher, Hash, Hasher};

/// Keeps each number that it is given, with its type.
#[derive(Default)]
struct Calls(Vec<String>);

impl Hasher for Calls {
    fn finish(&self) -> u64 {
        self.0.len() as u64
    }

    fn write(&mut self, bytes: &[u8]) {
        self.0.push(format!("{bytes:?}"));
    }

    fn write_u8(&mut self, number: u8) {
        self.0.push(format!("{number}u8"));
    }

    fn write_u16(&mut self, number: u16) {
        self.0.push(format!("{number}u16"));
    }

    fn write_u64(&mut self, number: u64) {
        self.0.push(format!("{number}u64"));
    }

    fn write_usize(&mut self, number: usize) {
        self.0.push(format!("{number}usize"));
    }

    fn write_i8(&mut self, number: i8) {
        self.0.push(format!("{number}i8"));
    }

    fn write_i32(&mut self, number: i32) {
        self.0.push(format!("{number}i32"));
    }

    fn write_isize(&mut self, number: isize) {
        self.0.push(format!("{number}isize"));
    }
}

#[derive(Hash)]
enum Shape {
    Dot,
    Circle(u8),
    Square { side: u16 },
}

#[derive(Clone, Copy, Hash)]
enum Level {
    Info = 1,
    Warning = 5,
    Error = 10,
}

#[derive(Hash)]
enum Month {
    January = 1,
    February,
    March,
}

#[derive(Hash)]
enum Offset {
    Before = -300,
    Here = 0,
    After = 300,
}

#[derive(Hash)]
#[repr(u8)]
enum Byte {
    First,
    Second,
}

#[derive(Hash)]
#[repr(i8)]
enum Sign {
    Minus = -1,
    Zero,
    Plus,
}

/// `C` fixes the tag, but it names no type for a discriminant.
#[derive(Hash)]
#[repr(C)]
enum Foreign {
    First,
    Third = 2,
}

#[derive(Hash)]
#[repr(i32)]
enum Status {
    Lost = -1,
    Fine,
    Late = 7,
}

#[derive(Hash)]
#[repr(i32)]
enum Reply {
    Empty,
    Text(u8),
}

#[derive(Hash)]
#[repr(C)]
enum ForeignReply {
    Empty,
    Number(u32),
}

const BASE: u16 = 0x100;

#[derive(Hash)]
#[repr(u16)]
enum Instruction {
    Push(u8) = BASE,
    Pop = BASE + 1,
    Jump { to: u16 } = BASE * 2,
}

#[derive(Hash)]
#[repr(u64)]
enum Wide {
    Last = u64::MAX,
    First(u8) = 0,
}

/// Its only variant goes without saying.
#[derive(Hash)]
#[repr(u8)]
enum Only {
    One(u8) = 9,
}

#[derive(Hash)]
enum Tree<T> {
    Leaf(T),
    Node(Box<Tree<T>>, Box<Tree<T>>),
}

#[derive(Hash)]
struct Event {
    level: Level,
    last: Option<Level>,
}

fn show(name: &str, value: impl Hash) {
    let mut calls = Calls::default();
    value.hash(&mut calls);
    let mut hasher = DefaultHasher::new();
    value.hash(&mut hasher);
    println!("{name}: {} = {:016x}", calls.0.join(" "), hasher.finish());
}

fn main() {
    show("Dot", Shape::Dot);
    show("Circle", Shape::Circle(3));
    show("Square", Shape::Square { side: 4 });
    show("Info", Level::Info);
    show("Warning", Level::Warning);
    show("Error", Level::Error);
    show("January", Month::January);
    show("February", Month::February);
    show("March", Month::March);
    show("Before", Offset::Before);
    show("Here", Offset::Here);
    show("After", Offset::After);
    show("First", Byte::First);
    show("Second", Byte::Second);
    show("Minus", Sign::Minus);
    show("Zero", Sign::Zero);
    show("Plus", Sign::Plus);
    show("Foreign::First", Foreign::First);
    show("Foreign::Third", Foreign::Third);
    show("Lost", Status::Lost);
    show("Fine", Status::Fine);
    show("Late", Status::Late);
    show("Empty", Reply::Empty);
    show("Text", Reply::Text(6));
    show("ForeignReply::Empty", ForeignReply::Empty);
    show("ForeignReply::Number", ForeignReply::Number(8));
    show("Push", Instruction::Push(7));
    show("Pop", Instruction::Pop);
    show("Jump", Instruction::Jump { to: 9 });
    show("Wide::Last", Wide::Last);
    show("Wide::First", Wide::First(1));
    show("One", Only::One(2));
    show("Tree", Tree::Node(Box::new(Tree::Leaf(Level::Error)), Box::new(Tree::Leaf(Level::Info))));
    show("Event", Event { level: Level::Warning, last: Some(Level::Error) });
}
