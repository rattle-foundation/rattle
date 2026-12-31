// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use std::fs;
use std::io::{ErrorKind, Write};
use std::path::{Path, PathBuf};

use crate::links::{Links, Place};
use crate::page;
use crate::run;
use crate::search;
use crate::source::{self, Item, Module};

/// A new folder that only this user can look into. One that is there already, which may be anyone's, is
/// never used or emptied: the next name is tried.
fn folder(name: &str) -> PathBuf {
    #[cfg_attr(not(unix), allow(unused_mut))]
    let mut new = fs::DirBuilder::new();
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut new, 0o700);
    let dir = (0..)
        .map(|number| std::env::temp_dir().join(format!("docs-{}-{name}-{number}", std::process::id())))
        .find(|dir| match new.create(dir) {
            Ok(()) => true,
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => false,
            Err(error) => panic!("{}: {error}", dir.display()),
        })
        .unwrap();
    dir
}

fn names(items: &[Item]) -> Vec<String> {
    items.iter().map(|i| format!("{} {}", i.kind, i.name)).collect()
}

const SAMPLE: &str = r#"//! The crate.
//!
//! Second paragraph.

use std::fmt;

/// Adds.
///
/// Two lines.
#[inline]

pub fn add(a: u8, b: u8) -> u8 {
    /// Not an item: inside a function.
    pub fn inner() {}
    a + b
}

/// A long one.
pub fn long<T>(
    first: [u8; 2],
    second: T,
) -> T
where
    T: Copy,
{
    second
}

//// A plain comment, not a doc.
pub(crate) fn hidden() {}
fn private() {}

/// The limit.
//// Not part of it.
pub const LIMIT: [u8; 2] = [1, 2];

/// A point.
pub struct Point {
    pub x: u8,
}

impl Point {
    /// Makes one.
    pub fn new() -> Self { Point { x: 0 } }
    fn helper() {}
}

impl fmt::Display for Point {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result { Ok(()) }
}

pub mod child;
mod secret;
"#;

#[test]
fn public_items_are_listed_with_their_docs_and_declarations() {
    let module = source::parse(SAMPLE);
    assert_eq!(module.doc, "The crate.\n\nSecond paragraph.");
    assert_eq!(module.mods, ["child"]);
    assert_eq!(names(&module.items), ["fn add", "fn long", "const LIMIT", "struct Point", "fn Point::new", "mod child"]);
    let add = &module.items[0];
    assert_eq!(add.doc, "Adds.\n\nTwo lines.");
    assert_eq!(add.signature, "pub fn add(a: u8, b: u8) -> u8");
    assert_eq!(module.items[1].signature, "pub fn long<T>(\n    first: [u8; 2],\n    second: T,\n) -> T\nwhere\n    T: Copy,");
    assert_eq!(module.items[2].doc, "The limit.");
    assert_eq!(module.items[2].signature, "pub const LIMIT: [u8; 2]");
    assert_eq!(module.items[3].signature, "pub struct Point");
    assert_eq!(module.items[4].doc, "Makes one.");
    assert_eq!(module.items[4].signature, "pub fn new() -> Self");
    assert_eq!(module.items[5].doc, "");
}

#[test]
fn an_attribute_may_take_several_lines_or_share_one_with_its_item() {
    let text = r##"/// Over several lines.
#[derive(
    Clone,
    /// Inside.
    Debug,
)]
pub struct Wide;

/// On one line.
#[inline] #[must_use = "a ] in a string"] pub fn near(a: [u8; 2]) -> u8 { a[0] }

/// Not for the next one.
#[cfg(test)] use std::fmt;
pub fn bare() {}

#[cfg_attr(any(), custom(cr#"a" ] pub mod absent; "b"#))]
pub fn last() {}
"##;
    let module = source::parse(text);
    assert_eq!(names(&module.items), ["struct Wide", "fn near", "fn bare", "fn last"]);
    assert_eq!(module.items[0].doc, "Over several lines.");
    assert_eq!(module.items[1].doc, "On one line.");
    assert_eq!(module.items[1].signature, "pub fn near(a: [u8; 2]) -> u8");
    assert_eq!(module.items[2].doc, "");
}

#[test]
fn braces_in_comments_strings_and_chars_are_not_code() {
    let text = r##"pub fn tricky() {
    let a = "}{ \" }";
    let b = '}';
    let c = '\'';
    let d = r#"} " }"#;
    let e = br"}\";
    let g = cr#"} " }"#;
    /* } /* } */ } */
    // }
    let f: &'static str = "x";
    pub fn nested() {}
}

pub fn after() {}

pub fn multi() {
    let s = "line one }
line two }";
    pub fn still_inside() {}
}

pub fn last() {}
"##;
    let module = source::parse(text);
    assert_eq!(names(&module.items), ["fn tricky", "fn after", "fn multi", "fn last"]);
}

