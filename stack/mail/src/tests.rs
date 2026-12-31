//! The properties the module docs claim, checked here until they are
//! contracts. The guards that `stack/controls.py` could plant bugs in
//! are each checked by one test alone.

use crate::encoding::{base64, base64_wrapped, encoded_word, extended_value, quoted_printable};
use crate::message::{Attachment, Error as MessageError, Message};
use crate::secure::Transport;
use crate::smtp::{first_to_answer, resolve, share, unresolved, Client, Error as SmtpError, Options};
use std::io::{ErrorKind, Read, Write};
use std::net::{SocketAddr, TcpListener};
use std::time::{Duration, Instant};

mod secure;

// ---------- encoding ----------

#[test]
fn base64_matches_rfc4648_examples() {
    assert_eq!(base64(b""), "");
    assert_eq!(base64(b"f"), "Zg==");
    assert_eq!(base64(b"fo"), "Zm8=");
    assert_eq!(base64(b"foo"), "Zm9v");
    assert_eq!(base64(b"foob"), "Zm9vYg==");
    assert_eq!(base64(b"fooba"), "Zm9vYmE=");
    assert_eq!(base64(b"foobar"), "Zm9vYmFy");
}

#[test]
fn quoted_printable_encodes_and_wraps() {
    assert_eq!(quoted_printable(b"hello world"), "hello world");
    assert_eq!(quoted_printable(&[0x00, 0xFF, b'=']), "=00=FF=3D");
    assert_eq!(quoted_printable(b"hello "), "hello=20");
    assert_eq!(quoted_printable(b"a\nb"), "a\r\nb");
    let long = vec![b'a'; 100];
    let encoded = quoted_printable(&long);
    for line in encoded.split("\r\n") {
        assert!(line.len() <= 76, "line too long: {}", line.len());
    }
}

#[test]
fn quoted_printable_keeps_crlf_line_breaks() {
    // A CRLF in the text stays one line break; a lone CR is encoded so
    // it can never double a break when decoded.
    assert_eq!(quoted_printable(b"a\r\nb"), "a\r\nb");
    assert_eq!(quoted_printable(b"a \r\nb"), "a=20\r\nb");
    assert_eq!(quoted_printable(b"a\rb"), "a=0Db");
}

#[test]
fn base64_wrapped_lines_at_76_characters() {
    let data = vec![0xAB; 1000];
    let encoded = base64_wrapped(&data);
    for line in encoded.split("\r\n") {
        assert!(line.len() <= 76, "line too long: {}", line.len());
    }
    // Wrapping does not change the content.
    assert_eq!(encoded.replace("\r\n", ""), base64(&data));
}

#[test]
fn encoded_word_wraps_non_ascii() {
    assert_eq!(encoded_word("hello"), "hello");
    let encoded = encoded_word("h\u{e9}llo");
    assert!(encoded.starts_with("=?UTF-8?"), "got: {encoded}");
    assert!(encoded.ends_with("?="), "got: {encoded}");
    assert!(encoded.len() <= 75, "too long: {}", encoded.len());
}

#[test]
fn encoded_words_are_capped_at_75_characters() {
    let encoded = encoded_word(&"\u{e9}".repeat(30));
    let words: Vec<&str> = encoded.split(' ').collect();
    assert!(words.len() > 1, "expected several words: {encoded}");
    for word in words {
        assert!(word.len() <= 75, "word too long: {} chars", word.len());
        assert!(word.starts_with("=?UTF-8?"), "got: {word}");
        assert!(word.ends_with("?="), "got: {word}");
    }
}

#[test]
fn encoded_words_split_only_when_both_forms_are_full() {
    // 57 plain bytes and a two-byte character fill the Q form exactly.
    let a = "a".repeat(57);
    assert_eq!(encoded_word(&format!("{a}éz")), format!("=?UTF-8?Q?{a}=C3=A9?= =?UTF-8?Q?z?="));
    // Fifteen three-byte characters fill the B form. Never split the next character.
    let full = "界".repeat(15);
    assert_eq!(encoded_word(&format!("{full}𝄞")),
               format!("=?UTF-8?B?{}?= =?UTF-8?B?{}?=", base64(full.as_bytes()), base64("𝄞".as_bytes())));
}

#[test]
fn q_encoding_escapes_underscore_and_question_mark() {
    // Long enough ASCII that the Q form is the shorter one.
    let text = format!("{}_? \u{e9}", "a".repeat(30));
    let encoded = encoded_word(&text);
    assert!(encoded.starts_with("=?UTF-8?Q?"), "got: {encoded}");
    assert!(encoded.contains("=5F"), "underscore not encoded: {encoded}");
    assert!(encoded.contains("=3F"), "question mark not encoded: {encoded}");
}

#[test]
fn spaces_inside_the_text_survive_encoding() {
    // The whole value fits in one encoded-word, so the space is encoded
    // inside it instead of being lost between two words.
    let encoded = encoded_word("h\u{e9}llo w\u{f6}rld");
    assert_eq!(encoded.matches("=?UTF-8?").count(), 1, "got: {encoded}");
}

#[test]
fn an_extended_value_keeps_only_what_rfc_2231_allows() {
    // Section 7: any ASCII character except space, controls, `*`, `'`,
    // `%` and the tspecials of RFC 2045.
    let kept = "AZaz09!#$&+-.^_`{|}~";
    assert_eq!(extended_value(kept), format!("utf-8''{kept}"));
    assert_eq!(extended_value(" *'%"), "utf-8''%20%2A%27%25");
    assert_eq!(extended_value("()<>@,;:\\\"/[]?="), "utf-8''%28%29%3C%3E%40%2C%3B%3A%5C%22%2F%5B%5D%3F%3D");
    assert_eq!(extended_value("\t\u{7f}"), "utf-8''%09%7F");
    assert_eq!(extended_value("\u{fc}\u{20ac}\u{1f4ce}"), "utf-8''%C3%BC%E2%82%AC%F0%9F%93%8E");
}

// ---------- message builder ----------

fn basic_message() -> Message {
    Message {
        from: "alice@example.com".to_string(),
        to: vec!["bob@example.com".to_string()],
        cc: vec![],
        subject: "Hello".to_string(),
        date: "Mon, 01 Jan 2024 12:00:00 +0000".to_string(),
        message_id: None,
        text: Some("Hello, Bob!".to_string()),
        html: None,
        attachments: vec![],
    }
}

#[test]
fn a_simple_message_has_the_required_headers() {
    let bytes = basic_message().build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    assert!(text.contains("From: alice@example.com\r\n"), "got: {text}");
    assert!(text.contains("To: bob@example.com\r\n"), "got: {text}");
    assert!(text.contains("Subject: Hello\r\n"), "got: {text}");
    assert!(text.contains("Date: Mon, 01 Jan 2024 12:00:00 +0000\r\n"), "got: {text}");
    let id = text.lines().find(|l| l.starts_with("Message-ID: <")).unwrap_or_default();
    assert!(id.ends_with("@example.com>"), "got: {text}");
    assert!(text.contains("MIME-Version: 1.0\r\n"), "got: {text}");
    assert!(text.contains("Content-Type: text/plain; charset=utf-8\r\n"), "got: {text}");
    assert!(text.contains("Content-Transfer-Encoding: quoted-printable\r\n"), "got: {text}");
    assert!(text.contains("\r\n\r\nHello, Bob!"), "got: {text}");
}

#[test]
fn header_injection_is_refused() {
    for bad in [
        "evil\r\nBcc: victim@example.com",
        "evil\nBcc: victim@example.com",
        "evil\0Bcc: x",
        "evil\u{1}Bcc: x",
        "evil\u{b}Bcc: x",
        "evil\u{c}Bcc: x",
        "evil\u{7f}Bcc: x",
    ] {
        let mut msg = basic_message();
        msg.subject = bad.to_string();
        assert!(msg.build().is_err(), "subject {:?} was not refused", bad);
        msg.from = bad.to_string();
        assert!(msg.build().is_err(), "from {:?} was not refused", bad);
        msg.to = vec![bad.to_string()];
        assert!(msg.build().is_err(), "to {:?} was not refused", bad);
    }
}

#[test]
fn a_date_or_message_id_that_is_not_ascii_is_refused() {
    let mut msg = basic_message();
    msg.date = "1 févr. 2024".to_string();
    assert!(msg.build().is_err());
    let mut msg = basic_message();
    msg.message_id = Some("<täst@example.com>".to_string());
    assert!(msg.build().is_err());
}

