// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The part that touches the disk and the socket: each command, done.
//!
//! Every decision comes from the pure modules (`args`, `template`, `page`,
//! `package`, `deb`, `watch`, `doctor`); what stays here is making folders, reading and writing
//! files, listening, running macOS's own signing and disk image tools, and
//! starting the programs `doctor` asks about.

use std::ffi::OsStr;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::time::{Duration, UNIX_EPOCH};

use assets::Manifest;
use assets::place::{self, Base, Place};
use files::Files;
use http::response::Response;
use http::router::Router;
use server::{Call, Handler};

use crate::deb;
use crate::doctor;
use crate::package;
use crate::page;
use crate::template;
use crate::watch::{self, Snapshot};

/// Writes a new app called `name` into `parent/name` and gives that folder.
/// Refuses a name `template::valid_name` refuses, and a folder that is
/// already there, before writing anything.
pub fn create(parent: &Path, name: &str) -> io::Result<PathBuf> {
    let files = template::files(name).ok_or_else(|| {
        io::Error::new(io::ErrorKind::InvalidInput, format!("{name:?} is not a valid name: use lowercase letters, digits and inner hyphens, starting with a letter"))
    })?;
    let folder = parent.join(name);
    // `create_dir`, not `create_dir_all`: it fails if the folder is there.
    fs::create_dir(&folder)?;
    for (path, text) in files {
        let path = folder.join(path);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        OpenOptions::new().write(true).create_new(true).open(&path)?.write_all(text.as_bytes())?;
    }
    Ok(folder)
}

/// The router `serve` uses: every request goes to the files of `dir`, and a
/// path that ends in `/` to that folder's `index.html`. Each page gets
/// `watch::script_tag`, and `/__app/reload.js` and `/__app/changes` (the
/// events of `watch`, looked for every `POLL`) make it reload as `dir` changes.
/// A request whose `Host` is not this machine gets a 403 (`page::is_local`).
pub fn router(dir: &Path) -> io::Result<Router<Handler>> {
    let files = Files::new(dir, "")?;
    let root = fs::canonicalize(dir)?;
    let watched = root.clone();
    let handler = move |call: &Call| {
        // Before the page is read, so that an edit from here on is a change to it.
        let mark = watch::mark(&snapshot(&watched));
        let response = match page::with_index(&call.request.path) {
            Some(index) => {
                let mut request = call.request.clone();
                request.path = index;
                files.respond(&request)
            }
            None => files.respond(call.request),
        };
        // A browser may keep a file that says nothing about it for a share of its age, also over a
        // reload, so an edit of an old one would not show. With this it asks each time.
        let response = response.header("Cache-Control", "no-cache").unwrap_or_else(|_| Response::new(500));
        with_reload(response, &mark)
    };
    let script = |_: &Call| {
        Response::new(200)
            .header("Content-Type", "text/javascript; charset=utf-8")
            .and_then(|r| r.header("Cache-Control", "no-store"))
            .map(|mut r| {
                r.body = watch::RELOAD_JS.as_bytes().to_vec();
                r
            })
            .unwrap_or_else(|_| Response::new(500))
    };
    let changes = move |call: &Call| {
        let seen = call.request.query.as_deref().and_then(|query| query.strip_prefix("seen="));
        changes(root.clone(), POLL, seen)
    };
    Ok(Router::new()
        .route("GET", "/__app/reload.js", local(script))
        .route("GET", "/__app/changes", local(changes))
        .fallback(local(handler)))
}

/// `handler` for the requests that name this machine as their `Host`.
fn local(handler: impl Fn(&Call) -> Response + Send + Sync + 'static) -> Handler {
    Box::new(move |call: &Call| match call.request.header("Host") {
        Some(host) if page::is_local(host) => handler(call),
        _ => Response::text(403, "app serve answers for localhost and 127.0.0.1 only, not for another name of this machine\n"),
    })
}

/// How often `serve` looks at the folder for changes.
pub const POLL: Duration = Duration::from_millis(250);

/// The most bytes of a page `serve` reads to put the script in; a larger
/// page goes out as it is.
pub const MAX_PAGE: usize = 4 << 20;