#[test]
fn the_header_of_an_impl_may_take_several_lines() {
    let text = r#"impl<T> Shelf<T>
where
    T: Clone, // { not a body
{
    /// Takes one.
    pub fn take(&self) {}
}

impl<
    F: Fn(u8) -> bool,
> Filter<F> {
    pub fn keep(&self) {}
}

impl<T> From<T> for Shelf<T>
where
    T: Clone,
{
    fn from(_: T) -> Self { Shelf }
}

impl self::Thing
{
    pub fn make() {}
}

impl r#type {
    pub fn new() {}
}

impl Empty {}

pub fn after() {}
"#;
    let module = source::parse(text);
    assert_eq!(names(&module.items), ["fn Shelf::take", "fn Filter::keep", "fn Thing::make", "fn type::new", "fn after"]);
    assert_eq!(module.items[0].doc, "Takes one.");
}

#[test]
fn every_word_from_the_source_is_escaped() {
    let doc = "Uses `Vec<u8>` & <b>bold</b>.\n\n- one `a`\n  more\n- two\n\n```\nlet x = \"<script>\";\n```\nA ` lone tick.";
    let html = page::doc_html(doc, &Place { links: &Links::default(), module: &[], owner: None });
    assert_eq!(
        html,
        "<p>Uses <code>Vec&lt;u8&gt;</code> &amp; &lt;b&gt;bold&lt;/b&gt;.</p>\n<ul>\n<li>one <code>a</code> more</li>\n<li>two</li>\n</ul>\n\
<pre><code>let x = &quot;&lt;script&gt;&quot;;</code></pre>\n<p>A ` lone tick.</p>\n"
    );
    let module = source::parse("/// <img onerror=x>\npub fn f<T: Into<u8>>(x: T) {}\n");
    let text = page::render("k", &[], &module, &Links::default());
    assert!(text.contains("&lt;img onerror=x&gt;") && text.contains("pub fn f&lt;T: Into&lt;u8&gt;&gt;(x: T)"), "{text}");
    assert!(!text.contains("<img") && !text.contains("<T"), "{text}");
}

#[test]
fn each_public_module_gets_a_page_linked_from_its_parent() {
    let dir = folder("crate").join("my-crate");
    fs::create_dir_all(dir.join("src/a")).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\npub mod a;\nmod hidden;\npub mod inline {\n    pub fn g() {}\n}\n").unwrap();
    fs::write(dir.join("src/a.rs"), "//! A.\npub mod b;\n/// F.\npub fn f() {}\n").unwrap();
    fs::write(dir.join("src/a/b.rs"), "//! B.\n").unwrap();
    let out = dir.join("doc");
    let pages = run::generate(&dir, &out).unwrap();
    assert_eq!(pages, ["index.html", "my_crate.a.html", "my_crate.a.b.html", "search-index.js", "search.js"]);
    let mut written: Vec<String> = fs::read_dir(&out).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).collect();
    written.sort();
    assert_eq!(written, ["index.html", "my_crate.a.b.html", "my_crate.a.html", "search-index.js", "search.js"]);
    let index = fs::read_to_string(out.join("index.html")).unwrap();
    assert!(index.contains("<a href=\"my_crate.a.html\">a</a>") && !index.contains("hidden"), "{index}");
    let a = fs::read_to_string(out.join("my_crate.a.html")).unwrap();
    assert!(a.contains("<a href=\"my_crate.a.b.html\">b</a>") && a.contains("<section id=\"fn.f\">") && a.contains("<p>F.</p>"), "{a}");
    assert!(fs::read_to_string(out.join("my_crate.a.b.html")).unwrap().contains("<p>B.</p>"));
}

#[test]
fn the_name_of_an_item_is_none_of_the_words_before_it() {
    let text = r##"pub const unsafe fn both() {}
pub const extern "C" fn c() {}
pub async unsafe fn waits() {}
pub const FN: u8 = 1;
pub static mut COUNT: u32 = 0;
pub static PLAIN: u32 = 0;
pub fn r#type() {}
pub mod r#match;
"##;
    let module = source::parse(text);
    let all = ["fn both", "fn c", "fn waits", "const FN", "static COUNT", "static PLAIN", "fn type", "mod match"];
    assert_eq!(names(&module.items), all);
    assert_eq!(module.items[4].signature, "pub static mut COUNT: u32");
}

#[test]
fn a_missing_module_file_stops_the_run_before_any_page() {
    let dir = folder("broken").join("k");
    fs::create_dir_all(dir.join("src/both")).unwrap();
    fs::write(dir.join("src/lib.rs"), "pub mod gone;\n").unwrap();
    let out = dir.join("doc");
    let error = run::generate(&dir, &out).unwrap_err();
    assert!(error.contains("module gone"), "{error}");
    assert!(!out.exists());
    fs::write(dir.join("src/lib.rs"), "pub mod both;\n").unwrap();
    fs::write(dir.join("src/both.rs"), "").unwrap();
    fs::write(dir.join("src/both/mod.rs"), "").unwrap();
    assert!(run::generate(&dir, &out).unwrap_err().contains("both"));
    assert!(!out.exists());
    fs::remove_file(dir.join("src/both.rs")).unwrap();
    assert!(run::generate(&dir, &dir.join("src/doc")).unwrap_err().contains("inside the crate's src"));
    assert!(!dir.join("src/doc").exists());
    assert_eq!(run::generate(&dir, &out).unwrap(), ["index.html", "k.both.html", "search-index.js", "search.js"]);
}

