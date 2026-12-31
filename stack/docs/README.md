# docs

The `docs` command writes API pages from a crate's doc comments, as rustdoc does for Rust. It reads the text only, so it works on a
crate that does not compile yet.

## A first set of pages

Write the API pages of a crate, here `uuid`. With `cargo rattle` installed, build the command in the source:

```sh
git clone https://github.com/rattle-foundation/rattle
cd rattle/stack/docs
cargo rattle build --release
```

```sh
./target/release/docs ../uuid out
```

It prints:

```text
out/index.html
out/search-index.js
out/search.js
```

Open `out/index.html` in a browser.

## More

```
docs stack/http              # writes doc/index.html and one page per module
docs stack/http site/api     # or to a folder you name
```

- It starts at `src/lib.rs` (or `src/main.rs`) and follows each `pub mod
  NAME;` to `NAME.rs` or `NAME/mod.rs`. A private module gets no page.
- A file's `//!` lines are its module's text. Each public item at the top
  of a file (fn, struct, enum, trait, const, static, type, mod), and each
  `pub fn` of an inherent `impl`, is listed with its `///` lines and its
  declaration.
- Doc text keeps paragraphs, `- ` lists, fenced code, `code` spans and
  links. Everything else is shown as text: a doc comment can't put markup
  or a script on the page.
- `` [`Request`] ``, `[the parser](crate::parse)` and
  `[a maker][Self::new]` link to an item of the crate. The path is read
  from the module that the comment is in, as rustdoc reads it: `crate`,
  `self`, `super` and `Self` work, and `f()`, `fn@f` or `mod@f` chooses
  between two items of one name. A path that names nothing, or two things,
  stays text.
- `[text](https://...)` and `http://` are links. No other scheme is.
  A label of more than 300 characters, or an address of more than 1,000, is no link and stays text: a
  text of a million `[` is read in one pass.
- Every page has a search box (press `/`). It finds the modules and items
  whose path has every word you type, the best name first. It works on
  pages opened as files. `search-index.js` is the list and `search.js` the
  script; without scripts the pages have no box and are otherwise the same.
- A `pub mod` with no file stops the run before any page is written, and so does a link on the way to the
  output folder, inside the crate or the folder you are in (if that is `/`, any link on the way): the pages
  would go where it leads.
- On Linux a link that takes the place of a folder on that way while the pages are written is not followed
  either, and the run fails if the output folder is moved away meanwhile. That needs `/proc`: without it no
  page is written, and the error says so. On any other system such a link is found too, but not one that is
  put there at the very moment when a finished page gets its name, and an empty folder or a file that ends in
  `.partial` can stay where it leads.
- Two places are refused with nothing wrong. A new output folder with an accent in its name, on a Mac's older
  disks (HFS+), which spell it in their own way: the error shows both spellings, and once the folder is there a
  second run works. And a drive of Windows that does not say where a folder really is, as some RAM disks and
  network drives: the error says so.

Not read yet: `#[path]`, `/** */` comments, `pub use`, and fields and
variants on their own. So a path to a private item, a variant, a name from
`use` or another crate is no link yet, and neither is `[text]: address`.

Build and test: `stack/test.sh docs`. One test runs the search script in
Node; without Node it is left out, except in CI. `docs/test.py` tries the
pages in Chrome. Negative controls: `stack/controls.py docs`.
