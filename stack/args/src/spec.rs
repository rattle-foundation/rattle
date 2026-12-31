// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What a command takes. Data only.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Kind {
    Flag,
    Option,
    Positional,
}

/// One argument of a command. Its name is what [`Matches`](crate::Matches) is asked for: `public` for `--public`,
/// `FILE` for a positional.
#[derive(Clone, Debug)]
pub struct Arg {
    pub(crate) kind: Kind,
    pub(crate) name: String,
    pub(crate) value: String,
    pub(crate) short: Option<char>,
    pub(crate) help: String,
    pub(crate) default: Option<String>,
    pub(crate) allowed: Vec<String>,
    pub(crate) required: bool,
    pub(crate) repeated: bool,
    pub(crate) os: bool,
}

impl Arg {
    fn new(kind: Kind, name: &str, value: &str) -> Arg {
        Arg {
            kind,
            name: name.to_string(),
            value: value.to_string(),
            short: None,
            help: String::new(),
            default: None,
            allowed: Vec::new(),
            required: false,
            repeated: false,
            os: false,
        }
    }

    /// `--name`, which is given or not.
    pub fn flag(name: &str) -> Arg {
        Arg::new(Kind::Flag, name, "")
    }

    /// `--name VALUE` or `--name=VALUE`; `value` is what help and errors call it.
    pub fn option(name: &str, value: &str) -> Arg {
        Arg::new(Kind::Option, name, value)
    }

    /// An argument known by its place. Declare them in order.
    pub fn positional(name: &str) -> Arg {
        Arg::new(Kind::Positional, name, name)
    }

    /// Also `-c`: an ASCII letter or digit.
    pub fn short(mut self, short: char) -> Arg {
        debug_assert!(short.is_ascii_graphic() && short != '-' && short != '=');
        self.short = Some(short);
        self
    }

    pub fn help(mut self, help: &str) -> Arg {
        self.help = help.to_string();
        self
    }

    /// The value when the line gives none.
    pub fn default(mut self, value: &str) -> Arg {
        self.default = Some(value.to_string());
        self
    }

    /// The values that the line may give, written in full; any other is an error that names them, and `--help` lists
    /// them. A default has to be one of them.
    pub fn one_of(mut self, values: &[&str]) -> Arg {
        debug_assert!(self.kind != Kind::Flag && !values.is_empty());
        self.allowed = values.iter().map(|value| value.to_string()).collect();
        self
    }

    pub fn required(mut self) -> Arg {
        self.required = true;
        self
    }

    /// May be given more than once: each value is kept, and a flag is counted.
    pub fn repeated(mut self) -> Arg {
        self.repeated = true;
        self
    }

    /// The value is an `OsString`, such as a path, and need not be UTF-8. Read it with
    /// [`Matches::os_value`](crate::Matches::os_value). Any other value that is not UTF-8 is an error.
    pub fn os(mut self) -> Arg {
        self.os = true;
        self
    }

    /// As help and errors write it: `--port <PORT>`, `<FILE>`.
    pub(crate) fn written(&self) -> String {
        match self.kind {
            Kind::Flag => format!("--{}", self.name),
            Kind::Option => format!("--{} <{}>", self.name, self.value),
            Kind::Positional => format!("<{}>", self.name),
        }
    }
}

/// A program, or one of its subcommands.
#[derive(Clone, Debug)]
pub struct Command {
    pub(crate) name: String,
    pub(crate) about: String,
    pub(crate) version: Option<String>,
    pub(crate) args: Vec<Arg>,
    pub(crate) commands: Vec<Command>,
}

impl Command {
    pub fn new(name: &str) -> Command {
        Command { name: name.to_string(), about: String::new(), version: None, args: Vec::new(), commands: Vec::new() }
    }

    pub fn about(mut self, about: &str) -> Command {
        self.about = about.to_string();
        self
    }

    /// Adds `--version` and `-V`.
    pub fn version(mut self, version: &str) -> Command {
        self.version = Some(version.to_string());
        self
    }

    pub fn arg(mut self, arg: Arg) -> Command {
        debug_assert!(self.args.iter().all(|a| a.name != arg.name && (arg.short.is_none() || a.short != arg.short)));
        debug_assert!(arg.allowed.is_empty() || arg.default.as_ref().is_none_or(|value| arg.allowed.contains(value)));
        self.args.push(arg);
        self
    }

    /// A subcommand. It has arguments of its own; where it is named, what this command requires is not asked for.
    ///
    /// A command with positional arguments reads a subcommand's name only as the first word, so that options given
    /// before it are not lost on the way. A command without them takes its options before the name too.
    pub fn command(mut self, command: Command) -> Command {
        self.commands.push(command);
        self
    }
}
