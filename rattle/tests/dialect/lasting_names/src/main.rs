// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A function's name is `'static` where its function takes and gives what lives shorter.

use std::fmt::Display;
use std::marker::PhantomData;

type Step<'t> = Box<dyn Fn(&'t str) -> &'t str>;

struct Steps<'t> {
    all: Vec<Step<'t>>,
}

impl<'t> Steps<'t> {
    fn add(&mut self, step: impl Fn(&'t str) -> &'t str + 'static) {
        self.all.push(Box::new(step));
    }

    fn run(&self, mut text: &'t str) -> &'t str {
        for step in &self.all {
            text = step(text);
        }
        text
    }
}

fn first_word(text: &str) -> &str {
    text.split(' ').next().unwrap_or("")
}

/// The two lifetimes are tied by a bound alone.
fn shorter<'a: 'b, 'b>(text: &'a str) -> &'b str {
    text.get(1..).unwrap_or("")
}

struct Request<'r> {
    path: &'r str,
}

impl<'r> Request<'r> {
    fn new(path: &'r str) -> Self {
        Request { path }
    }

    fn path(&self) -> &'r str {
        self.path
    }

    fn shown(&self) -> String {
        format!("<{}>", self.path)
    }
}

struct Routes<'r> {
    all: Vec<Box<dyn Fn(&Request<'r>) -> String>>,
}

impl<'r> Routes<'r> {
    fn add(&mut self, answer: impl Fn(&Request<'r>) -> String + 'static) -> &mut Self {
        self.all.push(Box::new(answer));
        self
    }
}

fn length(request: &Request) -> String {
    request.path.len().to_string()
}

fn beside<T: Default + Display>(request: &Request) -> String {
    format!("{} {}", T::default(), request.path)
}

struct Part<'p>(&'p str);

struct Tagged<'p, T> {
    part: Part<'p>,
    tag: PhantomData<T>,
}

fn tagged<'p, T: 'static>(part: Part<'p>) -> Tagged<'p, T> {
    Tagged {
        part,
        tag: PhantomData,
    }
}

/// Its bounds hold for a name only if the name holds nothing of `'p`.
fn made_by<'p, A, F: Fn(&'p str) -> A + 'static>(make: F, text: &'p str) -> (A, Box<dyn Fn(&'p str) -> A>) {
    (make(text), Box::new(make))
}

#[derive(Debug)]
enum Token<'t> {
    Word(&'t str),
    Number(u32),
}

/// No argument of `Token::Number` has `'t`. Rust leaves that out of the name's type.
fn tokens<'t>(text: &'t str) -> Vec<Token<'t>> {
    let number: Box<dyn Fn(u32) -> Token<'t>> = Box::new(Token::Number);
    let mut all = Vec::new();
    for word in text.split_whitespace() {
        all.push(match word.parse() {
            Ok(it) => number(it),
            Err(_) => Token::Word(word),
        });
    }
    all
}

trait Source {
    type Item;
    type Shown<'s>
    where
        Self: 's;

    fn next(&mut self) -> Option<Self::Item>;
    fn show<'s>(&'s self) -> Self::Shown<'s>;
}

struct Count {
    last: u32,
}

impl Source for Count {
    type Item = u32;
    type Shown<'s> = &'s u32;

    fn next(&mut self) -> Option<u32> {
        self.last += 1;
        Some(self.last)
    }

    fn show<'s>(&'s self) -> &'s u32 {
        &self.last
    }
}

/// The names of `S`'s methods hold nothing of `N`, nor of `'s`.
struct Pipeline<'s, N, S: Source> {
    name: N,
    next: Box<dyn Fn(&mut S) -> Option<S::Item>>,
    show: Box<dyn Fn(&'s S) -> S::Shown<'s>>,
}

impl<'s, N, S: Source + 'static> Pipeline<'s, N, S> {
    fn new(name: N) -> Self {
        Pipeline {
            name,
            next: Box::new(S::next),
            show: Box::new(S::show),
        }
    }
}

fn label() -> &'static str {
    "label"
}

fn main() {
    let owned = String::from("  one two ");

    let mut steps = Steps { all: Vec::new() };
    steps.add(str::trim);
    steps.add(first_word);
    steps.add(shorter);
    steps.add(str::trim_start);
    println!("{:?}", steps.run(&owned));

    let mut routes = Routes { all: Vec::new() };
    routes.add(length).add(Request::shown).add(beside::<u8>).add(beside::<&'static str>);
    let request = Request::new(owned.trim());
    for answer in &routes.all {
        println!("{}", answer(&request));
    }

    let (part, make_part) = made_by(Part, &owned);
    println!("{:?} {:?}", part.0, make_part(first_word(&owned)).0);
    let (request, make_request) = made_by(Request::new, &owned);
    println!("{:?} {:?}", request.path(), make_request("other").path());
    let (text, make_text) = made_by(str::to_uppercase, &owned);
    println!("{text:?} {:?}", make_text("other"));

    let tag = tagged::<u8>;
    println!("{:?} {}", tag(Part(&owned)).part.0, size_of_val(&tag(Part("")).tag));

    println!("{:?}", tokens("one 2 three"));

    let mut count = Count { last: 6 };
    let pipeline = Pipeline::new(owned.as_str());
    println!("{:?} {:?}", pipeline.name, (pipeline.next)(&mut count));
    println!("{}", (pipeline.show)(&count));

    println!("{}", std::thread::spawn(label).join().unwrap());
    println!("{}", std::thread::spawn(String::new).join().unwrap().len());
}