#[test]
fn non_ascii_subject_becomes_an_encoded_word() {
    let mut msg = basic_message();
    msg.subject = "h\u{e9}llo w\u{f6}rld".to_string();
    let bytes = msg.build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    assert!(text.contains("Subject: =?UTF-8?"), "got: {text}");
}

#[test]
fn a_subject_that_looks_like_an_encoded_word_is_shown_as_it_was_written() {
    // "=?UTF-8?B?SGk=?=" as it is would be shown as "Hi".
    let mut msg = basic_message();
    msg.subject = "What is =?UTF-8?B?SGk=?= for?".to_string();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(!text.contains("=?UTF-8?B?SGk=?="), "got: {text}");
    assert!(text.contains("\r\nSubject: =?UTF-8?B?V2hhdCBpcyA9P1VURi04P0I/U0drPT89IGZvcj8=?=\r\n"), "got: {text}");
    // A `=` and a `?` apart start no encoded-word.
    assert_eq!(encoded_word("1 + 1 = 2? Yes?="), "1 + 1 = 2? Yes?=");

    // The space fills the first Q word. The apparent word after it is literal text.
    let prefix = "a".repeat(62);
    msg.subject = format!("{prefix} =?UTF-8?Q?yes?=");
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let folded = format!("\r\nSubject:\r\n =?UTF-8?Q?{prefix}_?=\r\n =?UTF-8?B?PT9VVEYtOD9RP3llcz89?=\r\n");
    assert!(text.contains(&folded), "got: {text}");
}

#[test]
fn a_header_with_encoded_words_is_folded_at_76_characters() {
    // RFC 2047 section 2: a line with an encoded-word has at most 76 characters.
    let mut msg = basic_message();
    msg.subject = "Gr\u{fc}\u{df}e aus K\u{f6}ln ".repeat(10);
    msg.to = (0..5).map(|n| format!("J\u{f6}rg {n} <joerg.{n}@example.com>")).collect();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let (head, _) = text.split_once("\r\n\r\n").unwrap();
    for line in head.split("\r\n") {
        assert!(line.len() <= 76, "{} characters: {line}", line.len());
    }
    // Unfolded, the fields are what they would be on one line.
    let unfolded = head.replace("\r\n ", " ");
    let to: Vec<String> =
        (0..5).map(|n| format!("{} <joerg.{n}@example.com>", encoded_word(&format!("J\u{f6}rg {n}")))).collect();
    assert!(unfolded.contains(&format!("\r\nTo: {}\r\n", to.join(", "))), "got: {head}");
    assert!(unfolded.contains(&format!("\r\nSubject: {}\r\n", encoded_word(&msg.subject))), "got: {head}");
    // A line of 76 is as long as it may be: one character more is folded.
    for (letters, line) in [(49, "\r\nSubject: =?UTF-8?Q?"), (50, "\r\nSubject:\r\n =?UTF-8?Q?")] {
        msg.subject = format!("{}\u{e9}", "x".repeat(letters));
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        assert!(text.contains(line), "with {letters} letters, got: {text}");
    }
    // A header in ASCII has the longer limit, and stays on one line up to it.
    msg.subject = "plain words ".repeat(20);
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(text.contains(&format!("Subject: {}\r\n", msg.subject)), "got: {text}");
}

#[test]
fn text_and_html_become_multipart_alternative() {
    let mut msg = basic_message();
    msg.html = Some("<p>Hello, Bob!</p>".to_string());
    let bytes = msg.build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    assert!(text.contains("Content-Type: multipart/alternative;"), "got: {text}");
    assert!(text.contains("text/plain; charset=utf-8"), "got: {text}");
    assert!(text.contains("text/html; charset=utf-8"), "got: {text}");
}

#[test]
fn attachments_are_base64_in_multipart_mixed() {
    let mut msg = basic_message();
    msg.attachments.push(Attachment {
        filename: "hello.txt".to_string(),
        content_type: "text/plain".to_string(),
        data: b"Hello attachment!".to_vec(),
    });
    let bytes = msg.build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    assert!(text.contains("Content-Type: multipart/mixed;"), "got: {text}");
    assert!(text.contains("Content-Transfer-Encoding: base64"), "got: {text}");
    assert!(text.contains("filename=\"hello.txt\""), "got: {text}");
}

#[test]
fn a_single_text_part_in_mixed_keeps_its_exact_content() {
    // RFC 2046 section 5.1.1: the CRLF immediately before a boundary
    // delimiter belongs to the delimiter, so the text part must not
    // gain a trailing line break.
    let mut msg = basic_message();
    msg.text = Some("Hello".to_string());
    msg.attachments.push(Attachment {
        filename: "a.txt".to_string(),
        content_type: "text/plain".to_string(),
        data: b"x".to_vec(),
    });
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let boundary = "=_mail_mixed_boundary_=";
    // Part 1 runs from the first boundary to the CRLF that precedes
    // the next one; that CRLF belongs to the delimiter.
    let part = text.split(&format!("--{boundary}\r\n")).nth(1).unwrap();
    let content = part.split_once("\r\n\r\n").unwrap().1;
    let content = content.strip_suffix("\r\n").unwrap();
    assert_eq!(content, "Hello", "got: {content:?}");
}

#[test]
fn attachment_fields_cannot_inject_headers() {
    for bad in ["a.txt\"\r\nBcc: victim@example.com", "a.txt\nBcc: x", "a\0.txt", "a\u{b}.txt", "a\u{7f}.txt"] {
        let mut msg = basic_message();
        msg.attachments.push(Attachment {
            filename: bad.to_string(),
            content_type: "text/plain".to_string(),
            data: b"x".to_vec(),
        });
        assert!(msg.build().is_err(), "filename {:?} was not refused", bad);
    }
    for bad in ["text/plain\"\r\nBcc: victim@example.com", "text/plain\nBcc: x", "text/plain\0", "text/plain\u{b}", "text/plain\u{7f}"] {
        let mut msg = basic_message();
        msg.attachments.push(Attachment {
            filename: "a.txt".to_string(),
            content_type: bad.to_string(),
            data: b"x".to_vec(),
        });
        assert!(msg.build().is_err(), "content type {:?} was not refused", bad);
    }
}

#[test]
fn quotes_in_a_filename_are_escaped() {
    let mut msg = basic_message();
    msg.attachments.push(Attachment {
        filename: "a\"b\\c.txt".to_string(),
        content_type: "text/plain".to_string(),
        data: b"x".to_vec(),
    });
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(text.contains("filename=\"a\\\"b\\\\c.txt\""), "got: {text}");
    assert!(text.contains("name=\"a\\\"b\\\\c.txt\""), "got: {text}");
}

#[test]
fn text_that_looks_like_an_encoded_word_is_encoded() {
    // A reader decodes `=?...?=` wherever it stands, and would show other text than was given.
    assert_eq!(encoded_word("=?"), "=?UTF-8?B?PT8=?=");
    assert_eq!(encoded_word("a = b?"), "a = b?");
    let mut msg = basic_message();
    msg.subject = "=?UTF-8?Q?boss?=".to_string();
    let out = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(!out.contains("=?UTF-8?Q?boss?="), "got: {out}");
}

#[test]
fn a_filename_that_looks_encoded_is_an_extended_parameter() {
    let mut msg = basic_message();
    msg.attachments = vec![Attachment {
        filename: "=?UTF-8?Q?x?=.txt".to_string(),
        content_type: "text/plain".to_string(),
        data: b"x".to_vec(),
    }];
    let out = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(out.contains("filename*=utf-8''%3D%3FUTF-8%3FQ%3Fx%3F%3D.txt\r\n"), "got: {out}");
}

#[test]
fn a_non_ascii_filename_is_an_extended_parameter() {
    let cases = [
        ("\u{dc}bersicht 2026.pdf", "%C3%9Cbersicht%202026.pdf"),
        ("\u{1f4ce} 100% \"it's\".txt", "%F0%9F%93%8E%20100%25%20%22it%27s%22.txt"),
    ];
    for (filename, encoded) in cases {
        let mut msg = basic_message();
        msg.attachments.push(Attachment {
            filename: filename.to_string(),
            content_type: "application/pdf".to_string(),
            data: b"x".to_vec(),
        });
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        assert!(text.is_ascii(), "got: {text}");
        assert!(text.contains(&format!("Content-Type: application/pdf; name*=utf-8''{encoded}\r\n")), "got: {text}");
        assert!(text.contains(&format!("Content-Disposition: attachment; filename*=utf-8''{encoded}\r\n")), "got: {text}");
    }
}