/// A whole HTML page (200) with the `watch::script_tag` of `mark` put in, and with nothing
/// that lets a browser keep it, since it must ask again after each change.
/// Any other answer is `response` as it was.
pub fn with_reload(response: Response, mark: &str) -> Response {
    let html = response.headers().iter().any(|(n, v)| n.eq_ignore_ascii_case("content-type") && v.starts_with("text/html"));
    if response.status != 200 || !html || !response.is_streamed() {
        return response;
    }
    if response.promised_length().is_none_or(|n| n > MAX_PAGE as u64) {
        return response;
    }
    let mut bytes = Vec::new();
    while let Some(piece) = response.next_piece() {
        match piece {
            Ok(piece) => bytes.extend_from_slice(&piece),
            Err(_) => return Response::text(500, "the page could not be read"),
        }
    }
    let Ok(text) = String::from_utf8(bytes) else { return Response::text(500, "the page is not UTF-8") };
    let dropped = ["etag", "last-modified", "accept-ranges", "cache-control"];
    let headers = response.headers().iter().filter(|(n, _)| !dropped.iter().any(|k| n.eq_ignore_ascii_case(k))).cloned().collect();
    let mut out = match Response::new(200).with_headers(headers).and_then(|r| r.header("Cache-Control", "no-store")) {
        Ok(out) => out,
        Err(_) => return Response::new(500),
    };
    out.body = watch::inject(&text, mark).into_bytes();
    out
}

/// The files under `dir` with their stamps: not names that start with a dot,
/// nor the top folder `args::DEFAULT_OUT`, where `bundle` writes. Links are
/// not followed.
pub fn snapshot(dir: &Path) -> Snapshot {
    let mut out = Snapshot::new();
    let mut folders = vec![(dir.to_path_buf(), String::new())];
    while let Some((folder, prefix)) = folders.pop() {
        let Ok(entries) = fs::read_dir(&folder) else { continue };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || (prefix.is_empty() && name == crate::args::DEFAULT_OUT) {
                continue;
            }
            let path = format!("{prefix}{name}");
            let Ok(meta) = fs::symlink_metadata(entry.path()) else { continue };
            if meta.is_dir() {
                folders.push((entry.path(), format!("{path}/")));
            } else if meta.is_file() {
                let time = meta.modified().ok().and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map_or(0, |d| d.as_nanos());
                out.insert(path, (meta.len(), time));
            }
        }
    }
    out
}

/// The event stream of `/__app/changes`: a comment at once, then the
/// events of each change to `dir`, looked for every `poll`, and a comment
/// every 15 seconds so a closed page ends the stream. `page` is the
/// `watch::mark` that the page carries: where the files changed since, it is
/// told to reload at once.
pub fn changes(dir: PathBuf, poll: Duration, page: Option<&str>) -> Response {
    let mut seen = snapshot(&dir);
    let missed = page.is_some_and(|mark| mark != watch::mark(&seen));
    let mut started = false;
    let mut quiet = Duration::ZERO;
    let pieces = std::iter::from_fn(move || {
        if !started {
            started = true;
            let first = if missed { watch::events(&[watch::Change::Reload]) } else { ": watching\n\n".to_string() };
            return Some(Ok(first.into_bytes()));
        }
        loop {
            std::thread::sleep(poll);
            let now = snapshot(&dir);
            let text = watch::events(&watch::changes(&seen, &now));
            seen = now;
            quiet += poll;
            if !text.is_empty() || quiet >= Duration::from_secs(15) {
                quiet = Duration::ZERO;
                return Some(Ok(if text.is_empty() { b": \n\n".to_vec() } else { text.into_bytes() }));
            }
        }
    });
    Response::streaming(200, pieces)
        .header("Content-Type", "text/event-stream")
        .and_then(|r| r.header("Cache-Control", "no-store"))
        .unwrap_or_else(|_| Response::new(500))
}

/// Serves `dir` at http://127.0.0.1:`port`/ until the process is stopped.
/// The error names the folder that can't be read, or the address that can't be
/// listened on.
pub fn serve(dir: &Path, port: u16) -> io::Result<()> {
    let router = router(dir).map_err(|e| io::Error::new(e.kind(), format!("{}: {e}", dir.display())))?;
    let listener = TcpListener::bind(("127.0.0.1", port))
        .map_err(|e| io::Error::new(e.kind(), format!("cannot listen on 127.0.0.1:{port}: {e}")))?;
    let _ = writeln!(std::io::stderr(), "app: serving {} at http://{}/", dir.display(), listener.local_addr()?);
    server::serve(listener, router)
}

