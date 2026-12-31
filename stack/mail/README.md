# mail

Sending e-mail in plain Rust: a message builder (RFC 5322, with MIME per RFC 2045-2047 and RFC 2231) and a blocking SMTP client (RFC 5321), over TLS 1.3 with the server's certificate checked. It uses the stack's own `crypto`, `tls` and `x509`, and no other crates.

| Module | What it does |
|---|---|
| `message` | `Message`, `Attachment`, `build()`: writes the bytes of a message — `From`, `To`, `Cc`, `Subject`, `Date`, `Message-ID`, plain text and HTML as `multipart/alternative`, attachments as base64 in `multipart/mixed` |
| `encoding` | `base64` (RFC 4648), `quoted_printable` (RFC 2045 §6.7), `encoded_word` (RFC 2047), `extended_value` (RFC 2231) |
| `smtp` | `Client`, `Options`: a blocking SMTP conversation — `EHLO`, `MAIL FROM`, `RCPT TO`, `DATA` with dot-stuffing, `QUIT`, multiline replies, deadlines |
| `secure` | `Tls`, `TlsMode`: TLS from the first byte or by `STARTTLS`, and the rules for getting there |

## A first message

You need an SMTP server. To try it without sending anything, run Mailpit: `docker run -d -p 127.0.0.1:1025:1025 -p 127.0.0.1:8025:8025 axllent/mailpit`, and read the mail at http://127.0.0.1:8025. With `cargo rattle` installed, take the source of `mail`, make a program beside it, and add the crate from there:

```sh
git clone https://github.com/rattle-foundation/rattle
cargo rattle new hello
cd hello
cargo rattle add --path ../rattle/stack/mail
```

Replace all of `src/main.rt` with this. `#[unconfined]` says that a function may do input and output:

```rust
use mail::{Client, Message, Options};

#[unconfined]
fn main() {
    let message = Message {
        from: "alice@example.com".to_string(),
        to: vec!["bob@example.com".to_string()],
        cc: vec![],
        subject: "Hello".to_string(),
        date: "Tue, 29 Dec 2026 12:00:00 +0000".to_string(),
        message_id: None,
        text: Some("Hello, Bob!".to_string()),
        html: None,
        attachments: vec![],
    };
    let Ok(bytes) = message.build() else { return println!("the message was refused") };
    let Ok(mut client) = Client::connect("127.0.0.1", 1025, Options::default()) else { return println!("no server") };
    match client.send("alice@example.com", &["bob@example.com".to_string()], &bytes) {
        Ok(_) => println!("sent"),
        Err(error) => println!("not sent: {error}"),
    }
    let _ = client.quit();
}
```

```sh
cargo rattle run
cargo rattle prove  # x86_64 Linux only: proves that it has no undefined behavior; it may still panic
```

`run` prints this, after its own lines:

```text
sent
```