/// A link at `link` that leads to the folder `to`: on Windows a junction, which needs no right.
fn link(to: &Path, link: &Path) {
    #[cfg(unix)]
    std::os::unix::fs::symlink(to, link).unwrap();
    // (`mklink` reads a `/` as the start of a switch: the names are written with `\` alone)
    #[cfg(windows)]
    assert!(std::process::Command::new("cmd").args(["/c", "mklink", "/J"]).args([link, to].map(|p| p.components().collect::<std::path::PathBuf>())).output().unwrap().status.success());
}

#[test]
fn nothing_is_written_through_a_link_that_came_with_the_crate() {
    let dir = folder("links").join("krate");
    let mine = dir.with_file_name("mine");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::create_dir(&mine).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    link(&mine, &dir.join("doc"));
    for out in [dir.join("doc"), dir.join("doc/api")] {
        let error = run::generate(&dir, &out).unwrap_err();
        assert!(error.contains("is a link"), "{error}");
        assert_eq!(fs::read_dir(&mine).unwrap().count(), 0);
    }
    // A folder that you name elsewhere is your own choice, a link or not.
    link(&mine, &dir.with_file_name("elsewhere"));
    run::generate(&dir, &dir.with_file_name("elsewhere")).unwrap();
    assert!(mine.join("index.html").is_file());
}

#[test]
fn a_name_in_other_capitals_is_the_same_folder_where_the_disk_takes_it_so() {
    let dir = folder("capitals").join("krate");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::create_dir(dir.join("doc")).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    run::generate(&dir, &dir.join("DOC")).unwrap();
    assert!(dir.join("DOC/index.html").is_file());
    if dir.join("SRC").exists() {
        let krate = dir.with_file_name("KRATE");
        run::generate(&krate, &krate.join("Doc")).unwrap();
        run::generate(&krate, &krate.join("new")).unwrap();
        let error = run::generate(&dir, &krate.join("SRC/pages")).unwrap_err();
        assert!(error.contains("inside the crate's src"), "{error}");
    }
    // On any disk: a crate that was asked for by one name, and is there by the other.
    let place = run::real(&dir).unwrap();
    let krate = run::Base { way: place.with_file_name("KRATE"), place: place.clone() };
    let out = dir.with_file_name("KRATE").join("linked");
    assert_eq!(run::resolve(&krate, &out).unwrap(), place.join("linked"));
    link(&folder("capitals-mine"), &dir.join("linked"));
    let error = run::resolve(&krate, &out).unwrap_err();
    assert!(error.to_string().contains("is a link"), "{error}");
}

/// Puts a link to the folder `to` in the place of `way`, as another writer can while the pages are made, and
/// moves what is there to `aside`. False if the system does not move it.
fn swap(way: &Path, to: &Path) -> bool {
    let free = !way.exists() || fs::rename(way, way.with_file_name("aside")).is_ok();
    if free {
        link(to, way);
    }
    free
}