#[test]
fn an_ascii_filename_stays_a_quoted_string() {
    let mut msg = basic_message();
    msg.attachments.push(Attachment {
        filename: "it's 100% *new*.txt".to_string(),
        content_type: "text/plain".to_string(),
        data: b"x".to_vec(),
    });
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(text.contains("Content-Type: text/plain; name=\"it's 100% *new*.txt\"\r\n"), "got: {text}");
    assert!(text.contains("Content-Disposition: attachment; filename=\"it's 100% *new*.txt\"\r\n"), "got: {text}");
}

#[test]
fn an_encoded_filename_counts_toward_the_line_limit() {
    // `Content-Disposition: attachment; filename*=utf-8''` is 50 bytes,
    // which leaves 948 for the name: 158 times the 6 of `%C3%BC`.
    for (count, fits) in [(158, true), (159, false)] {
        let mut msg = basic_message();
        msg.attachments.push(Attachment {
            filename: "\u{fc}".repeat(count),
            content_type: "text/plain".to_string(),
            data: b"x".to_vec(),
        });
        match msg.build() {
            Ok(bytes) => {
                assert!(fits, "{count} characters were not refused");
                let text = String::from_utf8(bytes).unwrap();
                assert_eq!(text.split("\r\n").map(str::len).max(), Some(998));
            }
            Err(error) => {
                assert!(!fits, "{count} characters were refused");
                assert_eq!(error, MessageError::LineTooLong);
            }
        }
    }
}

#[test]
fn a_long_content_type_leaves_less_room_for_the_filename() {
    // `Content-Type: `, this type of 71 bytes and `; name*=utf-8''` are
    // 100 bytes, which leaves 898: 149 times the 6 of `%C3%BC`. The
    // Content-Disposition line alone would still have room for 158.
    let content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
    for (count, fits) in [(149, true), (150, false)] {
        let mut msg = basic_message();
        msg.attachments.push(Attachment {
            filename: "\u{fc}".repeat(count),
            content_type: content_type.to_string(),
            data: b"x".to_vec(),
        });
        match msg.build() {
            Ok(_) => assert!(fits, "{count} characters were not refused"),
            Err(error) => {
                assert!(!fits, "{count} characters were refused");
                assert_eq!(error, MessageError::LineTooLong);
            }
        }
    }
}

#[test]
fn one_to_header_with_all_recipients() {
    let mut msg = basic_message();
    msg.to = vec!["bob@example.com".to_string(), "carol@example.com".to_string()];
    msg.cc = vec!["dave@example.com".to_string()];
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(text.contains("To: bob@example.com, carol@example.com\r\n"), "got: {text}");
    assert_eq!(text.matches("To: ").count(), 1, "got: {text}");
    assert!(text.contains("Cc: dave@example.com\r\n"), "got: {text}");
    assert_eq!(text.matches("Cc: ").count(), 1, "got: {text}");
}

#[test]
fn a_display_name_is_encoded_but_the_address_stays_as_is() {
    let mut msg = basic_message();
    msg.from = "\"Jos\u{e9} Garc\u{ed}a\" <jose@example.com>".to_string();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let from_line = text.lines().find(|l| l.starts_with("From: ")).unwrap();
    assert!(from_line.contains("<jose@example.com>"), "got: {from_line}");
    assert_eq!(from_line.matches("=?UTF-8?").count(), 1, "got: {from_line}");
}

#[test]
fn a_quoted_display_name_is_encoded_without_its_quotes() {
    // The quotes and escapes are how the name is written, not part of it: inside
    // an encoded-word a reader would show them.
    for (from, name) in [
        ("\"Doe, J\u{f6}rg\" <j@example.com>", "Doe, J\u{f6}rg"),
        ("\"J\u{f6}rg \\\"JD\\\" \\\\ Doe\" <j@example.com>", "J\u{f6}rg \"JD\" \\ Doe"),
        ("\"J\u{f6}rg (work)\" <j@example.com>", "J\u{f6}rg (work)"),
        ("Dr. \"J\u{f6}rg\" Doe <j@example.com>", "Dr. J\u{f6}rg Doe"),
        // In a comment a quote is a character like any other.
        ("J\u{f6}rg (\"JD\") <j@example.com>", "J\u{f6}rg (\"JD\")"),
    ] {
        let mut msg = basic_message();
        msg.from = from.to_string();
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        let from_line = text.lines().find(|l| l.starts_with("From: ")).unwrap();
        assert_eq!(from_line, format!("From: {} <j@example.com>", encoded_word(name)), "for {from}");
    }
    // An ASCII name keeps the quotes it was given: they are its syntax there. That
    // goes for one with a no-break space around it too, which is not written.
    for from in ["\"Doe, Jane\" <jane@example.com>", "\u{a0}\"Doe, Jane\"\u{a0}<jane@example.com>"] {
        let mut msg = basic_message();
        msg.from = from.to_string();
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        assert!(text.contains("From: \"Doe, Jane\" <jane@example.com>\r\n"), "got: {text}");
    }
    // Without them this name would be a second address.
    let mut msg = basic_message();
    msg.from = "\"Jane <eve@example.org>\"\u{a0}<j@example.com>".to_string();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    assert!(text.contains("From: \"Jane <eve@example.org>\" <j@example.com>\r\n"), "got: {text}");
}

#[test]
fn a_non_ascii_addr_spec_is_refused_not_encoded() {
    // RFC 2047 section 5: an encoded-word MUST NOT appear in an
    // addr-spec. A non-ASCII address therefore cannot be written as
    // one; it is refused instead of being wrapped as a whole.
    let mut msg = basic_message();
    // A bare addr-spec with non-ASCII bytes.
    msg.from = "j\u{fc}rgen@example.com".to_string();
    assert!(matches!(msg.build(), Err(MessageError::NonAsciiAddrSpec(_))));
    // A non-ASCII addr-spec inside angle brackets.
    msg.from = "J\u{fc}rgen <j\u{fc}rgen@example.com>".to_string();
    assert!(matches!(msg.build(), Err(MessageError::NonAsciiAddrSpec(_))));
    // A malformed angle address: the whole value would be an addr-spec.
    msg.from = "J\u{fc}rgen <jose@example.com".to_string();
    assert!(matches!(msg.build(), Err(MessageError::NonAsciiAddrSpec(_))));
    // The same non-ASCII text is fine as a display name.
    msg.from = "J\u{fc}rgen <jose@example.com>".to_string();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let from_line = text.lines().find(|l| l.starts_with("From: ")).unwrap();
    assert!(from_line.contains("<jose@example.com>"), "got: {from_line}");
    assert!(from_line.contains("=?UTF-8?"), "got: {from_line}");
}

#[test]
fn a_boundary_collision_in_attachment_data_gets_a_longer_boundary() {
    let mut msg = basic_message();
    msg.attachments.push(Attachment {
        filename: "x.bin".to_string(),
        content_type: "application/octet-stream".to_string(),
        data: b"=_mail_mixed_boundary_=____".to_vec(),
    });
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    // Five underscores: one more than the four the data has after the prefix.
    assert!(text.contains("boundary=\"=_mail_mixed_boundary_=_____\""), "got: {text}");
}

#[test]
fn default_message_id_ignores_angle_brackets_in_quoted_display_name() {
    let mut msg = basic_message();
    msg.from = "\"a<b@evil.tld>\" <alice@example.com>".to_string();
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let id = text.lines().find(|l| l.starts_with("Message-ID: <")).unwrap_or_default();
    assert!(id.ends_with("@example.com>"), "got: {id}");
    assert!(!id.contains("evil.tld"), "got: {id}");
    // Nor those in a comment, or behind an escaped quote.
    for from in ["(<b@evil.tld>) <alice@example.com>", "\"a\\\"<b@evil.tld>\" <alice@example.com>"] {
        msg.from = from.to_string();
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        assert!(!text.lines().any(|l| l.starts_with("Message-ID: <") && l.contains("evil.tld")), "{from}: {text}");
    }
}

