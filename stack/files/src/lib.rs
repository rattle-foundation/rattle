//! `files`: serve a folder of static files, with `ETag`, conditional
//! requests and `Range`.
//!
//! Owns: the decisions (which file a path means, whether a condition holds,
//! which bytes are sent, where the redirect from `/folder` to `/folder/`
//! points) in the pure modules `path`, `date`, `condition`, `range`, `mime`,
//! `plan` and `location`, and the small part that touches the disk, `Files`
//! in `serve` and `open`. The pure modules never see the file system or the
//! clock, so each rule can be tested, and later proved, on its own.
//! Never absorbs: the socket, which is `server`; routing beyond one folder
//! under one prefix, which is `http::router`.

pub mod condition;
pub mod date;
pub mod location;
pub mod mime;
mod open;
pub mod path;
pub mod plan;
pub mod range;
mod replace;
pub mod serve;

pub use replace::write_atomic;
pub use serve::Files;

#[cfg(test)]
mod tests;
