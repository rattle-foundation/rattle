// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Places as the protocol writes them: lines from 0, columns in UTF-16 units,
//! and files as `file:` URIs.

use std::path::{Component, Path, PathBuf};

/// Where each line of a text starts.
#[derive(Debug)]
pub struct Lines {
    starts: Vec<usize>,
}

impl Lines {
    pub fn new(text: &str) -> Lines {
        // CRLF is one line end. The protocol also accepts either byte alone.
        let mut starts = vec![0];
        for (at, byte) in text.bytes().enumerate() {
            if byte == b'\n' || (byte == b'\r' && text.as_bytes().get(at + 1) != Some(&b'\n')) {
                starts.push(at + 1);
            }
        }
        Lines { starts }
    }

    pub fn count(&self) -> usize {
        self.starts.len()
    }

    /// The text of a line, without its end; empty past the last one.
    pub fn line<'a>(&self, text: &'a str, line: usize) -> &'a str {
        let Some(&start) = self.starts.get(line) else {
            return "";
        };
        let end = self.starts.get(line + 1).copied().unwrap_or(text.len());
        text[start..end].trim_end_matches(['\r', '\n'])
    }

    /// The byte at a line and a column. A column past the end of its line is that end.
    pub fn offset(&self, text: &str, line: usize, column: usize) -> usize {
        let Some(&start) = self.starts.get(line) else {
            return text.len();
        };
        let mut units = 0;
        let shown = self.line(text, line);
        for (at, c) in shown.char_indices() {
            if units >= column {
                return start + at;
            }
            units += c.len_utf16();
        }
        start + shown.len()
    }

    /// The line and column of a byte that starts a character.
    pub fn place(&self, text: &str, offset: usize) -> (usize, usize) {
        let line = self.starts.partition_point(|&s| s <= offset) - 1;
        let before = &text[self.starts[line]..offset];
        (line, units(before.trim_end_matches('\r')))
    }
}

/// The length of a text in UTF-16 units.
pub fn units(text: &str) -> usize {
    text.chars().map(char::len_utf16).sum()
}

/// The path of a `file:` URI on this machine.
pub fn path_of(uri: &str) -> Option<PathBuf> {
    let rest = uri.strip_prefix("file://")?;
    let rest = rest.strip_prefix("localhost").unwrap_or(rest);
    let path = if cfg!(windows) {
        let (server, path) = rest.split_at(rest.find('/')?);
        windows_path(&decoded(server)?, &decoded(path)?)?
    } else {
        if !rest.starts_with('/') {
            return None;
        }
        decoded(rest)?
    };
    Some(plain(Path::new(&path)))
}

/// A path as a `file:` URI. A path that is not UTF-8 has none.
pub fn uri_of(path: &Path) -> Option<String> {
    let path = path.to_str()?;
    if cfg!(windows) { windows_uri(path) } else { Some(format!("file://{}", encoded(path))) }
}

/// The text of a part of a URI, whose bytes may be written as `%` and two digits.
fn decoded(part: &str) -> Option<String> {
    let mut bytes = Vec::with_capacity(part.len());
    let mut left = part.bytes();
    while let Some(b) = left.next() {
        if b != b'%' {
            bytes.push(b);
            continue;
        }
        let high = char::from(left.next()?).to_digit(16)?;
        let low = char::from(left.next()?).to_digit(16)?;
        bytes.push(u8::try_from(high * 16 + low).ok()?);
    }
    String::from_utf8(bytes).ok()
}

