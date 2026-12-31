// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A method's receiver behind a reference, after a call that takes a recursive type. None of these types has a raw
//! pointer, so the program proves with no answer by hand.

struct Names {
    count: u32,
}

impl Names {
    fn label(&mut self, _name: &u32) -> u32 {
        1
    }
}

struct Scope<'a> {
    names: &'a mut Names,
}

impl<'a> Scope<'a> {
    fn boxed(&mut self, _it: &Boxed) -> u32 {
        0
    }

    fn listed(&mut self, _it: &Listed) -> u32 {
        0
    }

    fn optional(&mut self, _it: &Optional) -> u32 {
        0
    }

    fn mutual(&mut self, _it: &Even) -> u32 {
        0
    }

    fn generic(&mut self, _it: &Tree<u32>) -> u32 {
        0
    }
}

enum Boxed {
    End,
    More(Box<Boxed>),
}

enum Listed {
    End,
    More(Vec<Listed>),
}

struct Optional {
    next: Option<Box<Optional>>,
}

enum Even {
    End,
    Odd(Box<Odd>),
}

enum Odd {
    Even(Box<Even>),
}

struct Tree<T> {
    item: T,
    kids: Vec<Tree<T>>,
}

fn boxed(names: &mut Names, d: &u32, it: &Boxed) -> (u32, u32) {
    let mut scope = Scope { names };
    let t = scope.boxed(it);
    (scope.names.label(d), t)
}

fn listed(names: &mut Names, d: &u32, it: &Listed) -> (u32, u32) {
    let mut scope = Scope { names };
    let t = scope.listed(it);
    (scope.names.label(d), t)
}

fn optional(names: &mut Names, d: &u32, it: &Optional) -> (u32, u32) {
    let mut scope = Scope { names };
    let t = scope.optional(it);
    (scope.names.label(d), t)
}

fn mutual(names: &mut Names, d: &u32, it: &Even) -> (u32, u32) {
    let mut scope = Scope { names };
    let t = scope.mutual(it);
    (scope.names.label(d), t)
}

fn generic(names: &mut Names, d: &u32, it: &Tree<u32>) -> (u32, u32) {
    let mut scope = Scope { names };
    let t = scope.generic(it);
    (scope.names.label(d), t)
}

fn main() {
    let mut names = Names { count: 0 };
    let d = 0;
    boxed(&mut names, &d, &Boxed::More(Box::new(Boxed::End)));
    listed(&mut names, &d, &Listed::More(vec![Listed::End]));
    optional(&mut names, &d, &Optional { next: None });
    mutual(&mut names, &d, &Even::Odd(Box::new(Odd::Even(Box::new(Even::End)))));
    generic(&mut names, &d, &Tree { item: 1, kids: Vec::new() });
}
