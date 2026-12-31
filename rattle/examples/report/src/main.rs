// Copyright 2026 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! `report --by COLUMN --sum COLUMN FILE`: the total of an amount for each
//! value of another column, from a CSV file with a header line.
use args::{Arg, Command, Matches, Stop};
use csv::{Limits, Reader, Record, Writer};
use report::tally;
use std::collections::HashMap;
use std::fs::File;
use std::io::{Read, Write};

/// `12`, `12.3` or `12.34` in cents. No sign, no spaces, no separators.
fn cents(text: &str) -> Option<u64> {
    let (whole, part) = match text.split_once('.') {
        Some((whole, part)) if (1..=2).contains(&part.len()) => (whole, part),
        Some(_) => return None,
        None => (text, ""),
    };
    let digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if whole.is_empty() || !digits(whole) || !digits(part) {
        return None;
    }
    let hundredths = match part.len() {
        0 => 0,
        1 => part.parse::<u64>().ok()? * 10,
        _ => part.parse::<u64>().ok()?,
    };
    whole.parse::<u64>().ok()?.checked_mul(100)?.checked_add(hundredths)
}

fn money(cents: u64) -> String {
    format!("{}.{:02}", cents / 100, cents % 100)
}

/// What has been read: the names of the groups in the order they came, and
/// each row's group and amount.
#[derive(Default)]
struct Rows {
    names: Vec<String>,
    at: HashMap<String, usize>,
    groups: Vec<usize>,
    amounts: Vec<u64>,
}

struct Columns {
    by: usize,
    sum: usize,
    width: usize,
}

impl Rows {
    fn take(&mut self, record: &Record, columns: &Columns, line: usize) -> Result<(), String> {
        // a blank line, often the last one of an export
        if record.len() == 1 && record.first().is_some_and(String::is_empty) && columns.width != 1 {
            return Ok(());
        }
        if record.len() != columns.width {
            return Err(format!("line {line}: {} fields, and the header has {}", record.len(), columns.width));
        }
        let (Some(name), Some(amount)) = (record.get(columns.by), record.get(columns.sum)) else {
            return Err(format!("line {line}: too few fields"));
        };
        let amount = cents(amount).ok_or_else(|| format!("line {line}: {amount:?} is no amount (write 12 or 12.34)"))?;
        let group = match self.at.get(name) {
            Some(group) => *group,
            None => {
                let group = self.names.len();
                self.names.push(name.clone());
                self.at.insert(name.clone(), group);
                group
            }
        };
        self.groups.push(group);
        self.amounts.push(amount);
        Ok(())
    }
}

fn columns(header: &[String], by: &str, sum: &str) -> Result<Columns, String> {
    let find = |name: &str| {
        header.iter().position(|column| column == name).ok_or_else(|| format!("no column {name:?}; the file has {}", header.join(", ")))
    };
    Ok(Columns { by: find(by)?, sum: find(sum)?, width: header.len() })
}

fn read(input: &mut dyn Read, delimiter: u8, by: &str, sum: &str) -> Result<Rows, String> {
    let mut reader = Reader::new(delimiter, Limits::new(64 * 1024, 1000, 5_000_000));
    let mut rows = Rows::default();
    let mut found: Option<Columns> = None;
    let mut chunk = [0u8; 8192];
    loop {
        let length = input.read(&mut chunk).map_err(|e| e.to_string())?;
        let mut left = &chunk[..length];
        loop {
            let (record, done) = if length == 0 {
                (reader.finish().map_err(|e| e.to_string())?, true)
            } else {
                let (used, record) = reader.feed(left).map_err(|e| e.to_string())?;
                left = &left[used..];
                (record, left.is_empty())
            };
            if let Some(record) = record {
                match &found {
                    None => found = Some(columns(&record, by, sum)?),
                    Some(columns) => rows.take(&record, columns, reader.record_line())?,
                }
            }
            if done {
                break;
            }
        }
        if length == 0 {
            break;
        }
    }
    if found.is_none() {
        return Err("the file is empty: it needs a header line".to_string());
    }
    Ok(rows)
}