/// What `bundle` wrote.
#[derive(Debug)]
pub struct Bundled {
    pub out: PathBuf,
    pub pages: Vec<String>,
    pub manifest: Manifest,
}

/// Writes the app in `dir` into `out` (`dir/dist` when `None`): `assets/`
/// under hashed names, its style sheets and scripts minified, then each
/// page at the top of `dir` pointed at them.
/// A page that names a missing asset stops it before any page is written.
pub fn bundle(dir: &Path, out: Option<&Path>) -> Result<Bundled, String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    let app = Base::find(dir).map_err(|e| shown(dir, e))?;
    let out = out.map_or_else(|| app.path().join(crate::args::DEFAULT_OUT), Path::to_path_buf);
    let out = place::no_link(&app, &out).and_then(place::make).map_err(|e| shown(&out, e))?;
    bundle_into(app.path(), &out)
}

/// `bundle` once the way to `out` has been looked at: from here on it is that
/// place, whatever its path leads to by then.
pub(crate) fn bundle_into(dir: &Path, out: &Place) -> Result<Bundled, String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    if dir.starts_with(out.path()) {
        return Err(format!("{} would write over the app in {}", out.path().display(), dir.display()));
    }
    let source = dir.join(page::ASSETS);
    if fs::symlink_metadata(&source).is_ok_and(|about| about.file_type().is_symlink()) {
        return Err(format!("{}: the assets are a folder of the app, and not a link", source.display()));
    }
    let manifest = if source.is_dir() {
        let options = assets::Options { minify_css: true, minify_js: true, ..assets::Options::default() };
        let to = out.folder(Path::new(page::ASSETS)).map_err(|e| shown(out.path(), e))?;
        assets::build_into(&source, &to, options).map_err(|e| format!("{e:?}"))?
    } else {
        Manifest::default()
    };
    let map = manifest.import_map(&format!("/{}", page::ASSETS));
    let mut names: Vec<String> = Vec::new();
    for entry in fs::read_dir(dir).map_err(|e| shown(dir, e))? {
        let entry = entry.map_err(|e| shown(dir, e))?;
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.ends_with(".html") && entry.file_type().map_err(|e| shown(&entry.path(), e))?.is_file() {
            names.push(name);
        }
    }
    names.sort();
    // Every page first, so one with a missing asset leaves none half done.
    let mut pages = Vec::new();
    for name in &names {
        let path = dir.join(name);
        let html = fs::read_to_string(&path).map_err(|e| shown(&path, e))?;
        let text = page::rewrite(&html, |asset| manifest.get(asset).map(String::from), map.as_deref()).map_err(|e| format!("{name}: {e}"))?;
        pages.push((name, text));
    }
    for (name, text) in &pages {
        place::write(out, Path::new(name), text.as_bytes()).map_err(|e| shown(&out.path().join(name), e))?;
    }
    Ok(Bundled { out: out.path().to_path_buf(), pages: names, manifest })
}

/// What `package` is asked for.
#[derive(Clone, Copy, Debug)]
pub struct Package<'a> {
    /// The program, already built.
    pub program: &'a Path,
    /// The settings (`package::Config`).
    pub config: &'a Path,
    /// The folder to write into.
    pub out: &'a Path,
    /// The identity to sign with, as the keychain names it. `None` signs for
    /// this Mac only (ad hoc).
    pub sign: Option<&'a str>,
    /// Also write a disk image.
    pub dmg: bool,
}

/// What `package` wrote.
#[derive(Debug, PartialEq, Eq)]
pub struct Packaged {
    pub app: PathBuf,
    pub dmg: Option<PathBuf>,
    /// False away from macOS, which alone can sign.
    pub signed: bool,
}

/// The folder that the settings `config` are in.
fn project(config: &Path) -> Result<Base, String> {
    // Before a bare name there is no folder: it is in the current one.
    let beside = config.parent().filter(|path| !path.as_os_str().is_empty()).unwrap_or(Path::new("."));
    Base::find(beside).map_err(|e| format!("{}: {e}", beside.display()))
}