#[test]
fn a_hostile_boundary_in_attachment_data_cannot_hang_build() {
    let mut msg = basic_message();
    let mut data = b"=_mail_mixed_boundary_=".to_vec();
    data.extend(vec![b'_'; 100_000]);
    msg.attachments.push(Attachment {
        filename: "x.bin".to_string(),
        content_type: "application/octet-stream".to_string(),
        data,
    });
    // The boundary would have to grow past 998 bytes, so the message is
    // refused with LineTooLong instead of making the search quadratic.
    assert!(matches!(msg.build(), Err(MessageError::LineTooLong)));
}

#[test]
fn no_line_exceeds_998_bytes() {
    // A header that cannot fit is refused, not folded past the limit.
    let mut msg = basic_message();
    msg.subject = "x".repeat(2000);
    assert!(matches!(msg.build(), Err(MessageError::LineTooLong)));

    // A large attachment is wrapped at 76 characters, so every line of
    // the built message stays within the limit.
    let mut msg = basic_message();
    msg.attachments.push(Attachment {
        filename: "big.bin".to_string(),
        content_type: "application/octet-stream".to_string(),
        data: vec![0xAB; 1000],
    });
    let bytes = msg.build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    for line in text.split("\r\n") {
        assert!(line.len() <= 998, "line too long: {} bytes", line.len());
    }
}

#[test]
fn a_message_without_body_is_refused() {
    let mut msg = basic_message();
    msg.text = None;
    msg.html = None;
    assert!(msg.build().is_err());
}

// ---------- SMTP client ----------

fn read_line(stream: &mut std::net::TcpStream, received: &mut Vec<u8>) -> Vec<u8> {
    let mut line = Vec::new();
    let mut byte = [0u8; 1];
    loop {
        match stream.read(&mut byte) {
            Ok(0) => break,
            Ok(_) => {
                received.push(byte[0]);
                if byte[0] == b'\n' {
                    break;
                }
                line.push(byte[0]);
            }
            Err(_) => break,
        }
    }
    if line.last() == Some(&b'\r') {
        line.pop();
    }
    line
}

fn read_data(stream: &mut std::net::TcpStream, received: &mut Vec<u8>) {
    let mut data = Vec::new();
    let mut byte = [0u8; 1];
    loop {
        match stream.read(&mut byte) {
            Ok(0) => break,
            Ok(_) => {
                received.push(byte[0]);
                data.push(byte[0]);
                if data.ends_with(b"\r\n.\r\n") {
                    break;
                }
            }
            Err(_) => break,
        }
    }
}

fn fake_server(greeting: &'static str, replies: Vec<&'static str>) -> (std::net::SocketAddr, std::thread::JoinHandle<Vec<u8>>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let thread = std::thread::spawn(move || {
        // (a client that gave up on a reply it did not understand has closed: a write then fails, and the test
        // reads what was received, so that is not a fault of the server)
        let (mut stream, _) = listener.accept().unwrap();
        let mut received = Vec::new();
        stream.write_all(greeting.as_bytes()).ok();
        stream.write_all(b"\r\n").ok();
        let mut step = 0;
        loop {
            let line = read_line(&mut stream, &mut received);
            if line.is_empty() {
                break;
            }
            let text = String::from_utf8_lossy(&line).to_uppercase();
            if text.starts_with("DATA") {
                let reply = replies.get(step).copied().unwrap_or("354 go ahead");
                stream.write_all(reply.as_bytes()).ok();
                stream.write_all(b"\r\n").ok();
                step += 1;
                // A server that did not say 354 reads no message.
                if !reply.starts_with("354") {
                    continue;
                }
                read_data(&mut stream, &mut received);
                let reply = replies.get(step).copied().unwrap_or("250 accepted");
                stream.write_all(reply.as_bytes()).ok();
                stream.write_all(b"\r\n").ok();
                step += 1;
            } else if text.starts_with("QUIT") {
                let reply = replies.get(step).copied().unwrap_or("221 bye");
                stream.write_all(reply.as_bytes()).ok();
                stream.write_all(b"\r\n").ok();
                break;
            } else {
                let reply = replies.get(step).copied().unwrap_or("250 OK");
                stream.write_all(reply.as_bytes()).ok();
                stream.write_all(b"\r\n").ok();
                step += 1;
            }
        }
        received
    });
    (address, thread)
}

#[test]
fn the_client_sends_a_full_conversation() {
    let (addr, handle) = fake_server(
        "220 fake.server ESMTP ready",
        vec![
            "250-A fake.server says hello\r\n250-PIPELINING\r\n250 OK",
            "250 sender ok",
            "250 recipient ok",
            "354 go ahead",
            "250 message accepted",
            "221 bye",
        ],
    );
    let port = addr.port();
    let mut options = Options::default();
    options.timeout = Duration::from_secs(5);
    let mut client = Client::connect("127.0.0.1", port, options).unwrap();
    let message = b"From: a@b.c\r\n\r\nHello\r\n".to_vec();
    client.send("alice@example.com", &["bob@example.com".to_string()], &message).unwrap();
    client.quit().unwrap();
    let received = handle.join().unwrap();
    let text = String::from_utf8_lossy(&received);
    assert!(text.contains("EHLO"), "got: {text}");
    assert!(text.contains("MAIL FROM:<alice@example.com>"), "got: {text}");
    assert!(text.contains("RCPT TO:<bob@example.com>"), "got: {text}");
    assert!(text.contains("DATA"), "got: {text}");
    assert!(text.contains("QUIT"), "got: {text}");
}

#[test]
fn dot_stuffing_doubles_leading_dots() {
    let (addr, handle) = fake_server(
        "220 ready",
        vec![
            "250 hello",
            "250 sender ok",
            "250 recipient ok",
            "354 go",
            "250 accepted",
            "221 bye",
        ],
    );
    let port = addr.port();
    let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
    let message = b"line one\r\n.dot line\r\n..two dots\r\n".to_vec();
    client.send("a@b.c", &["d@e.f".to_string()], &message).unwrap();
    client.quit().unwrap();
    let received = handle.join().unwrap();
    let text = String::from_utf8_lossy(&received);
    assert!(text.contains("\r\n..dot line\r\n"), "dot not stuffed: {text}");
    assert!(text.contains("\r\n...two dots\r\n"), "dot not stuffed: {text}");
}

#[test]
fn data_terminator_does_not_add_a_blank_line() {
    let (addr, handle) = fake_server(
        "220 ready",
        vec![
            "250 hello",
            "250 sender ok",
            "250 recipient ok",
            "354 go",
            "250 accepted",
            "221 bye",
        ],
    );
    let port = addr.port();
    let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
    // The message already ends with CRLF, so the data is terminated
    // directly by `.\r\n`, not by an extra blank line.
    let message = b"From: a@b.c\r\n\r\nHello\r\n".to_vec();
    client.send("a@b.c", &["d@e.f".to_string()], &message).unwrap();
    client.quit().unwrap();
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(received.contains("Hello\r\n.\r\n"), "got: {received}");
    assert!(!received.contains("Hello\r\n\r\n.\r\n"), "extra blank line: {received}");
}

#[test]
fn a_bare_cr_or_lf_in_a_message_is_refused_before_anything_is_sent() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "221 bye"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    // The first two would end the data early on a server that takes a bare
    // LF or CR as a line end, and have the rest read as commands.
    for message in [
        &b"hi\n.\r\nMAIL FROM:<evil@x.org>\r\n"[..],
        b"hi\r.\r\nMAIL FROM:<evil@x.org>\r\n",
        b"\nx",
        b"x\r",
        b"x\r\r\n",
    ] {
        let result = client.send("a@b.c", &["d@e.f".to_string()], message);
        assert!(matches!(result, Err(crate::smtp::Error::BadRequest(_))), "{message:?}: {result:?}");
    }
    client.quit().unwrap();
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(!received.contains("MAIL"), "got: {received}");
}

#[test]
fn a_refused_recipient_resets_the_transaction() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "250 sender ok", "550 no such user"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let error = client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap_err();
    assert_eq!(error.code(), Some(550));
    client.quit().unwrap();
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(received.contains("RSET\r\n"), "got: {received}");
}