fn run(matches: &Matches) -> Result<(), Stop> {
    let by = matches.value("by").ok_or_else(|| matches.missing("by"))?;
    let sum = matches.value("sum").ok_or_else(|| matches.missing("sum"))?;
    let given = matches.value("delimiter").unwrap_or(",");
    let delimiter = match given.as_bytes() {
        &[byte] if byte.is_ascii() && !matches!(byte, b'"' | b'\r' | b'\n') => byte,
        _ => return Err(matches.invalid("delimiter", given, "write one ASCII character that is no quote and no line break")),
    };
    let path = matches.os_value("FILE").ok_or_else(|| matches.missing("FILE"))?;
    let shown = path.to_string_lossy();
    let mut file = File::open(path).map_err(|e| matches.error(&format!("{shown}: {e}")))?;
    let rows = read(&mut file, delimiter, by, sum).map_err(|e| matches.error(&format!("{shown}: {e}")))?;
    let totals = tally(&rows.groups, &rows.amounts, rows.names.len()).ok_or_else(|| matches.error("a total is too large"))?;
    let writer = Writer::new(delimiter).with_formula_guard(true);
    let mut out = writer.record(&[by, sum]);
    for (name, total) in rows.names.iter().zip(&totals) {
        out.push_str(&writer.record(&[name, &money(*total)]));
    }
    match std::io::stdout().write_all(out.as_bytes()) {
        // a reader that stops early, as `head` does, is no error
        Err(e) if e.kind() != std::io::ErrorKind::BrokenPipe => Err(matches.error(&format!("can't write the report: {e}"))),
        _ => Ok(()),
    }
}

fn main() {
    let command = Command::new("report")
        .about("Totals an amount column of a CSV file for each value of another.")
        .version("0.1.0")
        .arg(Arg::option("by", "COLUMN").required().help("the column that names the groups"))
        .arg(Arg::option("sum", "COLUMN").required().help("the column of the amounts"))
        .arg(Arg::option("delimiter", "C").short('d').default(",").help("what separates the fields"))
        .arg(Arg::positional("FILE").required().os().help("the CSV file, with a header line"));
    let matches = command.parse_env();
    if let Err(stop) = run(&matches) {
        stop.exit();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn report(text: &str) -> Result<Vec<(String, u64)>, String> {
        let rows = read(&mut text.as_bytes(), b',', "region", "amount")?;
        let totals = tally(&rows.groups, &rows.amounts, rows.names.len()).ok_or("too large")?;
        Ok(rows.names.into_iter().zip(totals).collect())
    }

    #[test]
    fn totals_by_group() {
        let text = "\u{feff}region,amount\r\nnorth,12.5\r\n\"south, east\",3\nnorth,0.07\n\n";
        assert_eq!(report(text), Ok(vec![("north".to_string(), 1257), ("south, east".to_string(), 300)]));
    }

    #[test]
    fn bad_input_says_where() {
        assert_eq!(report(""), Err("the file is empty: it needs a header line".to_string()));
        assert_eq!(report("a,b\n"), Err("no column \"region\"; the file has a, b".to_string()));
        assert_eq!(report("region,amount\nx\n"), Err("line 2: 1 fields, and the header has 2".to_string()));
        for amount in ["-1", "1.234", "1,5", "", " 1", "1.", ".5", "99999999999999999999", "184467440737095517"] {
            let found = report(&format!("region,amount\nx,\"{amount}\"\n"));
            assert!(found.as_ref().is_err_and(|e| e.starts_with("line 2: ")), "{amount}: {found:?}");
        }
        assert_eq!(report("region,amount\nx,100000000000000000\nx,100000000000000000\n"), Err("too large".to_string()));
        assert_eq!(report("region,amount\nx,\"1\n"), Err("line 3: a quoted field without its closing quote".to_string()));
    }
}