/// Writes `NAME.app` into `out`, signed, and a disk image of it if asked.
/// The app is made whole beside its place and then moved there, so a failure
/// leaves the app that was there before.
pub fn package(ask: &Package) -> Result<Packaged, String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    let mac = cfg!(target_os = "macos");
    package::tools_here(mac, ask.dmg || ask.sign.is_some())?;
    let text = fs::read_to_string(ask.config).map_err(|e| shown(ask.config, e))?;
    let config = package::config(&text).map_err(|e| format!("{}: {e}", ask.config.display()))?;
    let beside_config = ask.config.parent().unwrap_or(Path::new(""));
    if !fs::metadata(ask.program).map_err(|e| shown(ask.program, e))?.is_file() {
        return Err(format!("{}: not a program", ask.program.display()));
    }
    let program = ask.program.file_name().and_then(|n| n.to_str()).filter(|n| !n.chars().any(char::is_control));
    let program = program.ok_or_else(|| format!("{}: its name is not plain text", ask.program.display()))?;

    let app = ask.out.join(format!("{}.app", config.name));
    // Only an earlier package of this same app is ever replaced.
    let replaces = fs::symlink_metadata(&app).is_ok();
    if replaces {
        let plist = fs::read_to_string(app.join("Contents/Info.plist")).unwrap_or_default();
        if package::plist_id(&plist) != Some(&config.id) {
            return Err(format!("{} is there and is not {}: move it away first", app.display(), config.id));
        }
    }
    place::no_link(&project(ask.config)?, ask.out).and_then(place::make).map_err(|e| shown(ask.out, e))?;
    let work = Work::new(ask.out)?;
    let new = work.0.join(format!("{}.app", config.name));
    let contents = new.join("Contents");
    let resources = contents.join("Resources");
    for folder in [&contents.join("MacOS"), &resources] {
        fs::create_dir_all(folder).map_err(|e| shown(folder, e))?;
    }
    let put = |path: PathBuf, bytes: &[u8]| fs::write(&path, bytes).map_err(|e| shown(&path, e));
    put(contents.join("Info.plist"), package::info_plist(&config, program).as_bytes())?;
    if let Some(folder) = &config.resources {
        let folder = inside(beside_config, folder)?;
        let whole = |path: &Path| fs::canonicalize(path).map_err(|e| shown(path, e));
        if whole(&work.0)?.starts_with(whole(&folder)?) {
            return Err(format!("{} would be copied into itself: write outside it", folder.display()));
        }
        copy_folder(&folder, &resources)?;
    }
    if let Some(icon) = &config.icon {
        let path = inside(beside_config, icon)?;
        let png = fs::read(&path).map_err(|e| shown(&path, e))?;
        put(resources.join(package::ICON), &package::icns(&png).map_err(|e| format!("{}: {e}", path.display()))?)?;
    }
    let inside = contents.join("MacOS").join(program);
    copy_file(ask.program, &inside).map_err(|e| shown(ask.program, e))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&inside, fs::Permissions::from_mode(0o755)).map_err(|e| shown(&inside, e))?;
    }
    if mac {
        let entitlements = match package::entitlements(&config) {
            None => None,
            Some(plist) => {
                let path = work.0.join("entitlements.plist");
                put(path.clone(), plist.as_bytes())?;
                Some(path)
            }
        };
        sign(&new, ask.sign, entitlements.as_deref())?;
        tool("/usr/bin/codesign", &["--verify".as_ref(), "--strict".as_ref(), "--deep".as_ref(), new.as_ref()])?;
    }
    let mut dmg = None;
    if ask.dmg {
        let name = format!("{}-{}.dmg", config.name, config.version);
        let image = work.0.join(&name);
        disk_image(&work.0, &new, &config.name, &image)?;
        if ask.sign.is_some() {
            sign(&image, ask.sign, None)?;
        }
        dmg = Some((image, ask.out.join(name)));
    }
    // Everything that can fail for a reason of the app's own has been done.
    if replaces {
        fs::rename(&app, work.0.join("old")).map_err(|e| shown(&app, e))?;
    }
    if let Err(e) = fs::rename(&new, &app) {
        if replaces {
            let _ = fs::rename(work.0.join("old"), &app);
        }
        return Err(shown(&app, e));
    }
    if let Some((image, place)) = &dmg {
        fs::rename(image, place).map_err(|e| shown(place, e))?;
    }
    Ok(Packaged { app, dmg: dmg.map(|(_, place)| place), signed: mac })
}

