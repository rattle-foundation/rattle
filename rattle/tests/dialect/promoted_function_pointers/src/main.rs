// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A borrowed value with function pointers in it is promoted if their parameters have no lifetime,
//! whatever their results have (issue 1314).

type Command = fn() -> &'static str;

fn help() -> &'static str {
    "usage: tool [help|version]"
}

fn version() -> &'static str {
    "1.0"
}

fn run(commands: &'static [(&'static str, Command)], name: &str) {
    for (known, command) in commands {
        if *known == name {
            println!("{}", command());
        }
    }
}

trait Shape {
    fn sides(&self) -> u8;
}

struct Square;

impl Shape for Square {
    fn sides(&self) -> u8 {
        4
    }
}

fn square() -> Box<dyn Shape> {
    Box::new(Square)
}

fn shapes(makers: &'static [fn() -> Box<dyn Shape>]) {
    println!("{}", makers.len());
    for make in makers {
        println!("{}", make().sides());
    }
}

fn one() -> u8 {
    1
}

fn numbers(makers: &'static [fn() -> u8]) {
    println!("{}", makers[0]());
}

fn outer() -> Command {
    version
}

fn nested(makers: &'static [fn() -> fn() -> &'static str]) {
    println!("{}", makers[0]()());
}

fn id(it: &u8) -> &u8 {
    it
}

fn made_id() -> for<'a> fn(&'a u8) -> &'a u8 {
    id
}

fn higher_ranked(makers: &'static [fn() -> for<'a> fn(&'a u8) -> &'a u8]) {
    let seven = 7;
    println!("{}", makers[0]()(&seven));
}

fn elided(passes: &'static [fn(&str) -> &str]) {
    let text = String::from("elided");
    println!("{}", passes[0](&text));
}

fn pass(text: &str) -> &str {
    text
}

struct Named<'a> {
    name: &'a str,
}

fn named() -> Named<'static> {
    Named { name: "named" }
}

fn maybe() -> Option<&'static str> {
    Some("maybe")
}

enum Make {
    Named(fn() -> Named<'static>),
    Maybe(fn() -> Option<&'static str>),
}

fn compound(makes: &'static [Make]) {
    for make in makes {
        match make {
            Make::Named(make) => println!("{}", make().name),
            Make::Maybe(make) => println!("{:?}", make()),
        }
    }
}

/// A result that names the function's `'a` is in a temporary, so these need no `'static`.
fn annotated<'a>(text: &'a str) -> &'a str {
    let temporary: &[fn() -> &'a str] = &[version];
    if text.is_empty() { temporary[0]() } else { text }
}

/// A table that is named is a static without this.
const COMMANDS: &[(&str, Command)] = &[("help", help)];
static VERSIONS: &[Command] = &[version];

fn behind(_: &u8) -> &&'static str {
    &"behind"
}

/// The result's `'a` is behind a lifetime that the pointer binds, so these are temporaries. As
/// statics, their `'a` couldn't be shortened.
fn bound<'a>(_: &'a str) {
    let references: &[for<'x> fn(&'x u8) -> &'x &'a str] = &[behind];
    let options: &[Option<for<'x> fn(&'x u8) -> &'x &'a str>] = &[Some(behind)];
    println!("{} {}", references[0](&1), options.len());
}

fn main() {
    run(&[("help", help), ("version", version)], "version");
    shapes(&[square]);
    shapes(&[]);
    numbers(&[one]);
    nested(&[outer]);
    higher_ranked(&[made_id]);
    elided(&[pass]);
    compound(&[Make::Named(named), Make::Maybe(maybe)]);
    let empty = String::new();
    println!("{}", annotated(&empty));
    println!("{}", const { &(help as Command) }());
    bound(&empty);
    run(COMMANDS, "help");
    println!("{}", VERSIONS[0]());
}