#[test]
fn a_reply_to_data_other_than_354_sends_no_message() {
    let replies = vec!["250 hello", "250 sender ok", "250 recipient ok", "250 what"];
    let (addr, handle) = fake_server("220 ready", replies);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let result = client.send("a@b.c", &["d@e.f".to_string()], b"secret text");
    assert!(matches!(result, Err(crate::smtp::Error::Protocol(_))), "{result:?}");
    drop(client);
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(!received.contains("secret text"), "got: {received}");
}

#[test]
fn the_debug_output_of_options_hides_the_password() {
    let mut options = Options::default();
    options.auth = Some(("user".to_string(), "hunter2".to_string()));
    let text = format!("{options:?}");
    assert!(text.contains("user") && !text.contains("hunter2"), "{text}");
}

#[test]
fn a_nul_in_a_password_is_refused() {
    let (addr, _handle) = fake_server("220 ready", vec!["250 hello"]);
    let mut options = Options::default();
    options.auth = Some(("user".to_string(), "a\0b".to_string()));
    let result = Client::connect("127.0.0.1", addr.port(), options);
    assert!(matches!(result, Err(crate::smtp::Error::BadRequest(_))));
}

#[test]
fn a_comma_in_a_display_name_is_encoded() {
    let encoded = encoded_word("M\u{fc}ller, Hans");
    assert!(!encoded.contains(','), "got: {encoded}");
}

#[test]
fn each_message_built_without_an_id_gets_its_own() {
    let message = Message {
        from: "a@b.c".to_string(),
        to: vec!["d@e.f".to_string()],
        cc: vec![],
        subject: "s".to_string(),
        date: "Tue, 22 Dec 2026 00:00:00 +0000".to_string(),
        message_id: None,
        text: Some("x".to_string()),
        html: None,
        attachments: vec![],
    };
    let id = || {
        let built = String::from_utf8(message.build().unwrap()).unwrap();
        built.lines().find(|l| l.starts_with("Message-ID: ")).map(str::to_string)
    };
    assert_ne!(id(), id());
}

#[test]
fn a_server_error_is_returned_with_its_code() {
    let (addr, _handle) = fake_server(
        "220 ready",
        vec!["250 hello", "550 mailbox unavailable"],
    );
    let port = addr.port();
    let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
    let err = client.send("a@b.c", &["nobody@nowhere.xyz".to_string()], b"test").unwrap_err();
    assert_eq!(err.code(), Some(550), "got: {:?}", err);
}

// On Windows the reset drops what the client had not read yet.
#[cfg_attr(windows, ignore = "Windows drops unread data when the peer resets")]
#[test]
fn the_reason_that_a_server_gave_before_it_closed_is_read_after_the_reset() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let stream = std::net::TcpStream::connect(listener.local_addr().unwrap()).unwrap();
    listener.accept().unwrap().0.write_all(b"421 idle for too long\r\n").unwrap(); // and closes
    let mut transport = Transport::Plain(stream);
    let deadline = Instant::now() + Duration::from_secs(5);
    transport.write_all(b"M", deadline).unwrap();
    std::thread::sleep(Duration::from_millis(50)); // the reset comes back
    let mut reply = [0u8; 64];
    let n = transport.read(&mut reply, deadline).unwrap();
    assert_eq!(&reply[..n], b"421 idle for too long\r\n");
    // A write says that the connection is over, and not that a timeout was refused. On a Mac it can take a few.
    let kind = loop {
        match transport.write_all(b"M", deadline) {
            Ok(()) => std::thread::sleep(Duration::from_millis(10)),
            Err(SmtpError::Io(kind)) => break kind,
            Err(other) => panic!("{other:?}"),
        }
    };
    assert!(Instant::now() < deadline, "the connection is over");
    assert_ne!(kind, std::io::ErrorKind::InvalidInput);
}

// On Windows the reset drops what the client had not read yet.
#[cfg_attr(windows, ignore = "Windows drops unread data when the peer resets")]
#[test]
fn a_server_that_closes_with_a_421_has_not_taken_the_message() {
    // While the connection was idle, and after `DATA`.
    for (commands, last) in [(1, "250 hello\r\n421 idle for too long\r\n"), (4, "354 go ahead\r\n421 shutting down\r\n")] {
        for _ in 0..20 {
            let listener = TcpListener::bind("127.0.0.1:0").unwrap();
            let port = listener.local_addr().unwrap().port();
            let server = std::thread::spawn(move || {
                let (mut stream, _) = listener.accept().unwrap();
                stream.write_all(b"220 ready\r\n").unwrap();
                for _ in 1..commands {
                    read_line(&mut stream, &mut Vec::new());
                    stream.write_all(b"250 OK\r\n").unwrap();
                }
                read_line(&mut stream, &mut Vec::new());
                stream.write_all(last.as_bytes()).unwrap();
            });
            let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
            if commands == 1 {
                server.join().unwrap(); // It has closed before the client asks for anything.
            }
            let sent = client.send("a@b.c", &["d@e.f".to_string()], b"test");
            assert_eq!(sent.map_err(|e| e.code()), Err(Some(421)), "after {commands} commands");
        }
    }
}

// On Windows the reset drops what the client had not read yet.
#[cfg_attr(windows, ignore = "Windows drops unread data when the peer resets")]
#[test]
fn a_refusal_that_comes_before_the_end_of_the_message_is_read() {
    // Too large for the buffers of the two sockets: the client is still writing when the server closes.
    let message = b"0123456789\r\n".repeat(1_400_000);
    for (last, wanted) in [
        ("552-5.3.4 Too large,\r\n552 5.3.4 the limit is 1 MB\r\n", Some((552, "5.3.4 Too large, 5.3.4 the limit is 1 MB"))),
        ("421 closing\r\n", Some((421, "closing"))),
        // None of these says that the message was refused.
        ("250 accepted\r\n", None),
        ("354 go on\r\n", None),
        ("552 5.3.4 Too", None),
        ("", None),
    ] {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            stream.write_all(b"220 ready\r\n").unwrap();
            for reply in ["250 hello", "250 OK", "250 OK", "354 go ahead"] {
                read_line(&mut stream, &mut Vec::new());
                stream.write_all(format!("{reply}\r\n").as_bytes()).unwrap();
            }
            stream.read_exact(&mut [0u8; 65536]).unwrap();
            stream.write_all(last.as_bytes()).unwrap();
        });
        let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
        let sent = client.send("a@b.c", &["d@e.f".to_string()], &message);
        server.join().unwrap();
        match wanted {
            Some((code, text)) => {
                assert_eq!(sent, Err(SmtpError::Server(code, text.to_string())));
                // The rest of the message is missing, so nothing else may go out on this connection.
                assert!(matches!(client.send("a@b.c", &["d@e.f".to_string()], b"test"), Err(SmtpError::Protocol(_))));
            }
            None => assert!(matches!(sent, Err(SmtpError::Io(_))), "{last:?}: {sent:?}"),
        }
    }
}

#[test]
fn a_quote_in_a_domain_literal_cannot_hide_a_second_address() {
    for value in [
        "jane@[1\"], eve@example.org, x@[\"2]",
        "Jane <jane@[1\"]>, eve@example.org, x <x@[\"2]>",
        "jane@[(], eve@example.org, x@[)]",
        "jane@[[], eve@example.org]",
        "jane@[\\], eve@example.org",
        "J\u{fc}rgen <jane@[1\"], eve@example.org, x@[\"2]>",
        "jane\\\"@example.com, eve@example.org, \\\"x@example.com",
    ] {
        for part in ["From", "To", "Cc"] {
            let mut msg = basic_message();
            match part {
                "From" => msg.from = value.to_string(),
                "To" => msg.to = vec![value.to_string()],
                _ => msg.cc = vec![value.to_string()],
            }
            assert_eq!(msg.build(), Err(MessageError::NotOneAddress(part)), "{value}");
        }
    }
    for value in ["jane@[192.0.2.1]", "Jane <jane@[IPv6:2001:db8::1]>", "[list] <jane@example.com>", "\"[\\\"]\" <jane@example.com>"] {
        let mut msg = basic_message();
        msg.to = vec![value.to_string()];
        assert!(msg.build().is_ok(), "{value}");
    }
}