#[test]
fn a_link_put_on_the_way_after_the_look_is_refused() {
    // The output folder and one above it, there already and not yet, and an output folder elsewhere.
    for (out, linked, there) in [
        ("krate/doc", "krate/doc", true),
        ("krate/doc", "krate/doc", false),
        ("krate/site/doc", "krate/site", true),
        ("krate/site/doc", "krate/site", false),
        ("krate/site/new/doc", "krate/site", false),
        ("out", "out", true),
    ] {
        let parent = folder("late-link");
        let mine = parent.join("mine");
        fs::create_dir_all(mine.join("doc")).unwrap();
        fs::create_dir_all(parent.join("krate/src")).unwrap();
        fs::write(parent.join("krate/src/lib.rs"), "//! Root.\n").unwrap();
        if there {
            fs::create_dir_all(parent.join(out)).unwrap();
        }
        let krate = run::Base::find(&parent.join("krate")).unwrap();
        let to = run::resolve(&krate, &parent.join(out)).unwrap();
        assert!(swap(&parent.join(linked), &mine));
        let written = run::generate_into(&krate.place, &to);
        let in_mine = fs::read_dir(&mine).unwrap().count() - 1 + fs::read_dir(mine.join("doc")).unwrap().count();
        assert_eq!(in_mine, 0, "{out} was made where the link at {linked} leads (there before: {there})");
        let error = written.unwrap_err();
        assert!(error.contains("nothing is written there"), "{error}");
    }
    // Between the two halves of the look: what was no link has become one.
    let (dir, mine) = (folder("late-part"), folder("late-part-mine"));
    let place = run::real(&dir).unwrap();
    assert_eq!(run::follow(&place.join("doc"), true).unwrap(), place.join("doc"));
    link(&mine, &dir.join("doc"));
    assert!(run::follow(&place.join("doc"), true).is_err());
    assert_eq!(run::follow(&place.join("doc"), false).unwrap(), run::real(&mine).unwrap());
    // Windows alone lets one to a folder beside it through.
    fs::create_dir(dir.join("src")).unwrap();
    link(&dir.join("src"), &dir.join("site"));
    assert_eq!(run::follow(&place.join("site"), true).is_err(), cfg!(unix));
    // The crate's own folder: what was found before the look is a link by now. The second is one that was moved
    // while the system was asked for its place.
    fs::create_dir(dir.join("krate")).unwrap();
    let krate = run::Base::find(&dir.join("krate")).unwrap();
    assert!(swap(&dir.join("krate"), &mine));
    assert_eq!(run::Base::of(krate.way.clone()).is_err(), cfg!(unix));
    let moved = run::Base { way: krate.way.clone(), place: place.join("aside") };
    for krate in [krate, moved] {
        let error = run::resolve(&krate, &dir.join("krate/doc")).unwrap_err();
        assert!(error.to_string().contains("is a link"), "{error}");
    }
}

#[test]
fn a_run_looks_at_each_place_once_by_construction() {
    // No test can be sure to meet the moment between two calls, so this one counts them.
    for (start, calls) in [
        // To look again would follow a link that has been put there since.
        ("pub fn generate(", &[("Base::find(", 1), ("resolve(", 1), ("real(", 0), ("canonicalize(", 0)][..]),
        // What was no link in the crate has to be none still when it is followed.
        ("fn look(", &[("follow(", 1), ("follow(&at, inside)", 1)]),
        // The way is found without the open folder, whose name can be a new one by then.
        ("impl Base {", &[("Base::of(fs::canonicalize(dir)?)", 1)]),
    ] {
        let lines = include_str!("run.rs").lines().skip_while(|line| !line.starts_with(start)).take_while(|line| *line != "}");
        let body = lines.collect::<Vec<_>>().join("\n");
        for (call, times) in calls {
            assert_eq!(body.matches(call).count(), *times, "{call} in {body}");
        }
    }
}

#[test]
fn a_link_in_the_folder_that_you_are_in_is_refused() {
    // The child is this same test, run again in that folder, as all tests of a process are in one.
    const NAME: &str = "tests::a_link_in_the_folder_that_you_are_in_is_refused";
    if let Some(krate) = std::env::var_os("DOCS_TEST_CRATE") {
        let error = run::generate(Path::new(&krate), Path::new("doc")).unwrap_err();
        assert!(error.contains("is a link"), "{error}");
        // No name at all is an error too, and not this folder.
        assert!(run::generate(Path::new(&krate), Path::new("")).is_err());
        return;
    }
    let dir = folder("here");
    for name in ["krate/src", "site", "mine"] {
        fs::create_dir_all(dir.join(name)).unwrap();
    }
    fs::write(dir.join("krate/src/lib.rs"), "//! Root.\n").unwrap();
    link(&dir.join("mine"), &dir.join("site/doc"));
    let child = std::process::Command::new(std::env::current_exe().unwrap())
        .args([NAME, "--exact", "--nocapture"])
        .current_dir(dir.join("site"))
        .env("DOCS_TEST_CRATE", dir.join("krate"))
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&child.stdout);
    assert!(child.status.success() && said.contains("1 passed"), "{said}{}", String::from_utf8_lossy(&child.stderr));
    assert_eq!(fs::read_dir(dir.join("mine")).unwrap().count(), 0);
}

#[cfg(target_os = "linux")]
#[test]
fn what_is_made_in_a_held_folder_lands_there_or_nowhere() {
    let dir = folder("held");
    let mine = dir.join("mine");
    fs::create_dir_all(mine.join("doc")).unwrap();
    fs::create_dir_all(dir.join("site/doc")).unwrap();
    let to = dir.canonicalize().unwrap().join("site").join("doc");
    let held = run::Folder::hold(&to).unwrap();
    assert!(swap(&dir.join("site"), &mine));
    let error = run::write(&held, "index.html", "page").unwrap_err();
    assert!(dir.join("aside/doc/index.html").is_file());
    assert!(error.to_string().contains("they went along"), "{error}");
    // A folder that is made in it now is not where it was to be.
    assert!(held.make("deep".as_ref(), &to.join("deep")).is_err());
    assert_eq!(fs::read_dir(mine.join("doc")).unwrap().count(), 0);
}