/// Makes the `.deb` of `program` in `out`, on any system, and gives its place.
/// It is written beside its place first, so a failure leaves an earlier one whole.
pub fn deb(program: &Path, config: &Path, out: &Path) -> Result<PathBuf, String> {
    let project = project(config)?;
    let place = place::no_link(&project, out).map_err(|e| format!("{}: {e}", out.display()))?;
    // Read where their folder was found: by the name that was given they could be those of another project by now.
    let config = project.path().join(config.file_name().unwrap_or_default());
    deb_into(program, &config, &place).map(|name| out.join(name))
}

/// `deb` once the way to `out` has been looked at, as `bundle_into` is for
/// `bundle`. Gives the name of the package.
pub(crate) fn deb_into(program: &Path, config: &Path, out: &Place) -> Result<String, String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    let read = |path: &Path| fs::read(path).map_err(|e| shown(path, e));
    let text = fs::read_to_string(config).map_err(|e| shown(config, e))?;
    let settings = package::config(&text).map_err(|e| format!("{}: {e}", config.display()))?;
    let beside_config = config.parent().unwrap_or(Path::new(""));
    let name = program.file_name().and_then(|n| n.to_str()).ok_or_else(|| format!("{}: its name is not plain text", program.display()))?;
    let bytes = read(program)?;
    let icon = settings.icon.as_ref().map(|icon| read(&inside(beside_config, icon)?)).transpose()?;
    let mut resources = Vec::new();
    if let Some(folder) = &settings.resources {
        collect(&inside(beside_config, folder)?, "", &mut resources)?;
    }
    let made = deb::build(&settings, name, &bytes, icon.as_deref(), &resources)?;
    if let Some(folder) = &settings.resources {
        let folder = beside_config.join(folder);
        if out.path().starts_with(place::real(&folder).map_err(|e| shown(&folder, e))?) {
            return Err(format!("{} would be packed into the next package: write outside it", folder.display()));
        }
    }
    place::write(out, Path::new(&made.name), &made.bytes).map_err(|e| shown(&out.path().join(&made.name), e))?;
    Ok(made.name)
}

/// Reads the files under `folder` into `files`, their paths after `prefix`.
/// A link is refused, as `copy_folder` does.
fn collect(folder: &Path, prefix: &str, files: &mut Vec<deb::File>) -> Result<(), String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    for entry in fs::read_dir(folder).map_err(|e| shown(folder, e))? {
        let path = entry.map_err(|e| shown(folder, e))?.path();
        let name = path.file_name().and_then(|n| n.to_str()).ok_or_else(|| format!("{}: its name is not plain text", path.display()))?;
        let about = fs::symlink_metadata(&path).map_err(|e| shown(&path, e))?;
        if about.is_dir() {
            collect(&path, &format!("{prefix}{name}/"), files)?;
        } else if !about.is_file() {
            return Err(format!("{}: only files and folders can go into an app", path.display()));
        } else if name != ".DS_Store" {
            #[cfg(unix)]
            let runs = std::os::unix::fs::PermissionsExt::mode(&about.permissions()) & 0o111 != 0;
            #[cfg(not(unix))]
            let runs = false;
            files.push(deb::File { path: format!("{prefix}{name}"), bytes: fs::read(&path).map_err(|e| shown(&path, e))?, runs });
        }
    }
    Ok(())
}

/// A folder of `package`'s own, removed with all in it when it is done or fails.
struct Work(PathBuf);

impl Work {
    fn new(out: &Path) -> Result<Self, String> {
        let path = out.join(format!(".package-{}", std::process::id()));
        fs::create_dir(&path).map_err(|e| format!("{}: {e}", path.display()))?;
        Ok(Work(path))
    }
}