/// A text with what a URI's path can't hold written as `%` and two digits.
fn encoded(text: &str) -> String {
    let mut out = String::new();
    for b in text.bytes() {
        if b.is_ascii_alphanumeric() || b"/-._~".contains(&b) {
            out.push(char::from(b));
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

/// The Windows path that the server and the path of a `file:` URI name, both
/// decoded: `/c%3A/x` is `C:\x`, and a server's `/share/x` is `\\server\share\x`.
/// The letter of a drive and a server's name are written one way, so that one
/// file has one path. There is none for what Windows would read as a place that
/// the text does not say: a drive with no `\` after it, which goes on from that
/// drive's current folder, a `:` in a later name, `\\?\` and `\\.\`, and any
/// `?`: no name holds one, and `\??\`, which Windows reads as `\\?\`, can also
/// come about when `plain` drops a `.` or `..` before it.
pub fn windows_path(server: &str, path: &str) -> Option<String> {
    let path = path.replace('/', "\\");
    if path.contains('?') {
        return None;
    }
    if !server.is_empty() {
        return share(server, path.strip_prefix('\\')?);
    }
    if let Some(named) = path.strip_prefix("\\\\") {
        let (server, rest) = named.split_once('\\')?;
        return share(server, rest);
    }
    let after = path.strip_prefix('\\')?;
    let mut chars = after.chars();
    match (chars.next(), chars.next()) {
        (Some(drive), Some(':')) => {
            let rest = after.get(2..)?;
            let is_whole = rest.is_empty() || rest.starts_with('\\');
            if !drive.is_ascii_alphabetic() || !is_whole || rest.contains(':') {
                return None;
            }
            let rest = if rest.is_empty() { "\\" } else { rest };
            Some(format!("{}:{rest}", drive.to_ascii_uppercase()))
        }
        _ => if path.contains(':') { None } else { Some(path) },
    }
}

/// `\\server\share\...`, of a server's name and what comes after it.
fn share(server: &str, rest: &str) -> Option<String> {
    let name = rest.split('\\').next().unwrap_or("");
    let is_name = |text: &str| !text.is_empty() && text != "." && text != ".." && !text.contains(['\\', '/', ':', '?']);
    if !is_name(server) || !is_name(name) || rest.contains(':') {
        return None;
    }
    Some(format!("\\\\{}\\{rest}", server.to_ascii_lowercase()))
}

/// A Windows path as a `file:` URI, written as editors write it: `file:///c%3A/x`
/// for `C:\x`, and `file://server/share/x` for `\\server\share\x`. The `\\?\`
/// forms that resolving links gives are read as the paths they stand for.
pub fn windows_uri(path: &str) -> Option<String> {
    let path = match path.strip_prefix("\\\\?\\UNC\\") {
        Some(rest) => format!("\\\\{rest}"),
        None => path.strip_prefix("\\\\?\\").unwrap_or(path).to_owned(),
    };
    let path = path.replace('\\', "/");
    if let Some(named) = path.strip_prefix("//") {
        let (server, rest) = named.split_once('/')?;
        return Some(format!("file://{}/{}", encoded(&server.to_ascii_lowercase()), encoded(rest)));
    }
    let mut chars = path.chars();
    match (chars.next(), chars.next()) {
        (Some(drive), Some(':')) => {
            let rest = path.get(2..)?;
            if !drive.is_ascii_alphabetic() || !rest.starts_with('/') {
                return None;
            }
            Some(format!("file:///{}%3A{}", drive.to_ascii_lowercase(), encoded(rest)))
        }
        (Some('/'), _) => Some(format!("file://{}", encoded(&path))),
        _ => None,
    }
}

/// Whether a Windows path may be looked at, to find out whether it is in the
/// workspace with these roots. Looking into a share connects to its server and
/// signs in there, so of shares only the workspace's own is looked into.
pub fn may_look(path: &str, roots: &[&str]) -> bool {
    match share_of(path) {
        None => true,
        Some(of) => roots.iter().any(|root| share_of(root).as_ref() == Some(&of)),
    }
}

/// The server and share that a Windows path goes to, in lower case, if it is not
/// on a drive or volume of this machine: of `\\server\share\x` and of
/// `\\?\UNC\server\share\x`; `\??\` is read as `\\?\`. Another form of those than a drive or a volume, and
/// `\\.\`, count as a share of their own.
fn share_of(path: &str) -> Option<(String, String)> {
    let path = path.replace('/', "\\").to_ascii_lowercase();
    let named = match path.strip_prefix("\\\\?\\").or_else(|| path.strip_prefix("\\??\\")) {
        Some(verbatim) => match verbatim.strip_prefix("unc\\") {
            Some(named) => named,
            None => {
                let first = verbatim.split('\\').next().unwrap_or("");
                let is_here = (first.len() == 2 && first.ends_with(':')) || first.starts_with("volume{");
                return if is_here { None } else { Some(("?".to_owned(), first.to_owned())) };
            }
        },
        None => path.strip_prefix("\\\\")?,
    };
    let mut parts = named.split('\\');
    let server = parts.next().unwrap_or("").to_owned();
    Some((server, parts.next().unwrap_or("").to_owned()))
}

/// A path without `.` and `..`, read as text.
pub fn plain(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for part in path.components() {
        match part {
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            _ => out.push(part),
        }
    }
    out
}