/// Elsewhere no folder is held, and the new file is what is relied on.
#[cfg(not(target_os = "linux"))]
#[test]
fn a_new_file_that_a_link_leads_elsewhere_is_refused() {
    let dir = folder("new-file");
    let mine = dir.join("mine");
    fs::create_dir_all(mine.join("doc")).unwrap();
    fs::create_dir_all(dir.join("site/doc")).unwrap();
    let to = dir.canonicalize().unwrap().join("site").join("doc");
    let looked_at = run::Folder::hold(&to).unwrap();
    // Windows moves no folder above a file that is open.
    #[cfg(windows)]
    {
        let _open = run::new_file(&to.join("open")).unwrap();
        assert!(!swap(&dir.join("site"), &mine));
    }
    assert!(swap(&dir.join("site"), &mine));
    assert!(run::write(&looked_at, "index.html", "page").is_err());
    assert_eq!(fs::read_dir(mine.join("doc")).unwrap().count(), 0);
}

#[test]
fn a_page_that_cannot_take_its_place_leaves_nothing_beside_it() {
    let dir = folder("no-place").join("krate");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    fs::create_dir_all(dir.join("doc/index.html/full")).unwrap();
    assert!(run::generate(&dir, &dir.join("doc")).is_err());
    assert_eq!(fs::read_dir(dir.join("doc")).unwrap().count(), 1);
}

#[test]
fn an_output_folder_is_made_with_those_above_it() {
    let dir = folder("deep").join("krate");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    let out = dir.join("new/site/doc");
    run::generate(&dir, &out).unwrap();
    assert!(out.join("index.html").is_file());
    // One that may be written but not read is enough.
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&out, fs::Permissions::from_mode(0o300)).unwrap();
        let pages = run::generate(&dir, &out);
        fs::set_permissions(&out, fs::Permissions::from_mode(0o700)).unwrap();
        pages.unwrap();
    }
    // A file in its place is no folder.
    let error = run::generate(&dir, &out.join("index.html")).unwrap_err();
    assert!(!error.contains("leads to"), "{error}");
}

#[cfg(target_os = "linux")]
#[test]
fn a_folder_that_was_deleted_has_no_place() {
    use std::os::fd::AsRawFd;
    let dir = folder("deleted");
    let held = fs::File::open(&dir).unwrap();
    let way = Path::new("/proc/self/fd").join(held.as_raw_fd().to_string());
    assert!(run::real(&way).unwrap().is_dir());
    fs::remove_dir(&dir).unwrap();
    // Linux says `NAME (deleted)`, which is no name of anything.
    assert!(run::real(&way).is_err());
}

#[cfg(target_os = "linux")]
#[test]
fn a_folder_whose_place_cannot_be_read_is_refused_and_the_error_names_proc() {
    let error = run::check(&folder("no-proc").join("self/fd/3"), Path::new("/")).unwrap_err();
    assert!(error.kind() != std::io::ErrorKind::NotFound && error.to_string().contains("only /proc says"), "{error}");
}

#[cfg(unix)]
#[test]
fn a_link_with_the_name_of_a_page_is_replaced_and_never_followed() {
    let dir = folder("link-names").join("krate");
    let (out, mine) = (dir.join("doc"), dir.with_file_name("mine"));
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::create_dir(&out).unwrap();
    fs::write(&mine, "mine").unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    for name in ["index.html".to_string(), "index.html.partial".into(), format!("index.html.{}-0.partial", std::process::id())] {
        link(&mine, &out.join(name));
    }
    run::generate(&dir, &out).unwrap();
    assert_eq!(fs::read_to_string(&mine).unwrap(), "mine");
    assert!(fs::symlink_metadata(out.join("index.html")).unwrap().is_file());
}

fn path(text: &str) -> Vec<String> {
    text.split("::").filter(|w| !w.is_empty()).map(|w| w.to_string()).collect()
}

/// A crate with `a` and `a::b`, and two items named `twin`.
fn modules() -> Vec<(Vec<String>, Module)> {
    let root = "//! Root.\npub mod a;\npub struct Top {}\nimpl Top {\n    /// Makes \"one\".\n    pub fn new() -> Self { Top {} }\n}\n";
    let a = "//! A.\npub mod b;\npub fn twin() {}\npub mod twin {}\npub struct Top {}\n#[cfg(unix)]\npub fn both() {}\n#[cfg(windows)]\npub fn both() {}\npub fn deeper() {}\n";
    let b = "//! B.\n/// First\n/// line. </script>\n///\n/// Second.\npub const DEEP: u8 = 1;\n";
    [("", root), ("a", a), ("a::b", b)].into_iter().map(|(at, text)| (path(at), source::parse(text))).collect()
}

