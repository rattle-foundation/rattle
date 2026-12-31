// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A crate in Rust, so it is unconfined. Nobody writes the drop of its types: it does IO only where what it
//! reaches does.

pub trait Shout {}

pub struct Loud;

impl Shout for Loud {}

impl Drop for Loud {
    fn drop(&mut self) {
        println!("loud");
    }
}

unsafe extern "C" {
    safe fn getpid() -> i32;
}

/// Its drop calls a foreign function.
pub struct Foreign;

impl Drop for Foreign {
    fn drop(&mut self) {
        getpid();
    }
}

pub struct ByField(pub Loud);

pub struct InVec(pub Vec<Loud>);

pub struct InOption(pub Option<Loud>);

pub struct InBoxDyn(pub Box<dyn Shout>);

/// Its drop calls only what `InBoxDyn`'s does.
pub struct AroundBoxDyn(pub Vec<InBoxDyn>);

pub struct Holds<T>(pub T);

pub struct AroundForeign(pub Foreign);

/// These have nothing below them that does IO.
pub struct Record {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

pub struct Failure {
    pub message: String,
    pub cause: Option<std::io::Error>,
}

pub enum Kind {
    Closed,
    Refused(String),
}

pub fn boxed() -> Box<dyn Shout> {
    Box::new(Loud)
}

pub fn in_box_dyn() -> InBoxDyn {
    InBoxDyn(Box::new(Loud))
}