#[test]
fn addresses_with_injection_characters_are_refused() {
    let (addr, _handle) = fake_server("220 ready", vec!["250 hello"]);
    let port = addr.port();
    let mut client = Client::connect("127.0.0.1", port, Options::default()).unwrap();
    for bad in ["a@b.c\r\nRCPT TO:<evil@x.y>", "a b@c.d", "a<b>@c.d", "a@b.c\n", "a\tb@c.d", "a\u{b}b@c.d", "a\u{7f}b@c.d"] {
        let result = client.send(bad, &["good@example.com".to_string()], b"test");
        assert!(result.is_err(), "address {:?} was not refused", bad);
    }
    for bad in ["bad\r\naddress", "has space", "<angle>"] {
        let result = client.send("good@example.com", &[bad.to_string()], b"test");
        assert!(result.is_err(), "recipient {:?} was not refused", bad);
    }
}

#[test]
fn auth_plain_is_refused_to_a_non_loopback_peer() {
    // Without TLS, AUTH PLAIN crosses the network in clear text, so it is
    // allowed only on loopback or with the explicit opt-in. (What TLS
    // changes about that is in `tests/secure.rs`.)
    let loopback4: std::net::IpAddr = "127.0.0.1".parse().unwrap();
    let loopback6: std::net::IpAddr = "::1".parse().unwrap();
    let remote: std::net::IpAddr = "192.0.2.1".parse().unwrap();
    assert!(crate::smtp::cleartext_auth_allowed(loopback4, false));
    assert!(crate::smtp::cleartext_auth_allowed(loopback6, false));
    assert!(!crate::smtp::cleartext_auth_allowed(remote, false));
    assert!(crate::smtp::cleartext_auth_allowed(remote, true));
}

#[test]
fn auth_plain_works_on_loopback() {
    let (addr, _handle) = fake_server(
        "220 ready",
        vec![
            "250-A hello\r\n250-AUTH PLAIN\r\n250 OK",
            "235 authenticated",
        ],
    );
    let port = addr.port();
    let mut options = Options::default();
    options.auth = Some(("user".to_string(), "pass".to_string()));
    let client = Client::connect("127.0.0.1", port, options);
    assert!(client.is_ok(), "AUTH PLAIN on loopback should work: {:?}", client.err());
}

#[test]
fn a_refused_sign_in_keeps_the_code_and_not_the_servers_words() {
    // base64 of \0user\0pass.
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "500 unknown command: AUTH PLAIN AHVzZXIAcGFzcw=="]);
    let options = Options { auth: Some(("user".into(), "pass".into())), ..Options::default() };
    let error = Client::connect("127.0.0.1", addr.port(), options).err().expect("the server refused");
    assert_eq!(error, crate::smtp::Error::Server(500, "the server refused AUTH PLAIN".to_string()));
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(received.contains("AUTH PLAIN AHVzZXIAcGFzcw=="), "got: {received}");
}

#[test]
fn multiline_replies_are_read_correctly() {
    let (addr, _handle) = fake_server(
        "220-fake.server ESMTP\r\n220-second line\r\n220 third line",
        vec!["250-fake.server greets\r\n250-PIPELINING\r\n250 SIZE 10485760\r\n250 OK"],
    );
    let port = addr.port();
    let client = Client::connect("127.0.0.1", port, Options::default());
    assert!(client.is_ok(), "multiline replies should work: {:?}", client.err());
}

/// A host may have an address that nothing answers on: a machine that is down, an IPv6 route that leads nowhere. It
/// must not use up the time that the others need.
#[test]
fn an_address_that_does_not_answer_leaves_time_for_the_next() {
    let addresses: Vec<SocketAddr> = ["[::1]:1", "127.0.0.1:1", "127.0.0.1:2"].map(|a| a.parse().unwrap()).to_vec();
    // Tries them in an hour, with a `connect` that says at once what it would say in the end. Gives the answer and the
    // minutes that each address got, rounded up.
    let tried = |said: [Result<(), ErrorKind>; 3]| {
        let mut given = Vec::new();
        let answer = first_to_answer(&addresses, Instant::now() + Duration::from_secs(3600), |address, time| {
            let at = given.len();
            assert_eq!(*address, addresses[at]);
            given.push(time.as_secs().div_ceil(60));
            said[at].map(|()| *address).map_err(Into::into)
        });
        (answer, given)
    };
    let (silent, refused) = (Err(ErrorKind::TimedOut), Err(ErrorKind::ConnectionRefused));
    assert_eq!(tried([silent, silent, Ok(())]), (Ok(addresses[2]), vec![20, 30, 60]));
    assert_eq!(tried([Ok(()), silent, silent]), (Ok(addresses[0]), vec![20]));
    // Where none takes the connection, one that did not answer says why, and else the last one.
    let unreachable = Err(ErrorKind::NetworkUnreachable);
    for said in [[silent, refused, unreachable], [refused, silent, refused], [unreachable, refused, silent]] {
        assert_eq!(tried(said).0, Err(SmtpError::Connect(ErrorKind::TimedOut)), "{said:?}");
    }
    assert_eq!(tried([refused, refused, unreachable]).0, Err(SmtpError::Connect(ErrorKind::NetworkUnreachable)));
    // Each gets two seconds at least, and none more than there is.
    let seconds = Duration::from_secs;
    assert_eq!([share(seconds(9), 3), share(seconds(9), 9), share(seconds(1), 9)], [3, 2, 1].map(seconds));
}

/// A name server that does not answer would hold the caller past `timeout`.
#[test]
fn a_lookup_that_does_not_answer_ends_at_the_deadline() {
    let (release, held) = std::sync::mpsc::channel::<()>();
    let (done, answer) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let found = resolve(Instant::now() + Duration::from_millis(50), move || {
            let _ = held.recv();
            Ok(Vec::new())
        });
        done.send(found).unwrap();
    });
    let found = answer.recv_timeout(Duration::from_secs(20));
    drop(release);
    assert_eq!(found.expect("the lookup held the caller"), Err(SmtpError::Timeout));
}

/// What the user of a wrong name reads. (No host can have this one: a part of a name has at most 63 characters. So the
/// lookup fails at once and asks no server.)
#[test]
fn a_host_without_an_address_is_told_as_that() {
    let error = Client::connect(&"a".repeat(64), 25, Options::default()).err().unwrap();
    assert_eq!(error, SmtpError::Connect(ErrorKind::NotFound));
    assert_eq!(error.to_string(), "cannot connect: no address was found for the host");
}

/// Nobody would look at the open files of a program that says that the host has no address.
#[test]
fn a_lookup_that_failed_for_another_reason_is_told_as_that() {
    let told = |code| unresolved(std::io::Error::from_raw_os_error(code));
    assert_eq!(told(24), SmtpError::Connect(std::io::Error::from_raw_os_error(24).kind())); // too many open files
    assert!(!told(24).to_string().contains("address"), "{}", told(24));
    // "uncategorized error" is what std calls one that it has no kind for.
    assert!(told(9999).to_string().ends_with("perhaps too many open files"), "{}", told(9999));
    // Windows has codes for a name without an address.
    assert_eq!([11001, 11004].map(told), [SmtpError::Connect(ErrorKind::NotFound), SmtpError::Connect(ErrorKind::NotFound)]);
}

#[test]
fn a_reply_to_auth_other_than_235_is_not_a_sign_in() {
    // 334 asks for more, 250 is not an answer to AUTH: neither is "authenticated".
    for reply in ["334 send more", "250 fine"] {
        let (addr, _handle) = fake_server("220 ready", vec!["250 hello", reply]);
        let mut options = Options::default();
        options.auth = Some(("user".to_string(), "pass".to_string()));
        let client = Client::connect("127.0.0.1", addr.port(), options);
        assert!(matches!(client, Err(SmtpError::Protocol(_))), "{reply} was taken for a sign-in");
    }
}

#[test]
fn a_connection_whose_reply_was_not_understood_is_not_used_again() {
    // The reply to MAIL FROM is a line over 512 bytes: the client stops reading in the middle of it. What is
    // left of the line would be read as the answer to the next command, so the next send must not go out.
    let long: &'static str = format!("250 {}", "x".repeat(600)).leak();
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", long]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let to = ["bob@example.com".to_string()];
    assert!(matches!(client.send("alice@example.com", &to, b"one"), Err(SmtpError::Protocol(_))));
    let later = client.send("alice@example.com", &to, b"two");
    let not_understood = "an earlier `send` left the connection unusable; connect again";
    assert_eq!(later, Err(SmtpError::Protocol(not_understood)));
    drop(client);
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert_eq!(received.matches("MAIL FROM").count(), 1, "{received}");
}