#[test]
fn a_path_is_read_from_the_module_of_its_comment() {
    let links = Links::new("k", &modules());
    let href = |module: &str, owner: Option<&str>, text: &str| -> String {
        let module = path(module);
        let place = Place { links: &links, module: &module, owner };
        place.href(text).unwrap_or("none").to_string()
    };
    for (module, text, want) in [
        ("", "Top", "index.html#struct.Top"),
        ("a", "Top", "k.a.html#struct.Top"),
        ("a", "super::Top", "index.html#struct.Top"),
        ("a::b", "super::super::Top::new", "index.html#fn.Top.new"),
        ("a::b", "crate::Top::new()", "index.html#fn.Top.new"),
        ("a::b", "self::DEEP", "k.a.b.html#const.DEEP"),
        ("", "a::b", "k.a.b.html"),
        ("a", "b::DEEP", "k.a.b.html#const.DEEP"),
        ("a", "crate", "index.html"),
        ("a::b", "super", "k.a.html"),
        ("a", "both", "k.a.html#fn.both"),
        // Two items: only a word for the kind chooses one.
        ("a", "twin", "none"),
        ("a", "twin()", "k.a.html#fn.twin"),
        ("a", "mod@twin", "k.a.html#mod.twin"),
        ("a", "fn@twin", "k.a.html#fn.twin"),
        ("a", "struct@twin", "none"),
        ("a", "odd@twin", "none"),
        // Nothing of that name from there, or no path at all.
        ("", "DEEP", "none"),
        ("a::b", "Top", "none"),
        ("", "super::Top", "none"),
        ("", "Self::new", "none"),
        ("", "a::", "none"),
        ("", "", "none"),
        ("", "0", "none"),
        ("", "Top Top", "none"),
    ] {
        assert_eq!(href(module, None, text), want, "{text} from {module:?}");
    }
    assert_eq!(href("", Some("Top"), "Self::new"), "index.html#fn.Top.new");
    assert_eq!(href("", Some("Top"), "Self"), "index.html#struct.Top");
}

#[test]
fn links_in_doc_text_lead_to_items_and_web_addresses_only() {
    let links = Links::new("k", &modules());
    let place = Place { links: &links, module: &[], owner: Some("Top") };
    let html = |text: &str| -> String {
        let html = page::doc_html(text, &place);
        html.strip_prefix("<p>").and_then(|h| h.strip_suffix("</p>\n")).unwrap_or(&html).to_string()
    };
    for (text, want) in [
        ("See [`Top`].", "See <a href=\"index.html#struct.Top\"><code>Top</code></a>."),
        ("[Self::new]", "<a href=\"index.html#fn.Top.new\">Self::new</a>"),
        ("[`struct@Top`]", "<a href=\"index.html#struct.Top\"><code>Top</code></a>"),
        ("[a <b> `c`](a::b)", "<a href=\"k.a.b.html\">a &lt;b&gt; <code>c</code></a>"),
        ("[the\ntype][Top]", "<a href=\"index.html#struct.Top\">the\ntype</a>"),
        ("[x](https://a.b/c_(d)?e=\"&f)", "<a href=\"https://a.b/c_(d)?e=&quot;&amp;f\">x</a>"),
        ("[x](http://a.b)", "<a href=\"http://a.b\">x</a>"),
        // These stay as they are written.
        ("[x](javascript:alert(1))", "[x](javascript:alert(1))"),
        ("[x](https://a.b c)", "[x](https://a.b c)"),
        ("[`Gone`] and [0, 1]", "[<code>Gone</code>] and [0, 1]"),
        ("`[Top]`", "<code>[Top]</code>"),
        ("v[[Top]", "v[<a href=\"index.html#struct.Top\">Top</a>"),
        ("[Top", "[Top"),
        ("[Top](", "[Top]("),
    ] {
        assert_eq!(html(text), want, "{text}");
    }
    assert_eq!(html("- [Top]\n- b"), "<ul>\n<li><a href=\"index.html#struct.Top\">Top</a></li>\n<li>b</li>\n</ul>\n");
    assert_eq!(html("```\n[Top]\n```"), "<pre><code>[Top]</code></pre>\n");
}