impl Drop for Work {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// The place that `path` of the settings names from their folder `base`. No part of the way there may be a
/// link: a project that is cloned may bring one, and it would lead to files of the user.
fn inside(base: &Path, path: &str) -> Result<PathBuf, String> {
    let mut place = base.to_path_buf();
    for name in Path::new(path).components() {
        place.push(name);
        if fs::symlink_metadata(&place).is_ok_and(|about| about.file_type().is_symlink()) {
            return Err(format!("{}: what goes into a package is in the folder of its settings, and not a link", place.display()));
        }
    }
    Ok(place)
}

/// Copies what is in a file, and its permissions. On a Mac `fs::copy` would also take Finder's marks on the
/// file, which `codesign` refuses, and a lock, with which the copy could not be deleted again.
fn copy_file(from: &Path, to: &Path) -> io::Result<()> {
    let mut source = File::open(from)?;
    // Nobody else can open it before it has its permissions, and it has them before the content.
    let mut new = File::options();
    new.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut new, 0o600);
    let mut target = new.open(to)?;
    target.set_permissions(source.metadata()?.permissions())?;
    io::copy(&mut source, &mut target).map(|_| ())
}

/// Copies the files and folders of `from` into `to`, which is there. A link is
/// refused: outside this machine it would point at nothing, or at the wrong file.
fn copy_folder(from: &Path, to: &Path) -> Result<(), String> {
    let shown = |path: &Path, e: io::Error| format!("{}: {e}", path.display());
    for entry in fs::read_dir(from).map_err(|e| shown(from, e))? {
        let entry = entry.map_err(|e| shown(from, e))?;
        let (path, target) = (entry.path(), to.join(entry.file_name()));
        let kind = entry.file_type().map_err(|e| shown(&path, e))?;
        if kind.is_dir() {
            fs::create_dir(&target).map_err(|e| shown(&target, e))?;
            copy_folder(&path, &target)?;
        } else if kind.is_file() {
            // Finder's own notes about a folder.
            if entry.file_name() != ".DS_Store" {
                copy_file(&path, &target).map_err(|e| shown(&path, e))?;
            }
        } else {
            return Err(format!("{}: only files and folders can go into an app", path.display()));
        }
    }
    Ok(())
}

/// Signs an app or a disk image. A real identity also gets what Apple asks of
/// an app before it will notarise it: the hardened runtime and a timestamp.
/// `entitlements` is the property list of what the app may ask for.
fn sign(path: &Path, identity: Option<&str>, entitlements: Option<&Path>) -> Result<(), String> {
    let mut args: Vec<&OsStr> = vec![OsStr::new("--force"), OsStr::new("--sign"), OsStr::new(identity.unwrap_or("-"))];
    if identity.is_some() {
        args.extend(["--options", "runtime", "--timestamp"].map(OsStr::new));
    }
    if let Some(entitlements) = entitlements {
        args.extend([OsStr::new("--entitlements"), entitlements.as_os_str()]);
    }
    args.push(path.as_ref());
    tool("/usr/bin/codesign", &args)
}

/// A compressed disk image that shows the app beside a link to the user's
/// Applications folder, to drag it there.
fn disk_image(work: &Path, app: &Path, volume: &str, image: &Path) -> Result<(), String> {
    #[cfg(unix)]
    {
        let stage = work.join("image");
        let shown = |e: io::Error| format!("{}: {e}", stage.display());
        fs::create_dir(&stage).map_err(shown)?;
        std::os::unix::fs::symlink("/Applications", stage.join("Applications")).map_err(shown)?;
        let inside = stage.join(app.file_name().unwrap_or_default());
        // Moved in and back, not copied: a copy could lose part of the signature.
        fs::rename(app, &inside).map_err(shown)?;
        let mut args: Vec<&OsStr> = ["create", "-quiet", "-format", "UDZO", "-fs", "HFS+", "-volname", volume, "-srcfolder"].map(OsStr::new).into();
        args.extend([stage.as_os_str(), image.as_os_str()]);
        let made = tool("/usr/bin/hdiutil", &args);
        fs::rename(&inside, app).map_err(shown)?;
        made
    }
    #[cfg(not(unix))]
    {
        let _ = (work, app, volume, image);
        Err("a disk image needs macOS".into())
    }
}