#[test]
fn a_header_over_the_line_limit_is_folded_not_refused() {
    // 120 recipients are about 3,000 bytes of To, and a subject of 2,000 non-ASCII characters is as long as
    // that in encoded words: both are legal when folded, and unfold to the same value.
    let to: Vec<String> = (0..120).map(|i| format!("user{i:04}@example.com")).collect();
    let message = Message {
        from: "a@example.com".into(),
        to: to.clone(),
        subject: "é".repeat(2000),
        date: "Mon, 01 Jan 2024 12:00:00 +0000".into(),
        text: Some("hi".into()),
        ..Default::default()
    };
    let bytes = message.build().unwrap();
    let text = String::from_utf8(bytes).unwrap();
    assert!(text.split("\r\n").all(|line| line.len() <= 998), "a line over 998 bytes");
    let head = text.split("\r\n\r\n").next().unwrap().replace("\r\n ", " ");
    let line = head.split("\r\n").find(|l| l.starts_with("To: ")).unwrap();
    assert_eq!(line, format!("To: {}", to.join(", ")));
    // Folded lines never start a line with anything but a space.
    assert!(text.contains("\r\n user0"));
    // A stretch with no space in it cannot be folded and stays refused.
    let unfoldable = Message { subject: "s".repeat(2000), ..message };
    assert_eq!(unfoldable.build(), Err(MessageError::LineTooLong));
}

#[test]
fn an_address_value_that_adds_or_swallows_a_recipient_is_refused() {
    for value in [
        "a@example.com, b@example.com",
        "Doe, Jane <jane@example.com>",
        "a@example.com; b@example.com",
        "\"Jane <jane@example.com>",
        "jane@example.com (at work",
        "\"Jane\\\" <jane@example.com>",
        "team: jane@example.com",
        "Jane <jane@example.com",
        "J\u{fc}rgen <a@example.com,b@example.com>",
        "Jane <jane@example.com> <eve@example.org>",
        "J\u{fc}rgen <j@example.com> <eve@example.org>",
        // An encoded-word would hide the first address in the name of the second.
        "Jane <jane@example.com>, J\u{fc}rgen <j@example.com>",
        "jane@example.com, J\u{fc}rgen <j@example.com>",
        "J\u{fc}rgen; jane@example.com <j@example.com>",
        "jane@example.com J\u{fc}rgen <j@example.com>",
        // Spaces around the `@` are an old way to write an address.
        "jane @ example.com, J\u{fc}rgen <j@example.com>",
        "Jane <jane @ example.com> J\u{fc}rgen <j@example.com>",
        // The same behind a comment or a quote that is left open.
        "Jane (home <jane@example.com>, J\u{fc}rgen <j@example.com>",
        "jane@example.com (work, J\u{fc}rgen <j@example.com>",
        "(\") \"Jane <jane@example.com>, J\u{fc}rgen <j@example.com>",
        // Two addresses with only a space between them.
        "Jane <jane@example.com> eve@example.org",
        "Jane <jane@example.com> \"eve\"@example.org",
        "Jane <jane@example.com <eve@example.org>",
        "jane@example.com Eve <eve@example.org>",
        "jane@example.com eve@example.org",
    ] {
        for part in ["From", "To", "Cc"] {
            let mut msg = basic_message();
            match part {
                "From" => msg.from = value.to_string(),
                "To" => msg.to = vec![value.to_string()],
                _ => msg.cc = vec![value.to_string()],
            }
            assert_eq!(msg.build(), Err(MessageError::NotOneAddress(part)), "{value}");
        }
    }
    for value in [
        "\"Doe, Jane\" <jane@example.com>",
        "M\u{fc}ller, Jan <jan@example.com>",
        "\"M\u{fc}ller, <jan@example.org>\" <jan@example.com>",
        "M\u{fc}ller (jan@example.org, <work>) <jan@example.com>",
        "J\u{fc}rgen @ Work <j@example.com>",
        "J\u{fc}rgen @work <j@example.com>",
        "Jane @ Work <jane@example.com>",
        "\"jane@example.com\" <jane@example.com>",
        "\"j\u{fc}rgen@work\" <j@example.com>",
        "Jane <jane@example.com> (home, not work)",
        "\"a \\\" , b\" <jane@example.com>",
        "jane@[IPv6:2001:db8::1]",
        "undisclosed-recipients:;",
    ] {
        let mut msg = basic_message();
        msg.to = vec![value.to_string(), "next@example.com".to_string()];
        let text = String::from_utf8(msg.build().unwrap_or_else(|e| panic!("{value}: {e:?}"))).unwrap();
        // (a long header is folded)
        assert!(text.replace("\r\n ", " ").contains(", next@example.com\r\n"), "{text}");
    }
}


#[test]
fn bare_reply_codes_are_accepted() {
    // RFC 5321 section 4.2: the client acts on the code alone and must
    // accept a reply with no text after the code.
    let (addr, handle) = fake_server("220", vec!["250", "250", "250", "354", "250", "221"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap();
    client.quit().unwrap();
    handle.join().unwrap();
}

#[test]
fn a_code_with_only_a_trailing_space_or_ending_a_multiline_reply_is_accepted() {
    for reply in ["250 ", "250-fake.server\r\n250"] {
        let (addr, _handle) = fake_server("220 ready", vec![reply]);
        let result = Client::connect("127.0.0.1", addr.port(), Options::default());
        assert!(result.is_ok(), "{reply:?}: {:?}", result.err());
    }
}

#[test]
fn a_bare_server_error_keeps_its_code_and_resets_the_transaction() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "250 sender ok", "550"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let error = client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap_err();
    assert_eq!(error, crate::smtp::Error::Server(550, String::new()));
    client.quit().unwrap();
    let received = String::from_utf8_lossy(&handle.join().unwrap()).to_string();
    assert!(received.contains("RSET\r\n"), "got: {received}");
}

#[test]
fn a_server_error_with_non_utf8_text_keeps_its_code() {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let handle = std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        stream.write_all(b"220 ready\r\n").unwrap();
        let mut received = Vec::new();
        let _ = read_line(&mut stream, &mut received); // EHLO
        stream.write_all(b"250 ok\r\n").unwrap();
        let _ = read_line(&mut stream, &mut received); // MAIL FROM
        stream.write_all(b"550-caf\xE9\r\n550 not \xFC allowed\r\n").unwrap();
    });
    let mut client = Client::connect("127.0.0.1", address.port(), Options::default()).unwrap();
    let error = client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap_err();
    assert_eq!(error, crate::smtp::Error::Server(550, "caf\u{fffd} not \u{fffd} allowed".to_string()));
    handle.join().unwrap();
}

#[test]
fn a_connection_whose_reset_is_refused_is_not_used_again() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "250 sender ok", "550 no such user", "421 closing"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    assert_eq!(client.send("a@b.c", &["d@e.f".to_string()], b"x"), Err(SmtpError::Server(550, "no such user".to_string())));
    assert!(matches!(client.send("a@b.c", &["d@e.f".to_string()], b"x"), Err(SmtpError::Protocol(_))));
    drop(client);
    let received = String::from_utf8(handle.join().unwrap()).unwrap();
    assert_eq!(received.matches("MAIL FROM").count(), 1, "{received}");
}

#[test]
fn a_refusal_of_several_lines_keeps_them_all_up_to_a_limit() {
    let refused = |reply: String| {
        let (addr, _handle) = fake_server("220 ready", vec!["250-hello\r\n250 SIZE 1000", "250 sender ok", reply.leak()]);
        let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
        let error = client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap_err();
        // The whole reply was read: the next answer is the one to the next command.
        client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap();
        error
    };
    let error = refused("550-5.7.1 This message looks\r\n550-\r\n550-5.7.1 like spam. See\r\n550 5.7.1 https://example.test/help".to_string());
    assert_eq!(error, SmtpError::Server(550, "5.7.1 This message looks 5.7.1 like spam. See 5.7.1 https://example.test/help".to_string()));
    // 100 lines of 100 bytes: 41 of them, with the spaces between, are the first to reach 4096.
    let line = "x".repeat(100);
    let error = refused(format!("{}550 the end", format!("550-{line}\r\n").repeat(100)));
    assert_eq!(error, SmtpError::Server(550, vec![line; 41].join(" ")));
    // One byte short of the limit there is room for another line, and at the limit there is not.
    let lines = |last: usize| [vec!["x".repeat(500); 8], vec!["x".repeat(last)]].concat();
    for (last, more) in [(87, true), (88, false)] {
        let error = refused(format!("550-{}\r\n550 the end", lines(last).join("\r\n550-")));
        let kept = lines(last).join(" ");
        assert_eq!(kept.len(), if more { 4095 } else { 4096 });
        assert_eq!(error, SmtpError::Server(550, if more { kept + " the end" } else { kept }));
    }
}