#[test]
fn the_search_list_has_every_module_and_item_with_its_place() {
    let list = search::index("k", &modules());
    let want = [
        "const docsIndex = [",
        r#"["crate","k","index.html","Root."],"#,
        r#"["struct","k::Top","index.html#struct.Top",""],"#,
        r#"["fn","k::Top::new","index.html#fn.Top.new","Makes \"one\"."],"#,
        r#"["mod","k::a","k.a.html","A."],"#,
        r#"["fn","k::a::twin","k.a.html#fn.twin",""],"#,
        r#"["mod","k::a::twin","k.a.html#mod.twin",""],"#,
        r#"["struct","k::a::Top","k.a.html#struct.Top",""],"#,
        r#"["fn","k::a::both","k.a.html#fn.both",""],"#,
        r#"["fn","k::a::deeper","k.a.html#fn.deeper",""],"#,
        r#"["mod","k::a::b","k.a.b.html","B."],"#,
        r#"["const","k::a::b::DEEP","k.a.b.html#const.DEEP","First line. \u003c/script>"],"#,
        "];",
    ];
    assert_eq!(list.lines().collect::<Vec<_>>(), want);
    let long = source::parse(&format!("//! {}\\ é\n", "é".repeat(search::MAX_SUMMARY)));
    let line = search::index("k", &[(Vec::new(), long)]);
    assert!(line.contains(&format!("\"{}…\"", "é".repeat(search::MAX_SUMMARY - 1))), "{line}");
    let slash = source::parse("//! a\\b\n");
    assert!(search::index("k", &[(Vec::new(), slash)]).contains(r#""a\\b""#));
}

/// Runs the search script and the list in Node. Every runner of CI has
/// Node, so there it has to be found; elsewhere the test says that it ran
/// nothing.
#[test]
fn a_search_finds_names_the_best_match_first() {
    let queries = ["top", "TOP new", "a::top", "deep", "ee", "k", "b", "gone", " : "];
    let program = format!(
        "{}{}for (const q of {:?}) console.log(docsFind(docsIndex, q).map((e) => e[1]).join(\" \"));\n",
        search::index("k", &modules()),
        search::SCRIPT,
        queries
    );
    let dir = folder("search");
    fs::write(dir.join("search.js"), program).unwrap();
    let node = std::env::var("NODE").unwrap_or_else(|_| "node".to_string());
    let run = match std::process::Command::new(node).arg(dir.join("search.js")).output() {
        Ok(run) => run,
        Err(e) if std::env::var_os("CI").is_none() => {
            eprintln!("not run: node: {e}");
            return;
        }
        Err(e) => panic!("node: {e}"),
    };
    assert!(run.status.success(), "{}", String::from_utf8_lossy(&run.stderr));
    let found = String::from_utf8(run.stdout).unwrap();
    let want = [
        // The name itself, the shorter path first, and then a path with it.
        "k::Top k::a::Top k::Top::new",
        "k::Top::new",
        "k::a::Top",
        "k::a::b::DEEP k::a::deeper",
        "k::a::deeper k::a::b::DEEP",
        "k k::a k::Top k::a::b k::a::Top k::a::both k::a::twin k::a::twin k::Top::new k::a::deeper k::a::b::DEEP",
        "k::a::b k::a::both k::a::b::DEEP",
        "",
        "",
    ];
    assert_eq!(found.lines().collect::<Vec<_>>(), want);
}

#[test]
fn a_text_of_a_million_open_brackets_is_not_read_a_million_times() {
    // Each `[` looked for its `]` to the end of the text: 200,000 of them took minutes.
    let (sender, receiver) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let links = Links::new("k", &modules());
        let place = Place { links: &links, module: &[], owner: None };
        let text = format!("{} and [`Top`]", "[".repeat(200_000));
        let html = page::doc_html(&text, &place);
        let _ = sender.send(html);
    });
    let html = receiver.recv_timeout(std::time::Duration::from_secs(20)).expect("it went on for twenty seconds");
    assert!(html.ends_with("and <a href=\"index.html#struct.Top\"><code>Top</code></a></p>\n"), "{}", &html[html.len() - 100..]);
}

#[test]
fn a_raw_string_with_very_many_marks_is_read_at_once() {
    let text = format!("const A: &str = r{}\"{};\n", "#".repeat(200_000), "\"".repeat(200_000));
    let (sender, receiver) = std::sync::mpsc::channel();
    std::thread::spawn(move || sender.send(source::parse(&text).items.len()));
    assert!(receiver.recv_timeout(std::time::Duration::from_secs(20)).is_ok());
}

#[test]
fn a_way_with_dot_dot_is_judged_by_where_it_leads() {
    let dir = folder("dot-dot").join("krate");
    let mine = dir.with_file_name("mine");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::create_dir(&mine).unwrap();
    fs::write(dir.join("src/lib.rs"), "//! Root.\n").unwrap();
    link(&mine, &dir.join("doc"));
    let around = dir.with_file_name("new").join("..").join("krate");
    let error = run::generate(&dir, &around.join("doc")).unwrap_err();
    assert!(error.contains("is a link"), "{error}");
    let error = run::generate(&dir, &dir.join("new/../src/pages")).unwrap_err();
    assert!(error.contains("inside the crate's src"), "{error}");
    assert_eq!(fs::read_dir(&mine).unwrap().count(), 0);
    assert!(!dir.join("src/pages").exists());
}

#[cfg(unix)]
#[test]
fn an_argument_that_is_not_utf_8_is_an_error_that_shows_it() {
    use std::{ffi::OsString, os::unix::ffi::OsStringExt};
    let words = |last: &[u8]| run::words(["krate".into(), OsString::from_vec(last.to_vec())].into_iter());
    assert_eq!(words("café".as_bytes()).unwrap(), ["krate", "café"]);
    assert_eq!(words(b"caf\xe9").unwrap_err(), "caf\u{fffd}: this argument is not UTF-8");
}

