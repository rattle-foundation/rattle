# Notes with accounts

A small web app to read from top to bottom: sign up, sign in, sign out, and notes that only their owner sees. It keeps
accounts and notes in [`db`](../../../db), sends its forms through the CSRF check of [`middleware`](../../../middleware),
serves a stylesheet with [`files`](../../../files), and stops on Ctrl+C or SIGTERM after the requests that run are done.
Everything that guards an account comes from `stack/`: the password hashes, the session ids, the escaping of HTML.

For more (a JSON API, rate limits, HTTPS, sessions that live through a restart), see [`notes`](../../../notes).

## Start it

In this folder, with [`cargo rattle`](../../../cargo-rattle) on your path:

```console
$ cargo rattle run
```

Then open http://127.0.0.1:8080. The app writes `notes.db` in this folder, and it finds `static/` from there, so start it
here.

## Test it and prove it

```console
$ cargo rattle test
$ cargo rattle prove
```

`test` sends requests through `server::answer`, with no socket. The tests in `src/tests.rs` check that an account can't
read another's note, that a wrong password and an unknown name get the same answer, that a form posted from another site
is refused, that a name is taken once, that signing out ends the session, and that typed text stays text.

`prove`, on x86_64 Linux, shows that no run of this app's code, or of the crates it uses, has undefined behavior, under
the assumptions in [the threat model](../../../../rattle/docs/THREAT_MODEL.md). It does not show that the app does what
it says: that a note is its owner's alone is tested, not proved. It may still panic. The contracts of `crypto`, `http`
and `json` are not checked, since the app does not have what they are about.

## Before real use

This is not ready for production, and nor is all of what it uses:
[what we would use it for today](../../../../docs/production.md#would-we-use-it). On top of that, this app

- speaks HTTP, so a password crosses the network as it is. Put TLS in front of it or use [`https`](../../../https), then
  set `SECURE_COOKIE` to `true`;
- does not limit how often someone may try a password;
- keeps sessions in memory, so a restart signs everybody out.
