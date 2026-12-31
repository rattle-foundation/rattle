// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `lsp [--goals GOALS...] [-- CHECK...]`: the language server, over standard input and output.

use std::io::Write;
use std::process::ExitCode;

const USAGE: &str = "\
usage: lsp [--goals GOALS...] [-- CHECK...]

A language server for Rattle source. An editor starts it and speaks to it over
standard input and output.

CHECK is the command that finds errors, such as a `rattle mir` step. It runs in
a copy of the workspace that has the unsaved text of open files, so relative
paths in it start at the workspace's folder (the first, if the window has more
than one). {out} in it becomes a file that is thrown away. Without it the server
reports no errors, and still answers hover, go to definition and completion.

GOALS is the command that finds open proof goals, such as
`cargo rattle prove --message-format json`. It runs in the same folder
when a file is saved, never while typing, one run at a time, and a new save or
the command `rattle.goals.stop` ends the one that runs. Without it there are no
goals. The words of GOALS end at `--` or at the end.";

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = lsp::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "lsp: {error}");
        std::process::exit(1);
    }
}

fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    if words == ["-h"] || words == ["--help"] {
        answer(format!("{USAGE}\n"));
        return ExitCode::SUCCESS;
    }
    let (goals, check) = match lsp::commands(&words) {
        Ok(both) => both,
        Err(why) => {
            let _ = writeln!(std::io::stderr(), "lsp: {why}\n{USAGE}");
            return ExitCode::from(2);
        }
    };
    let input = std::io::BufReader::new(std::io::stdin());
    match lsp::run(input, std::io::stdout().lock(), lsp::Server::new(check).with_goals(goals)) {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(e) => {
            let _ = writeln!(std::io::stderr(), "lsp: {e}");
            ExitCode::FAILURE
        }
    }
}