/// Runs one of macOS's own tools, by its full path so that no other program
/// of that name is taken, and gives what it says if it fails.
fn tool(program: &str, args: &[&OsStr]) -> Result<(), String> {
    let done = std::process::Command::new(program).args(args).output().map_err(|e| format!("{program}: {e}"))?;
    if done.status.success() {
        return Ok(());
    }
    Err(format!("{program}: {}", String::from_utf8_lossy(&done.stderr).trim()))
}
/// Looks for the tools a build needs, on this machine.
pub fn doctor() -> Result<Vec<doctor::Finding>, String> {
    let system = if cfg!(target_os = "macos") {
        doctor::System::Mac
    } else if cfg!(windows) {
        doctor::System::Windows
    } else {
        doctor::System::Other
    };
    // A folder of its own, also for each of two calls at once: `create_dir` fails if someone else made it first.
    use std::sync::atomic::{AtomicU64, Ordering};
    static CALLS: AtomicU64 = AtomicU64::new(0);
    let call = CALLS.fetch_add(1, Ordering::Relaxed);
    let scratch = std::env::temp_dir().join(format!("app-doctor-{}-{call}", std::process::id()));
    fs::create_dir(&scratch).map_err(|e| format!("{}: {e}", scratch.display()))?;
    let chrome = std::env::var("CHROME").ok();
    let findings = doctor::examine(system, chrome.as_deref(), &mut |ask| start(ask, &scratch, Duration::from_secs(doctor::TIME_LIMIT)));
    let _ = fs::remove_dir_all(&scratch);
    Ok(findings)
}

/// Starts one program, and waits for it for `limit`: a program that is still running then is stopped, and is
/// `Hung`. What it compiles goes into `scratch`.
pub(crate) fn start(ask: &doctor::Ask, scratch: &Path, limit: Duration) -> doctor::Answer {
    use std::io::Read;
    use std::process::{Command, Stdio};
    use std::time::Instant;
    let mut command = Command::new(ask.program);
    command.args(ask.args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    if !ask.source.is_empty() {
        command.arg("-o").arg(scratch.join("made"));
    }
    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return doctor::Answer::Absent,
        Err(e) => return doctor::Answer::Failed(e.to_string()),
    };
    if let Some(mut input) = child.stdin.take() {
        // A program that ends without reading its input is judged by how it ends.
        let _ = input.write_all(ask.source.as_bytes());
    }
    // Its output is read on threads of their own, which are not waited for when it is stopped: a program it
    // started may hold the pipes open for a while.
    let (sender, receiver) = std::sync::mpsc::channel();
    for (at, pipe) in [child.stdout.take().map(|p| Box::new(p) as Box<dyn Read + Send>), child.stderr.take().map(|p| Box::new(p) as Box<dyn Read + Send>)]
        .into_iter()
        .enumerate()
    {
        let sender = sender.clone();
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            if let Some(mut pipe) = pipe {
                let _ = pipe.read_to_end(&mut bytes);
            }
            let _ = sender.send((at, bytes));
        });
    }
    let end = Instant::now() + limit;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) if Instant::now() < end => std::thread::sleep(Duration::from_millis(10)),
            Ok(None) => {
                let _ = child.kill();
                let _ = child.wait();
                return doctor::Answer::Hung;
            }
            Err(e) => return doctor::Answer::Failed(e.to_string()),
        }
    };
    let mut said = [Vec::new(), Vec::new()];
    for _ in 0..2 {
        match receiver.recv_timeout(end.saturating_duration_since(Instant::now()).max(Duration::from_secs(1))) {
            Ok((at, bytes)) => said[at] = bytes,
            Err(_) => return doctor::Answer::Hung,
        }
    }
    let [stdout, stderr] = said;
    if status.success() {
        doctor::Answer::Said(String::from_utf8_lossy(&stdout).into_owned())
    } else {
        let said = if stderr.is_empty() { stdout } else { stderr };
        doctor::Answer::Failed(String::from_utf8_lossy(&said).into_owned())
    }
}

/// Writes `text` to `out`. A reader that has gone, such as `head` when it has its lines, has what it
/// wanted: that is no error.
pub fn print(text: &str, out: &mut impl std::io::Write) -> Result<(), String> {
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(error) if error.kind() != std::io::ErrorKind::BrokenPipe => Err(format!("can't write to standard output: {error}")),
        _ => Ok(()),
    }
}
