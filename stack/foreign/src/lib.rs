//! `foreign`: the calls into other languages that the stack needs and plain Rust cannot make, each in
//! its own module, so that the crates that use them stay free of `unsafe`.
//!
//! Owns: `prng` (on Windows, `ProcessPrng` of `bcryptprimitives.dll`, the system's random bytes),
//! `file` (on Windows, the path of a file that is open already), `files` (on Windows, where an open file
//! is, and a new file in an open folder), `job` (on Windows, a process and what it starts, ended
//! together), `webview` (on macOS, one window with the system's web view) and `platform` (on macOS, the
//! permission for the camera and the microphone, and the Dock icon's label).
//! Never absorbs: any logic. A module here is one declaration, one `unsafe` block with its `SAFETY`
//! comment, and a safe function that says what it does and does not promise; what to do with the
//! answer belongs to the caller (`crypto::random` decides what a failure means). No crates.
//!
//! `webview` needs more than one call, since AppKit calls back into it; it still asks its caller
//! what to answer.
//!
//! On any other system the crate is empty: it compiles and has nothing to call.

// `files` and `job` need the handles of the system, which Rattle's standard library does not give on Windows, and calls
// that its compiler does not let a program import there. `crypto` needs this crate, so without this no program with a
// session or a password builds with Rattle. rustc sets `sse2`
// for x86 and `neon` for ARM64; Rattle sets no `target_feature`.
#[cfg(all(windows, any(target_feature = "sse2", target_feature = "neon")))]
pub mod files;
#[cfg(all(windows, not(any(target_feature = "sse2", target_feature = "neon"))))]
#[path = "files_none.rs"]
pub mod files;
#[cfg(all(windows, any(target_feature = "sse2", target_feature = "neon")))]
pub mod job;
#[cfg(windows)]
pub mod file;
#[cfg(windows)]
pub mod prng;
#[cfg(target_os = "macos")]
pub mod platform;
#[cfg(target_os = "macos")]
pub mod webview;

#[cfg(test)]
mod tests;
