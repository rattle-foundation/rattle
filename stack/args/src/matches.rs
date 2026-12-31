// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What a command line gave, asked for by the arguments' names.

use std::ffi::{OsStr, OsString};
use std::fmt::Display;
use std::str::FromStr;

use crate::Stop;
use crate::spec::Arg;

#[derive(Debug)]
pub(crate) struct Given {
    pub(crate) arg: Arg,
    pub(crate) count: usize,
    pub(crate) values: Vec<OsString>,
}

/// The arguments of one command, and of the subcommand named after it. Asking for a name that the command does not
/// declare is a mistake in the program: a debug build stops there, a release build finds nothing.
#[derive(Debug)]
pub struct Matches {
    pub(crate) path: String,
    pub(crate) usage: String,
    pub(crate) given: Vec<Given>,
    pub(crate) command: Option<(String, Box<Matches>)>,
}

impl Matches {
    fn find(&self, name: &str) -> Option<&Given> {
        let found = self.given.iter().find(|g| g.arg.name == name);
        debug_assert!(found.is_some(), "no argument is named {name}");
        found
    }

    /// Whether the line has it; a default does not count.
    pub fn flag(&self, name: &str) -> bool {
        self.count(name) > 0
    }

    /// How often the line has it.
    pub fn count(&self, name: &str) -> usize {
        self.find(name).map_or(0, |g| g.count)
    }

    /// The last value, or the default. For an argument declared with [`Arg::os`], use [`Matches::os_value`].
    pub fn value(&self, name: &str) -> Option<&str> {
        self.values(name).pop()
    }

    /// Every value in the order of the line, or the default.
    pub fn values(&self, name: &str) -> Vec<&str> {
        match self.find(name) {
            Some(g) if g.values.is_empty() => g.arg.default.iter().map(String::as_str).collect(),
            Some(g) => {
                debug_assert!(!g.arg.os, "{name} holds an OsString: ask with os_values");
                g.values.iter().filter_map(|v| v.to_str()).collect()
            }
            None => Vec::new(),
        }
    }

    /// The last value as it came, or the default.
    pub fn os_value(&self, name: &str) -> Option<&OsStr> {
        self.os_values(name).pop()
    }

    /// Every value as it came, or the default.
    pub fn os_values(&self, name: &str) -> Vec<&OsStr> {
        match self.find(name) {
            Some(g) if g.values.is_empty() => g.arg.default.iter().map(OsStr::new).collect(),
            Some(g) => g.values.iter().map(OsString::as_os_str).collect(),
            None => Vec::new(),
        }
    }

    /// The last value as a `T`, or the default.
    pub fn get<T: FromStr>(&self, name: &str) -> Result<Option<T>, Stop>
    where
        T::Err: Display,
    {
        self.read(name, T::from_str)
    }

    /// Every value as a `T`, in the order of the line, or the default. The first one that is no `T` is the error.
    pub fn get_all<T: FromStr>(&self, name: &str) -> Result<Vec<T>, Stop>
    where
        T::Err: Display,
    {
        let values = self.values(name);
        values
            .into_iter()
            .map(|text| T::from_str(text).map_err(|why| self.invalid(name, text, &why.to_string())))
            .collect()
    }

    /// The same as [`Matches::get`], for an argument that is required or has a default.
    pub fn need<T: FromStr>(&self, name: &str) -> Result<T, Stop>
    where
        T::Err: Display,
    {
        match self.get(name)? {
            Some(value) => Ok(value),
            None => Err(self.missing(name)),
        }
    }

    /// The last value through `read`, whose error says what it wants.
    pub fn read<T, E: Display>(&self, name: &str, read: impl Fn(&str) -> Result<T, E>) -> Result<Option<T>, Stop> {
        match self.value(name) {
            None => Ok(None),
            Some(text) => match read(text) {
                Ok(value) => Ok(Some(value)),
                Err(why) => Err(self.invalid(name, text, &why.to_string())),
            },
        }
    }

    /// The error for a value that the program refuses on grounds of its own.
    pub fn invalid(&self, name: &str, value: &str, why: &str) -> Stop {
        let written = self.find(name).map_or_else(|| name.to_string(), |g| g.arg.written());
        self.error(&format!("invalid value {value:?} for {written}: {why}"))
    }

    /// The error for an argument that the program needs and the line has not.
    pub fn missing(&self, name: &str) -> Stop {
        let written = self.find(name).map_or_else(|| name.to_string(), |g| g.arg.written());
        self.error(&format!("missing {written}: add it"))
    }

    /// An error of this command: the message, the usage and where to read more.
    pub fn error(&self, message: &str) -> Stop {
        error(&self.path, &self.usage, message)
    }

    /// The subcommand that the line names, with its arguments.
    pub fn command(&self) -> Option<(&str, &Matches)> {
        self.command.as_ref().map(|(name, matches)| (name.as_str(), &**matches))
    }
}

pub(crate) fn error(path: &str, usage: &str, message: &str) -> Stop {
    Stop::Error(format!("{path}: {message}\n{usage}\nsee `{path} --help`"))
}