No TLS and no password here: that is right for a test server on this machine only. For a real server see [TLS](#tls).

## TLS

**TLS is on only when you ask for it**, with `Options::tls`. Without it everything crosses the network readable.

| Setting | How TLS begins | Usual port |
|---|---|---|
| `Tls::implicit(roots)` | With the first byte (RFC 8314) | 465 |
| `Tls::starttls(roots)` | After `EHLO`, with the command `STARTTLS` (RFC 3207) | 587, or 25 between servers |

The mode has to fit the port: the client does not guess, and does not try the other one.

- **The certificate is always checked.** Its chain must lead to one of the roots you give, it must be valid now, and it must be for the host given to `Client::connect`, or for `Tls::server_name` when that is set. There is no default set of roots (the system's store is not read) and no setting that skips a check. An empty `Roots` trusts nothing.
- **Never back to plain text.** A server that does not list `STARTTLS`, or refuses it, is `Error::NoTls`. A handshake that fails is `Error::Tls`. In each case only `EHLO` and `STARTTLS` have gone out in plain text: no password, no address, no message.
- **What came before the handshake counts for nothing after it.** `EHLO` is sent again inside TLS. Of the first answer, only whether it lists `STARTTLS` is used, and replies are read one byte at a time, so no buffer can carry one over.
- **Bytes after the `220` that answers `STARTTLS` are never read as SMTP.** Someone on the path could add replies there, to be read later as if the server had sent them encrypted (the class of CVE-2011-0411). Bytes that are there already when the `220` has been read are `Error::Protocol`, and no handshake starts. Bytes that come later are read as TLS, which they are not, so the handshake fails with `Error::Tls`.
- An end of the connection without TLS's `close_notify` is an error: `Error::Tls(Truncated)` in the handshake, and after it the same `Error::Io` as without TLS.
- TLS 1.3 only, with ChaCha20-Poly1305 or AES-128-GCM. A server that has only TLS 1.2 or only AES-256-GCM cannot be reached.

**A refusal before `STARTTLS` is not final.** A 4xx or 5xx in place of the greeting or to the first `EHLO` comes before the server has proved who it is, so anybody on the path can have sent it. It is `Error::RefusedBeforeTls` with the code and without the text, and `Error::code()` gives `None` for it. Don't give up a message because of it, not even after a 5xx.

## When a password is sent

`AUTH PLAIN` sends the password itself (base64 does not encrypt). It goes out only when one of these holds, and otherwise connecting fails with `Error::AuthNotAllowed`:

- the connection is **inside TLS**, with the certificate checked, or
- the peer address is **loopback** (`127.0.0.0/8` or `::1`), or
- the caller sets `Options::allow_cleartext_auth = true`. Only do this on a network you trust.

With `Options::tls` set, the last two change nothing: the password goes inside TLS or not at all.

## Injection prevention

- **Header injection**: a header value containing a control character other than a tab (CR, LF and NUL among them) is refused by `Message::build()`. It is never folded into a new header. An attachment's `filename` and `content_type` are checked the same way; `"` and `\` in a filename are escaped for the quoted-string, or percent-encoded with the rest of a non-ASCII name (RFC 2231).
- **Command injection**: an SMTP address containing a control character, a space or an angle bracket is refused by `Client::send()`. It is never sent as part of a command.

## Limits

- No line of a built message exceeds **998 bytes** (RFC 5322 §2.1.1). A header that cannot be folded within this limit is refused with `MessageError::LineTooLong`.
- Quoted-printable lines wrap at **76 characters** with a soft break.
- Base64 attachment lines wrap at **76 characters** (RFC 2045 §6.8).
- Encoded-words are at most **75 characters** (RFC 2047); longer text is split into several encoded-words, and a header that has one is folded at its spaces to lines of at most **76 characters**.
- SMTP reply lines are at most **512 bytes**.
- No command is sent ahead of a reply, so a reply that is waiting when the client is about to send was not asked for: it is `Error::Protocol` (a waiting `421`, with which a server may close at any time, is `Error::Server`), nothing more is sent and the client is not used again.
- The text of an `Error::Server` is that of the lines of the refusal, joined by a space (after `AUTH PLAIN` it is our own). No further line is added once it has **4096 bytes**.

## Example

```rust
use mail::{Client, Message, Options, Roots, Tls};

let msg = Message {
    from: "alice@example.com".to_string(),
    to: vec!["bob@example.com".to_string()],
    cc: vec![],
    subject: "Hello".to_string(),
    date: "Mon, 01 Jan 2024 12:00:00 +0000".to_string(),
    message_id: None,
    text: Some("Hello, Bob!".to_string()),
    html: Some("<p>Hello, Bob!</p>".to_string()),
    attachments: vec![],
};
let bytes = msg.build()?;

let mut roots = Roots::new();
roots.add_der(&std::fs::read("root.der")?)?; // the CA that signed the server's certificate

let mut options = Options::default();
options.timeout = std::time::Duration::from_secs(30);
options.tls = Some(Tls::starttls(std::sync::Arc::new(roots)));
options.auth = Some(("alice".to_string(), password));
let mut client = Client::connect("smtp.example.com", 587, options)?;
client.send("alice@example.com", &["bob@example.com".to_string()], &bytes)?;
// The server has taken the message. An error of quit() does not change that.
if let Err(error) = client.quit() {
    eprintln!("sent, but the connection did not end in order: {error}");
}
```

## When `send` fails

`Error::Connect`, `Error::Server` and `Error::BadRequest` say that the server has not taken the message. After any other error (`Timeout`, `Io`, `Tls`, `Protocol`) nobody can tell: when the connection is cut or the time runs out after the end of the message was sent, the server may have taken it, and only its answer is missing. **Sending again can then deliver the message twice.** Set `Message::message_id` yourself and keep it for the second try, so that the copies can be told to be the same message.

After an `Error::Server` the transaction is reset and the client can send again. When the reset fails, and after `Timeout`, `Io`, `Tls` or `Protocol`, each later `send` is an `Error::Protocol`: connect again.

A server that closes with a `421` can reset the connection when the client goes on sending; on Windows the reason can then be lost even though it had arrived, so that you get `Error::Io` instead of `Error::Server` and cannot tell whether the server took the message.

## What it does not do

- **Client certificates**, and `STARTTLS` "if the server has it": with `Options::tls` it is TLS or an error.
- **Reading the clock** for a message: the `Date` header is given by the caller. (The clock is read for the validity of a certificate.) With [`datetime`](../datetime/README.md), for a time in UTC: `datetime::pattern::format(time, "%a, %d %b %Y %H:%M:%S +0000")`. Write the `+0000` yourself: `%z` gives `Z` for UTC, which a mail date may not say.
- **Message-ID**: when `message_id` is `None`, one is made from the time, the process id and a counter, with the domain of `From`. Set your own if you must find the message again.
- **MIME boundary randomness**: boundaries are deterministic (`=_mail_alt_boundary_=`, `=_mail_mixed_boundary_=`) with underscores appended if they appear in the content. They are unique within the message but predictable across messages.
- **Address parsing**: `From`, `To`, `Cc` are passed through as given (after injection checks and encoded-word encoding; in `Name <addr>` only the display name is encoded, a quoted one without its quotes and escapes, and a non-ASCII addr-spec is refused — RFC 2047 section 5 forbids an encoded-word in an addr-spec). Each value has to be one address: a second address (with brackets or without), any text but a comment after the brackets, an unquoted comma (except in a non-ASCII name without an `@`, where it goes into the encoded-word), or a quote, comment, group or bracket left open, is refused, because it would add or swallow a recipient (write `"Doe, Jane" <jane@example.com>`, and quote a name that is itself an address). An `@` in a name with a space beside it, as in `Jane @ Work`, is read as text. Beyond that the caller is responsible for valid address syntax.
- **Text that looks encoded**: a subject with `=?` in it is written as an encoded-word, and such a file name as an extended parameter, so that a reader shows what was given. In an address it is header syntax and written as given: readers decode a `=?...?=` in a name, some even inside quotes.
- **Attachment content types**: `content_type` is written as given (after the injection checks), even when it is not ASCII. The caller is responsible for valid syntax.
- **SMTP extensions** beyond `STARTTLS` and `AUTH PLAIN`: no `8BITMIME`, `SIZE`, `PIPELINING`, etc. The client sends `EHLO` and looks for `STARTTLS` alone in the reply. `AUTH PLAIN` is sent whether or not the server lists it.

## Tests

`stack/test.sh mail`. They check the RFC 4648 base64 test vectors, base64 and quoted-printable wrapping, encoded-word limits and escaping, the message builder (required headers, MIME structure, injection refusal including attachment fields, line limits, boundary collisions), and the SMTP client against a fake server thread (full conversation, dot-stuffing, the DATA terminator, server error codes, address refusal, multiline replies, the AUTH PLAIN loopback rule).

For TLS the fake server speaks TLS 1.3 with `tls::ServerConnection` and certificates that the tests make. In both modes they check a whole message, a wrong name, an unknown root, no roots, a forged and an expired certificate, a server that answers the handshake in plain text, the clean end of `quit`, and when a password may be sent. For `STARTTLS` they check a server that does not list it, one that refuses it, a refusal before it, bytes after the `220`, that a refused `EHLO` inside TLS is not made good by the one from before, and a server that sends a byte now and then. `stack/controls.py mail` plants a bug in each of these guards and requires that its test fails.