#[test]
fn a_multiline_reply_cannot_change_codes() {
    for reply in ["550-no mailbox\r\n250 ok", "250-hi\r\n450-try again\r\n250 ok"] {
        let (addr, _handle) = fake_server("220 ready", vec![reply]);
        let result = Client::connect("127.0.0.1", addr.port(), Options::default());
        assert!(matches!(result, Err(SmtpError::Protocol(_))), "{reply:?}");
    }
    // Postfix's postscreen can begin a greeting and end it with a refusal.
    let (addr, _handle) = fake_server("220-hi\r\n521 no", vec![]);
    let result = Client::connect("127.0.0.1", addr.port(), Options::default());
    assert!(matches!(&result, Err(SmtpError::Server(521, text)) if text == "no"));
}

#[test]
fn malformed_reply_lines_are_protocol_errors() {
    for bad in ["25", "2500", "250x"] {
        let (addr, _handle) = fake_server("220 ready", vec![bad]);
        let result = Client::connect("127.0.0.1", addr.port(), Options::default());
        assert!(matches!(result, Err(crate::smtp::Error::Protocol(_))), "{bad}: {:?}", result.err());
    }
}

#[test]
fn only_a_2xx_completes_a_step() {
    // RFC 5321 section 4.2.1: a 3xx waits for more, and SMTP has no 1xx.
    let steps: [(&str, &[&'static str]); 6] = [
        ("greeting", &[]),
        ("EHLO", &["220 ready"]),
        ("AUTH PLAIN", &["220 ready", "250 hello"]),
        ("MAIL FROM", &["220 ready", "250 hello", "235 signed in"]),
        ("RCPT TO", &["220 ready", "250 hello", "235 signed in", "250 sender ok"]),
        ("message", &["220 ready", "250 hello", "235 signed in", "250 sender ok", "250 recipient ok", "354 go"]),
    ];
    for (step, before) in steps {
        for reply in ["199 wait", "300 more", "334 more", "354 more"] {
            let mut replies = before.to_vec();
            replies.push(reply);
            let greeting = replies.remove(0);
            let (addr, _handle) = fake_server(greeting, replies);
            let options = Options { auth: Some(("user".into(), "secret".into())), ..Options::default() };
            let connected = Client::connect("127.0.0.1", addr.port(), options);
            assert_eq!(connected.is_err(), matches!(step, "greeting" | "EHLO" | "AUTH PLAIN"), "{step}: {reply}");
            let result = connected.and_then(|mut client| client.send("a@b.c", &["d@e.f".to_string()], b"x"));
            assert!(matches!(result, Err(crate::smtp::Error::Protocol(_))), "{step}: {reply}: {result:?}");
        }
    }
}

#[test]
fn a_251_for_a_recipient_is_accepted() {
    let (addr, _handle) = fake_server("220 ready", vec!["250 hello", "250 sender ok", "251 will forward"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    client.send("a@b.c", &["d@e.f".to_string()], b"x").unwrap();
}

#[test]
fn a_quoted_display_name_is_encoded_without_its_syntax() {
    let cases = [
        (
            "\"M\u{fc}ller, J\u{f6}rg\" <j@example.com>",
            "From: =?UTF-8?B?TcO8bGxlciwgSsO2cmc=?= <j@example.com>\r\n",
        ),
        (
            "\"J\u{f6}rg \\\"The Boss\\\" \\\\ M\u{fc}ller\" <j@example.com>",
            "From: =?UTF-8?B?SsO2cmcgIlRoZSBCb3NzIiBcIE3DvGxsZXI=?= <j@example.com>\r\n",
        ),
        (
            "\"J\u{f6}rg\" M\u{fc}ller <j@example.com>",
            "From: =?UTF-8?B?SsO2cmcgTcO8bGxlcg==?= <j@example.com>\r\n",
        ),
        (
            "\"Alice\" <alice@example.com>",
            "From: \"Alice\" <alice@example.com>\r\n",
        ),
        (
            "AC\\DC \"J\u{f6}rg\" <j@example.com>",
            "From: =?UTF-8?B?QUNcREMgSsO2cmc=?= <j@example.com>\r\n",
        ),
    ];
    for (from, expected) in cases {
        let mut msg = basic_message();
        msg.from = from.to_string();
        let text = String::from_utf8(msg.build().unwrap()).unwrap();
        assert!(text.contains(expected), "got: {text}");
    }

    let mut msg = basic_message();
    msg.to = vec![
        "\"M\u{fc}ller, J\u{f6}rg\" <j@example.com>".to_string(),
        "J\u{f6}rg <jorg@example.com>".to_string(),
    ];
    let text = String::from_utf8(msg.build().unwrap()).unwrap();
    let expected = "To: =?UTF-8?B?TcO8bGxlciwgSsO2cmc=?= <j@example.com>, =?UTF-8?B?SsO2cmc=?=\r\n <jorg@example.com>\r\n";
    assert!(text.contains(expected), "got: {text}");
}

/// A reply that no command asked for would be read as the answer to the next one: here a refused recipient could
/// look like a message that was taken.
#[test]
fn a_reply_that_nobody_asked_for_stops_the_message() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "250 sender ok\r\n250 stray"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let send = client.send("a@b.c", &["d@e.f".to_string()], b"hi\r\n");
    assert!(matches!(send, Err(SmtpError::Protocol(_))), "{send:?}");
    drop(client);
    let received = String::from_utf8(handle.join().unwrap()).unwrap();
    assert!(!received.contains("RCPT"), "{received}");

    // After the 354 it would be taken for the answer to the message.
    let (addr, handle) = fake_server("220 ready", vec!["250 hello", "250 ok", "250 ok", "354 go\r\n250 early"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let send = client.send("a@b.c", &["d@e.f".to_string()], b"hi\r\n");
    assert!(matches!(send, Err(SmtpError::Protocol(_))), "{send:?}");
    drop(client);
    let received = String::from_utf8(handle.join().unwrap()).unwrap();
    assert!(!received.contains("hi"), "{received}");
}

#[test]
fn quit_after_a_reply_that_nobody_asked_for_says_nothing() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello\r\n421 going down", "221 bye"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    assert!(client.send("a@b.c", &["d@e.f".to_string()], b"hi\r\n").is_err());
    let quit = client.quit();
    assert!(matches!(quit, Err(SmtpError::Protocol(_))), "{quit:?}");
    let received = String::from_utf8(handle.join().unwrap()).unwrap();
    assert!(!received.contains("QUIT"), "{received}");
}

/// A server may close the channel at any time, and says so with 421: that stays the answer, and nothing more is
/// sent.
#[test]
fn a_421_that_waits_is_told_as_that() {
    let (addr, handle) = fake_server("220 ready", vec!["250 hello\r\n421 going down"]);
    let mut client = Client::connect("127.0.0.1", addr.port(), Options::default()).unwrap();
    let send = client.send("a@b.c", &["d@e.f".to_string()], b"hi\r\n");
    assert_eq!(send.unwrap_err().code(), Some(421));
    assert!(matches!(client.send("a@b.c", &["d@e.f".to_string()], b"hi\r\n"), Err(SmtpError::Protocol(_))));
    drop(client);
    let received = String::from_utf8(handle.join().unwrap()).unwrap();
    assert!(!received.contains("MAIL") && !received.contains("RSET"), "{received}");
}

#[test]
fn an_error_goes_through_question_mark() {
    fn through<E: std::error::Error + 'static>(error: E) -> Result<(), Box<dyn std::error::Error>> {
        Err::<(), E>(error)?;
        Ok(())
    }
    fn text<E: std::error::Error + 'static>(error: E) -> String {
        through(error).unwrap_err().to_string()
    }
    assert_eq!(text(crate::MessageError::Empty("subject")), "subject is empty");
}
