// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the reply reader (`redis::resp::Parser`): any bytes, in any split, within the limits of a
//! reply, and a command written and read back. See `run.sh`.

#![no_main]

use redis::resp::{Limits, Parser, Value, command};

/// The values in `input`, fed `piece` bytes at a time, and whether reading ended in an error.
fn read(input: &[u8], piece: usize, limits: Limits) -> (Vec<Value>, bool) {
    let mut parser = Parser::new(limits);
    let (mut values, mut at) = (Vec::new(), 0);
    while at < input.len() {
        let end = input.len().min(at + piece.max(1));
        parser.feed(&input[at..end]);
        at = end;
        loop {
            match parser.next_value() {
                Ok(Some(value)) => values.push(value),
                Ok(None) => break,
                Err(_) => return (values, true),
            }
        }
    }
    (values, false)
}

/// How deep `value` nests aggregates, and how many values they hold.
fn measure(value: &Value) -> (usize, usize) {
    let children: Vec<&Value> = match value {
        Value::Array(Some(items)) | Value::Set(items) | Value::Push(items) => items.iter().collect(),
        Value::Map(entries) => entries.iter().flat_map(|(key, value)| [key, value]).collect(),
        Value::Attribute { attributes, reply } => {
            let mut children: Vec<&Value> = attributes.iter().flat_map(|(key, value)| [key, value]).collect();
            children.push(reply);
            children
        }
        // A null array, and every value that is not an aggregate, hold nothing.
        _ => return (0, 0),
    };
    let (mut depth, mut elements) = (1, children.len());
    for child in children {
        let (child_depth, child_elements) = measure(child);
        depth = depth.max(1 + child_depth);
        elements += child_elements;
    }
    (depth, elements)
}

/// The longest bulk string in `value`, and the longest line.
fn longest(value: &Value, bulk: &mut usize, line: &mut usize) {
    match value {
        Value::BulkString(Some(bytes)) | Value::VerbatimString(bytes) | Value::BlobError(bytes) => {
            *bulk = (*bulk).max(bytes.len())
        }
        Value::SimpleString(text) | Value::BigNumber(text) => *line = (*line).max(text.len()),
        // An error that is not UTF-8 has U+FFFD, of three bytes, for what was
        // wrong: it counts as the one byte of the line.
        Value::Error(text) => {
            let bytes = text.chars().map(|c| if c == char::REPLACEMENT_CHARACTER { 1 } else { c.len_utf8() }).sum();
            *line = (*line).max(bytes)
        }
        Value::Array(Some(items)) | Value::Set(items) | Value::Push(items) => {
            for item in items {
                longest(item, bulk, line);
            }
        }
        Value::Map(entries) => {
            for (key, value) in entries {
                longest(key, bulk, line);
                longest(value, bulk, line);
            }
        }
        Value::Attribute { attributes, reply } => {
            for (key, value) in attributes {
                longest(key, bulk, line);
                longest(value, bulk, line);
            }
            longest(reply, bulk, line);
        }
        _ => {}
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    // Five bytes set the limits of a reply; the rest is the reply.
    let [piece, depth, elements, bulk, line, input @ ..] = data else {
        return 0;
    };
    let limits = Limits {
        max_depth: usize::from(*depth) % 8,
        max_elements: 1 + usize::from(*elements) * 8,
        max_bulk: usize::from(*bulk) * 16,
        max_line: 8 + usize::from(*line) * 4,
        max_reply: 1 << 16,
    };
    let (whole, whole_failed) = read(input, input.len(), limits);
    // Bytes cut into any pieces give the same values, and the same error.
    // Compared as they print, so that a `nan` is equal to itself.
    assert_eq!(format!("{:?}", read(input, usize::from(*piece), limits)), format!("{:?}", (&whole, whole_failed)));
    // Every value is within the limits of the reply it came in.
    let (mut longest_bulk, mut longest_line) = (0, 0);
    for value in &whole {
        let (nesting, elements) = measure(value);
        // One aggregate more than the limit is opened before its children are refused.
        assert!(nesting <= limits.max_depth + 1);
        assert!(elements <= limits.max_elements);
        longest(value, &mut longest_bulk, &mut longest_line);
    }
    assert!(longest_bulk <= limits.max_bulk);
    assert!(longest_line <= limits.max_line);
    // A command is an array of bulk strings, and the reader reads it back as its arguments.
    let width = 1 + usize::from(*bulk) % 7;
    let args: Vec<&[u8]> = input.chunks(width).take(8).collect();
    let expected = Value::Array(Some(args.iter().map(|arg| Value::BulkString(Some(arg.to_vec()))).collect()));
    let mut parser = Parser::new(Limits::default());
    parser.feed(&command(&args));
    assert_eq!(parser.next_value(), Ok(Some(expected)));
    // A whole reply is let go of: nothing is held after its last byte.
    assert_eq!(parser.next_value(), Ok(None));
    assert!(!parser.has_pending());
    0
}