#[test]
fn a_module_that_is_declared_twice_is_read_once() {
    let dir = folder("twice");
    fs::create_dir_all(dir.join("src")).unwrap();
    fs::write(dir.join("src/lib.rs"), "pub mod a;\n".repeat(500)).unwrap();
    fs::write(dir.join("src/a.rs"), "//! A.\n").unwrap();
    assert_eq!(run::read_crate(&dir).unwrap().len(), 2);
}

#[test]
fn a_folder_that_is_there_is_left_alone() {
    let first = folder("taken");
    std::fs::write(first.join("theirs"), "x").unwrap();
    let second = folder("taken");
    assert_ne!(first, second);
    assert!(first.join("theirs").is_file() && !second.join("theirs").exists());
    std::fs::remove_dir_all(&first).unwrap();
    std::fs::remove_dir_all(&second).unwrap();
}

/// A reader that goes, or a disk that is full, once it has `left` more bytes. With `late` it only says so at the flush.
struct Ends {
    left: usize,
    late: bool,
    kind: ErrorKind,
}

impl Write for Ends {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        let taken = bytes.len().min(self.left);
        self.left -= taken;
        if taken > 0 || self.late { Ok(if self.late { bytes.len() } else { taken }) } else { Err(self.kind.into()) }
    }

    fn flush(&mut self) -> std::io::Result<()> {
        if self.late { Err(self.kind.into()) } else { Ok(()) }
    }
}

#[test]
fn only_a_reader_that_has_gone_is_no_error() {
    let mut out = Vec::new();
    run::print("two\nlines\n", &mut out).unwrap();
    assert_eq!(out, b"two\nlines\n");
    for left in 0..10 {
        for late in [false, true] {
            assert_eq!(run::print("two\nlines\n", &mut Ends { left, late, kind: ErrorKind::BrokenPipe }), Ok(()), "gone after {left} bytes");
            let full = run::print("two\nlines\n", &mut Ends { left, late, kind: ErrorKind::StorageFull }).unwrap_err();
            assert!(full.starts_with("can't write to standard output: "), "full after {left} bytes: {full}");
        }
    }
}

// The program itself, with nobody at the other end of what it writes. Rattle's std can't start a program.
#[test]
#[cfg(all(unix, panic = "unwind"))]
fn the_program_ends_well_when_its_readers_have_gone() {
    use std::process::Command;
    let here = std::path::Path::new(file!()).parent().unwrap();
    let library = std::env::current_exe().unwrap().with_file_name("libdocs.rlib");
    let work = folder("gone");
    let program = work.join("docs");
    let built = Command::new("rustc")
        .args(["--edition", "2024", "--crate-name", "docs", "-o"])
        .arg(&program)
        .arg("--extern")
        .arg(format!("docs={}", library.display()))
        .arg(here.join("main.rs"))
        .output()
        .unwrap();
    assert!(built.status.success(), "{}", String::from_utf8_lossy(&built.stderr));
    fs::create_dir(work.join("src")).unwrap();
    fs::write(work.join("src/lib.rs"), "//! A.\npub fn ok() {}\n").unwrap();
    for (words, status) in [(&["--help"][..], 0), (&[".", "out"], 0), (&["gone"], 1), (&[], 2)] {
        let gone = || std::io::pipe().unwrap().1;
        let ended = Command::new(&program).args(words).current_dir(&work).stdout(gone()).stderr(gone()).status().unwrap();
        assert_eq!(ended.code(), Some(status), "{words:?}");
    }
    assert!(work.join("out/index.html").exists());
    fs::remove_dir_all(&work).unwrap();
}

/// HTML: the five characters that end a text or a quoted attribute value are written as references, and an
/// ampersand that is there already is written again.
#[test]
fn every_character_that_ends_text_or_a_quoted_attribute_is_escaped() {
    assert_eq!(page::escape("<a href=\"x\" title='y'>&amp;"), "&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;amp;");
    assert_eq!(page::escape("plain \u{e9}"), "plain \u{e9}");
    assert_eq!(page::escape(""), "");
}

/// The Rust Reference, "Module Source Filenames": the modules of `mod.rs`, as of `lib.rs`, lie beside it.
#[test]
fn a_module_of_mod_rs_lies_beside_it_and_one_of_another_file_in_its_folder() {
    let dir = folder("module-file");
    fs::create_dir_all(dir.join("a/c")).unwrap();
    for file in ["a/b.rs", "a/c/b.rs"] {
        fs::write(dir.join(file), "").unwrap();
    }
    assert_eq!(run::module_file(&dir.join("a/mod.rs"), "b"), Ok(dir.join("a/b.rs")));
    assert_eq!(run::module_file(&dir.join("a/c.rs"), "b"), Ok(dir.join("a/c/b.rs")));
    assert!(run::module_file(&dir.join("a/c.rs"), "d").is_err());
}
