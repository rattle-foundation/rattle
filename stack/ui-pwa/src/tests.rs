// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use super::*;

/// A fresh empty folder under the system's temporary folder.
fn folder(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("ui-pwa-{}-{name}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

fn files(list: &[(&str, &str)]) -> Vec<(String, Vec<u8>)> {
    list.iter().map(|(p, b)| ((*p).to_owned(), b.as_bytes().to_vec())).collect()
}

#[test]
fn the_manifest_names_the_app_and_leaves_out_what_is_unset() {
    let manifest = Manifest::new("Notes");
    assert_eq!(
        manifest.to_json(),
        r#"{"name":"Notes","start_url":"./","scope":"./","display":"standalone"}"#
    );
}

#[test]
fn the_manifest_carries_colors_icons_and_escapes_text() {
    let mut manifest = Manifest::new("Say \"hi\"");
    manifest.short_name = Some("Hi".into());
    manifest.display = Display::MinimalUi;
    manifest.theme_color = Some("#123456".into());
    manifest.background_color = Some("#ffffff".into());
    manifest.icons.push(Icon { src: "icon.png".into(), sizes: "192x192".into(), kind: "image/png".into() });
    let text = manifest.to_json();
    let value = json::decode(&text).unwrap();
    assert_eq!(value.get("name").and_then(Value::as_str), Some("Say \"hi\""));
    assert_eq!(value.get("short_name").and_then(Value::as_str), Some("Hi"));
    assert_eq!(value.get("display").and_then(Value::as_str), Some("minimal-ui"));
    assert_eq!(value.get("theme_color").and_then(Value::as_str), Some("#123456"));
    assert_eq!(value.get("background_color").and_then(Value::as_str), Some("#ffffff"));
    assert!(text.contains(r#""icons":[{"src":"icon.png","sizes":"192x192","type":"image/png"}]"#), "{text}");
}

#[test]
fn the_version_is_stable_and_changes_with_any_byte_or_name() {
    let a = files(&[("index.html", "<p>1</p>"), ("app.js", "x")]);
    assert_eq!(version(&a), version(&a.clone()));
    assert_eq!(version(&a).len(), 16);
    assert_ne!(version(&a), version(&files(&[("index.html", "<p>2</p>"), ("app.js", "x")])));
    assert_ne!(version(&a), version(&files(&[("index.html", "<p>1</p>"), ("app2.js", "x")])));
}

#[test]
fn the_version_tells_apart_files_that_concatenate_alike() {
    // Without the lengths both would hash "ab" + "c".
    let one = files(&[("a", "bc")]);
    let two = files(&[("ab", "c")]);
    assert_ne!(version(&one), version(&two));
    let three = files(&[("a", "b"), ("c", "")]);
    let four = files(&[("a", "bc"), ("", "")]);
    assert_ne!(version(&three), version(&four));
    // Without the bytes' length, one file's bytes could hold the next file.
    let mut held = b"b".to_vec();
    held.extend_from_slice(&1u64.to_le_bytes());
    held.extend_from_slice(b"c");
    let split = vec![("a".to_owned(), b"b".to_vec()), ("c".to_owned(), Vec::new())];
    assert_ne!(version(&split), version(&[("a".to_owned(), held)]));
    // Without the path's length, a path could hold the next length.
    let mut long = 90u64.to_le_bytes().to_vec();
    long.extend_from_slice(&[0; 90]);
    let shifted = vec![("ab\0\0\0\0\0\0\0".to_owned(), vec![0; 90])];
    assert_ne!(version(&[("a".to_owned(), long)]), version(&shifted));
}

#[test]
fn a_path_outside_the_folder_or_needing_escape_is_refused() {
    for bad in ["", "/etc/passwd", "../up.html", "a/../../b", "a//b", "./a", "a\\b", "a?b", "a#b", "a b", "a%20b", "é.js", "a/"] {
        assert!(!plain_path(bad), "{bad:?} was let through");
    }
    for good in ["index.html", "js/app.js", "a-b_c.d~e", "img/icons/192.png"] {
        assert!(plain_path(good), "{good:?} was refused");
    }
}

#[test]
fn write_puts_a_manifest_and_a_worker_that_caches_every_file() {
    let dir = folder("write");
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    fs::create_dir_all(dir.join("js")).unwrap();
    fs::write(dir.join("js/app.js"), "go()").unwrap();
    let written = write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "js/app.js"]).unwrap();
    assert_eq!(written, vec![dir.join(MANIFEST), dir.join(WORKER)]);
    assert_eq!(fs::read_to_string(dir.join(MANIFEST)).unwrap(), Manifest::new("Hi").to_json());
    let sw = fs::read_to_string(dir.join(WORKER)).unwrap();
    assert!(sw.contains(r#"const FILES = ["./index.html","./js/app.js","./manifest.webmanifest"];"#), "{sw}");
    assert!(sw.contains(r#"const SHELL = "./index.html";"#), "{sw}");
    let before = sw.clone();
    // No file is left beside its place.
    assert!(!dir.join("sw.js.partial").exists() && !dir.join("manifest.webmanifest.partial").exists());
    // A changed file gives a new cache name; the same files give the same one.
    write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "js/app.js"]).unwrap();
    assert_eq!(fs::read_to_string(dir.join(WORKER)).unwrap(), before);
    fs::write(dir.join("js/app.js"), "go(2)").unwrap();
    write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "js/app.js"]).unwrap();
    let after = fs::read_to_string(dir.join(WORKER)).unwrap();
    assert_ne!(cache_name(&after), cache_name(&before));
    // So does a changed manifest, since it is cached too.
    write(&dir, &Manifest::new("Hello"), "index.html", &["index.html", "js/app.js"]).unwrap();
    assert_ne!(cache_name(&fs::read_to_string(dir.join(WORKER)).unwrap()), cache_name(&after));
    fs::remove_dir_all(&dir).unwrap();
}

fn cache_name(worker: &str) -> &str {
    let start = worker.find("const CACHE = OWN + \"").unwrap() + "const CACHE = OWN + \"".len();
    let rest = &worker[start..];
    &rest[..rest.find('"').unwrap()]
}

#[test]
fn write_refuses_and_writes_nothing_when_a_listing_is_wrong() {
    let dir = folder("refuse");
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    let m = Manifest::new("Hi");
    assert_eq!(write(&dir, &m, "index.html", &[]), Err(PwaError::NoFiles));
    assert_eq!(write(&dir, &m, "index.html", &["/index.html"]), Err(PwaError::BadPath { path: "/index.html".into() }));
    assert_eq!(write(&dir, &m, "sw.js", &["index.html", "sw.js"]), Err(PwaError::BadPath { path: "sw.js".into() }));
    assert_eq!(write(&dir, &m, "index.html", &["index.html", "index.html"]), Err(PwaError::Twice { path: "index.html".into() }));
    assert_eq!(write(&dir, &m, "home.html", &["index.html"]), Err(PwaError::ShellNotListed { shell: "home.html".into() }));
    assert!(matches!(write(&dir, &m, "index.html", &["index.html", "gone.js"]), Err(PwaError::Read { path, .. }) if path == "gone.js"));
    assert!(!dir.join(WORKER).exists() && !dir.join(MANIFEST).exists());
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn the_worker_deletes_only_its_own_older_caches_and_keeps_other_origins_out() {
    let sw = worker("0123456789abcdef", &["index.html".into()], "index.html");
    // Caches belong to the origin: the name says whose it is, up to a space, which no scope holds.
    assert!(sw.contains(r#"const OWN = "ui-pwa-" + self.registration.scope + " ";"#), "{sw}");
    assert!(sw.contains(r#"const CACHE = OWN + "0123456789abcdef";"#), "{sw}");
    assert!(sw.contains("key.startsWith(OWN) && key !== CACHE"), "{sw}");
    assert!(sw.contains(r#"request.method !== "GET" || new URL(request.url).origin !== self.location.origin"#), "{sw}");
    assert!(sw.contains(r#"event.data === "ui-pwa:apply""#), "{sw}");
    assert!(sw.contains(r#"cache: "reload""#), "{sw}");
}

/// A worker of the site `https://a.test/app/` in Node: its cache holds what it
/// asked for when it installed, under the whole address, as a browser's does.
const PAGE: &str = r#"
const base = "https://a.test/app/sw.js";
const kept = new Map();
// A host that sends `moved.html` on to `/app/moved`: the cache keeps what it answered there.
const answered = (url) => url.endsWith("/moved.html") ? { redirected: true, status: 200, body: "copy of " + url } : "kept " + url;
const key = (it) => new URL(typeof it === "string" ? it : it.url, base).href;
const cache = {
  addAll: async (all) => { for (const one of all) kept.set(key(one), answered(key(one))); },
  // The host says `Vary: Origin`, and no request here is like the one of the install.
  match: async (it, how) => how?.ignoreVary ? kept.get(key(it)) : undefined,
};
globalThis.caches = { open: async () => cache };
globalThis.Request = class { constructor(url) { this.url = new URL(url, base).href; } };
globalThis.fetch = async (request) => { if (offline) throw new Error("offline"); return "fetched " + request.url; };
let offline = false;
const heard = {};
globalThis.self = {
  registration: { scope: "https://a.test/app/" },
  location: { origin: "https://a.test" },
  addEventListener: (type, listener) => { heard[type] = listener; },
};
const ask = async (url, mode = "navigate") => {
  let answer = "left alone";
  heard.fetch({ request: { url, mode, method: "GET" }, respondWith: (it) => { answer = it; } });
  answer = await answer;
  console.log(answer instanceof Response && !answer.redirected ? await answer.text() : answer);
};
"#;

/// Runs the worker in Node.
#[test]
fn a_page_asked_for_by_its_folder_or_with_a_query_is_the_kept_one() {
    let files = ["index.html", "docs/index.html", "about.html", "app.js", "moved.html"].map(String::from);
    let program = format!(
        "{PAGE}{}\n(async () => {{\n\
         await new Promise((done) => heard.install({{ waitUntil: (it) => it.then(done) }}));\n\
         await ask(\"https://a.test/app/\");\n\
         await ask(\"https://a.test/app/?from=mail\");\n\
         await ask(\"https://a.test/app/docs/\");\n\
         await ask(\"https://a.test/app/about.html?a=/\");\n\
         await ask(\"https://a.test/app/moved.html\");\n\
         await ask(\"https://a.test/app/blog/\");\n\
         await ask(\"https://a.test//[/\");\n\
         await ask(\"https://a.test/app/app.js\", \"cors\");\n\
         await ask(\"https://a.test/app/app.js?v=2\", \"cors\");\n\
         await ask(\"https://a.test/app/docs/\", \"cors\");\n\
         await ask(\"https://b.test/app/\");\n\
         offline = true;\n\
         await ask(\"https://a.test/app/docs/\");\n\
         await ask(\"https://a.test/app/blog/\");\n\
         await ask(\"https://a.test//[/\");\n\
         }})();\n",
        worker("1", &files, "moved.html")
    );
    let dir = folder("node");
    fs::write(dir.join("worker.js"), program).unwrap();
    let run = std::process::Command::new("node").arg(dir.join("worker.js")).output().expect("node runs (the stack tests need Node.js)");
    assert!(run.status.success(), "{}", String::from_utf8_lossy(&run.stderr));
    let answers = String::from_utf8(run.stdout).unwrap();
    let want = [
        "kept https://a.test/app/index.html",
        "kept https://a.test/app/index.html",
        "kept https://a.test/app/docs/index.html",
        "kept https://a.test/app/about.html",
        // A browser takes no redirected answer for a page, so this one is a copy.
        "copy of https://a.test/app/moved.html",
        // Not one of the files: the server knows.
        "fetched https://a.test/app/blog/",
        // Read without its host, this path would name another one, which is no address.
        "fetched https://a.test//[/",
        // What a page loads is asked for as it is written: a query may be there to pass a cache by.
        "kept https://a.test/app/app.js",
        "fetched https://a.test/app/app.js?v=2",
        "fetched https://a.test/app/docs/",
        "left alone",
        "kept https://a.test/app/docs/index.html",
        "copy of https://a.test/app/moved.html",
        "copy of https://a.test/app/moved.html",
    ];
    assert_eq!(answers.lines().collect::<Vec<_>>(), want);
    fs::remove_dir_all(&dir).unwrap();
}

#[cfg(unix)]
#[test]
fn a_link_where_a_file_is_made_is_replaced_and_not_followed() {
    let dir = folder("links");
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    fs::write(dir.join("mine"), "mine").unwrap();
    for name in [WORKER, MANIFEST] {
        std::os::unix::fs::symlink(dir.join("mine"), dir.join(format!("{name}.partial"))).unwrap();
        write(&dir, &Manifest::new("Hi"), "index.html", &["index.html"]).unwrap();
        assert_eq!(fs::read_to_string(dir.join("mine")).unwrap(), "mine", "written through {name}.partial");
        assert!(fs::symlink_metadata(dir.join(name)).unwrap().is_file(), "{name} is a link");
    }
    fs::remove_dir_all(&dir).unwrap();
}

#[cfg(unix)]
#[test]
fn a_link_that_leads_out_of_the_site_is_refused() {
    let dir = folder("out-link");
    let outside = folder("out-link-target");
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    fs::write(outside.join("secret.txt"), "secret").unwrap();
    std::os::unix::fs::symlink(outside.join("secret.txt"), dir.join("file.js")).unwrap();
    std::os::unix::fs::symlink(&outside, dir.join("sub")).unwrap();
    for path in ["file.js", "sub/secret.txt"] {
        let got = write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", path]);
        assert!(matches!(&got, Err(PwaError::BadPath { path: p }) if p == path), "{got:?}");
        assert!(!dir.join(WORKER).exists() && !dir.join(MANIFEST).exists());
    }
    // A link to a file of the site itself is read as the file.
    std::os::unix::fs::symlink(dir.join("index.html"), dir.join("copy.html")).unwrap();
    write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "copy.html"]).unwrap();
    fs::remove_dir_all(&dir).unwrap();
    fs::remove_dir_all(&outside).unwrap();
}

/// A folder link that needs no privilege on Windows.
#[cfg(windows)]
fn junction(target: &Path, link: &Path) {
    let made = std::process::Command::new("cmd").arg("/C").arg("mklink").arg("/J").arg(link).arg(target).output().unwrap();
    assert!(made.status.success(), "mklink /J failed: {}", String::from_utf8_lossy(&made.stderr));
}

#[cfg(windows)]
#[test]
fn a_junction_that_leads_out_of_the_site_is_refused() {
    let dir = folder("junction");
    let outside = folder("junction-target");
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    fs::write(outside.join("secret.txt"), "secret").unwrap();
    junction(&outside, &dir.join("sub"));
    let got = write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "sub/secret.txt"]);
    assert!(matches!(&got, Err(PwaError::BadPath { path: p }) if p == "sub/secret.txt"), "{got:?}");
    assert!(!dir.join(WORKER).exists() && !dir.join(MANIFEST).exists());
    // Past the first check, as after a junction was put there: the open refuses it.
    let root = fs::canonicalize(&dir).unwrap();
    let got = open_inside(&root.join("sub").join("secret.txt"), &root, "sub/secret.txt");
    assert!(matches!(got, Err(PwaError::BadPath { .. })), "{got:?}");
    let _ = fs::remove_dir_all(&dir);
    let _ = fs::remove_dir_all(&outside);
}


// Another writer puts a link where a folder of the site was, and takes it away again, between any two steps.
#[cfg(any(unix, windows))]
#[test]
fn a_file_of_the_site_is_judged_by_what_was_opened() {
    let dir = folder("swap");
    let outside = folder("swap-target");
    let (sub, aside) = (dir.join("sub"), dir.join("sub.aside"));
    fs::write(dir.join("index.html"), "<p>hi</p>").unwrap();
    fs::create_dir(&sub).unwrap();
    fs::write(sub.join("file.js"), "1").unwrap();
    fs::write(outside.join("file.js"), "secret").unwrap();
    let (at, there) = (sub.clone(), outside.clone());
    let mut swapped = false;
    seam::set(move |step| match step {
        "checked" | "looked" if !swapped => {
            fs::rename(&at, &aside).unwrap();
            #[cfg(unix)]
            std::os::unix::fs::symlink(&there, &at).unwrap();
            #[cfg(windows)]
            junction(&there, &at);
            swapped = true;
        }
        "held" | "opened" if swapped => {
            #[cfg(unix)]
            fs::remove_file(&at).unwrap();
            #[cfg(windows)]
            fs::remove_dir(&at).unwrap();
            fs::rename(&aside, &at).unwrap();
            swapped = false;
        }
        _ => {}
    });
    // The first file is inside and stays so; the second is the one that is led away.
    let got = write(&dir, &Manifest::new("Hi"), "index.html", &["sub/file.js", "index.html"]);
    seam::set(|_| {});
    assert!(got.is_err(), "{got:?}");
    assert!(!dir.join(WORKER).exists() && !dir.join(MANIFEST).exists());
    let _ = fs::remove_dir_all(&dir);
    let _ = fs::remove_dir_all(&outside);
}

// The site's folder itself is swapped for a link after the first file, and stays so.
#[cfg(any(unix, windows))]
#[test]
fn a_site_folder_swapped_between_two_files_is_refused() {
    let dir = folder("swap-root");
    let outside = folder("swap-root-target");
    let aside = dir.with_extension("aside");
    let _ = fs::remove_dir_all(&aside);
    for (site, text) in [(&dir, "<p>hi</p>"), (&outside, "secret")] {
        fs::write(site.join("index.html"), text).unwrap();
        fs::write(site.join("file.js"), text).unwrap();
    }
    let (at, there, away) = (dir.clone(), outside.clone(), aside.clone());
    let mut files = 0;
    seam::set(move |step| {
        files += usize::from(step == "next");
        if step == "next" && files == 2 {
            fs::rename(&at, &away).unwrap();
            #[cfg(unix)]
            std::os::unix::fs::symlink(&there, &at).unwrap();
            #[cfg(windows)]
            junction(&there, &at);
        }
    });
    let got = write(&dir, &Manifest::new("Hi"), "index.html", &["index.html", "file.js"]);
    seam::set(|_| {});
    assert!(matches!(got, Err(PwaError::BadPath { .. })), "{got:?}");
    assert!(!outside.join(WORKER).exists() && !outside.join(MANIFEST).exists());
    #[cfg(unix)]
    fs::remove_file(&dir).unwrap();
    #[cfg(windows)]
    fs::remove_dir(&dir).unwrap();
    let _ = fs::remove_dir_all(&aside);
    let _ = fs::remove_dir_all(&outside);
}

// Windows: what people's folders are like still works.
#[cfg(windows)]
#[test]
fn a_site_with_long_paths_and_read_only_files_or_on_a_share_is_written() {
    let work = folder("usual");
    let mut deep = fs::canonicalize(&work).unwrap();
    while deep.as_os_str().len() < 300 {
        deep.push("a-folder-with-a-long-name-0123456789");
    }
    fs::create_dir_all(&deep).unwrap();
    let page = deep.join("index.html");
    fs::write(&page, "<p>hi</p>").unwrap();
    let mut only_read = fs::metadata(&page).unwrap().permissions();
    only_read.set_readonly(true);
    fs::set_permissions(&page, only_read.clone()).unwrap();
    write(&deep, &Manifest::new("Hi"), "index.html", &["index.html"]).unwrap();
    only_read.set_readonly(false);
    fs::set_permissions(&page, only_read).unwrap();

    // By a share's name (the system's own share of the drive, for administrators).
    let plain = work.to_str().unwrap();
    let share = PathBuf::from(format!(r"\\localhost\{}${}", &plain[..1], &plain[2..]));
    if share.is_dir() {
        fs::write(share.join("index.html"), "<p>hi</p>").unwrap();
        write(&share, &Manifest::new("Hi"), "index.html", &["index.html"]).unwrap();
        eprintln!("share: checked");
    } else {
        eprintln!("share: not reachable, not checked");
    }
    fs::remove_dir_all(fs::canonicalize(&work).unwrap()).unwrap();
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
    assert_eq!(text(crate::PwaError::NoFiles), "no file is listed");
}

/// Takes nothing, for the reason it holds.
struct Ends(std::io::ErrorKind);

impl std::io::Write for Ends {
    fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
        Err(self.0.into())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

#[test]
fn only_a_reader_that_has_gone_is_no_error() {
    let gone = crate::print("a\n", &mut Ends(std::io::ErrorKind::BrokenPipe));
    assert_eq!(gone, Ok(()));
    let full = crate::print("a\n", &mut Ends(std::io::ErrorKind::StorageFull)).unwrap_err();
    assert!(full.starts_with("can't write to standard output: "), "{full}");
}

// The program itself, with nobody at the other end of what it writes. Rattle's std can't start a program.
#[test]
#[cfg(all(unix, panic = "unwind"))]
fn the_program_ends_well_when_its_readers_have_gone() {
    use std::process::{Command, Stdio};
    let here = std::path::Path::new(file!()).parent().unwrap();
    let libraries = std::env::current_exe().unwrap().parent().unwrap().to_path_buf();
    let work = std::env::temp_dir().join(format!("ui-pwa-gone-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&work);
    std::fs::create_dir_all(&work).unwrap();
    let program = work.join("ui_pwa");
    let built = Command::new("rustc")
        .args(["--edition", "2024", "--crate-name", "ui_pwa", "-o"])
        .arg(&program)
        .arg("-L")
        .arg(&libraries)
        .arg("--extern")
        .arg(format!("ui_pwa={}", libraries.join("libui_pwa.rlib").display()))
        .arg(here.join("main.rs"))
        .output()
        .unwrap();
    assert!(built.status.success(), "{}", String::from_utf8_lossy(&built.stderr));
    let gone = || std::io::pipe().unwrap().1;
    let ends = |words: &[&str], input: &str| {
        let mut child = Command::new(&program)
            .args(words)
            .current_dir(&work)
            .stdin(Stdio::piped())
            .stdout(gone())
            .stderr(gone())
            .spawn()
            .unwrap();
        // A program that does not read it may have ended.
        let _ = std::io::Write::write_all(&mut child.stdin.take().unwrap(), input.as_bytes());
        child.wait().unwrap().code()
    };
    std::fs::create_dir(work.join("site")).unwrap();
    std::fs::write(work.join("site/index.html"), "<p>x</p>\n").unwrap();
    for (words, status) in [(&["site", "n", "index.html", "index.html"][..], 0), (&["gone", "n", "a", "a"], 1), (&[], 2)] {
        assert_eq!(ends(words, ""), Some(status), "{words:?}");
    }
    assert!(work.join("site/sw.js").is_file());
    std::fs::remove_dir_all(&work).unwrap();
}
