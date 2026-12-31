//! A static site: every page of a `ui-state` app written to an HTML file
//! for any static host, and pages written again one at a time.
//!
//! Owns: the file each route's page lives in, writing a page only when its
//! bytes change, and which pages are due to be written again. Never
//! absorbs: drawing pages (`ui`), matching routes (`ui_state::router`) or
//! serving them (`crate::answer`).
//!
//! A route's page is `DIR/a/b/index.html` for the link `/a/b`, and the home
//! page is `DIR/index.html`, so a static host finds each page at its own
//! link. Only a page that renders with status 200 is written: an error
//! page, a not-found page or a redirect has no file a static host could
//! answer correctly, so it is an error that names the link. A page is
//! written to a file beside it first and then moved into place, so a host
//! never serves half a page, also when two processes write the same one.

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;
use ui::head::render_document;
use ui_state::router::{href, Location, Route};

/// Why a page was not written.
#[derive(Debug, PartialEq, Eq)]
pub enum SiteError {
    /// The route has no link, or its link does not lead back to it.
    BadLink,
    /// A segment of the route that cannot be a folder name.
    BadSegment { link: String, segment: String },
    /// The link carries a query, which a static file cannot answer.
    Query { link: String },
    /// The route redirects; a static host cannot answer 302 from a file.
    Redirect { link: String },
    /// The page rendered with a status other than 200.
    Status { link: String, status: u16 },
    /// The file could not be written.
    Write { path: PathBuf, error: String },
}

/// A static site in one folder, with the time each page was last written.
pub struct Site {
    dir: PathBuf,
    written: Vec<(String, u64)>,
}

/// The file of a page under `dir`, from its route's segments.
pub fn file_for(dir: &Path, link: &str, segments: &[String]) -> Result<PathBuf, SiteError> {
    let mut path = dir.to_path_buf();
    for segment in segments {
        let bad = segment.is_empty() || segment == "." || segment == ".." || segment.contains('/');
        if bad || !is_portable(segment) {
            return Err(SiteError::BadSegment { link: link.to_owned(), segment: segment.clone() });
        }
        path.push(segment);
    }
    path.push("index.html");
    Ok(path)
}

/// Whether `name` names a folder of its own on every system. On Windows a
/// colon makes a drive, which would replace the path before it, or a stream; a
/// dot or a blank at the end is dropped; a device name opens the device. The
/// same rules hold everywhere, so a site builds alike on every system.
/// `files` refuses the same names, so it could not serve such a page either.
fn is_portable(name: &str) -> bool {
    if name.ends_with(['.', ' ']) || name.contains(|c: char| c.is_control() || "\\:*?\"<>|".contains(c)) {
        return false;
    }
    let stem = name.split('.').next().unwrap_or("").trim_end_matches(' ').to_ascii_uppercase();
    let port = stem.strip_prefix("COM").or_else(|| stem.strip_prefix("LPT"));
    let numbered = port.is_some_and(|n| {
        let mut digits = n.chars();
        matches!((digits.next(), digits.next()), (Some('0'..='9' | '\u{b9}' | '\u{b2}' | '\u{b3}'), None))
    });
    !numbered && !matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$" | "CLOCK$")
}

impl Site {
    pub fn new(dir: impl Into<PathBuf>) -> Self {
        Site { dir: dir.into(), written: Vec::new() }
    }

    /// Write every route's page, at time `now` (seconds). Stops at the
    /// first page that cannot be written; the pages before it are kept.
    /// Returns the files whose bytes changed.
    pub fn build<R: Route>(&mut self, routes: &[R], now: u64) -> Result<Vec<PathBuf>, SiteError> {
        let mut changed = Vec::new();
        for route in routes {
            let (path, wrote) = self.write(route, now)?;
            if wrote {
                changed.push(path);
            }
        }
        Ok(changed)
    }

    /// Write one route's page again, at time `now`: on demand, or for a
    /// link `due` names. Returns whether its file changed; a page whose
    /// bytes are the same is not written, so the file and its time stay.
    pub fn regenerate<R: Route>(&mut self, route: &R, now: u64) -> Result<bool, SiteError> {
        Ok(self.write(route, now)?.1)
    }

    /// The links last written more than `every` seconds before `now`, in
    /// the order they were first written: the pages a schedule writes again.
    pub fn due(&self, now: u64, every: u64) -> Vec<String> {
        self.written
            .iter()
            .filter(|(_, at)| now.saturating_sub(*at) > every)
            .map(|(link, _)| link.clone())
            .collect()
    }

    fn write<R: Route>(&mut self, route: &R, now: u64) -> Result<(PathBuf, bool), SiteError> {
        let link = href(route).map_err(|_| SiteError::BadLink)?;
        if link.contains('?') {
            return Err(SiteError::Query { link });
        }
        if route.redirect().is_some() {
            return Err(SiteError::Redirect { link });
        }
        // `href` has checked that the link leads back to this route.
        let (status, page) = Location::<R>::parse(&link).page();
        if status != 200 {
            return Err(SiteError::Status { link, status });
        }
        let path = file_for(&self.dir, &link, &route.segments())?;
        let bytes = render_document("en", &page).into_bytes();
        let same = fs::read(&path).is_ok_and(|old| old == bytes);
        if !same {
            put(&self.dir, &path, &bytes)?;
        }
        match self.written.iter_mut().find(|(known, _)| *known == link) {
            Some(entry) => entry.1 = now,
            None => self.written.push((link, now)),
        }
        Ok((path, !same))
    }
}

/// Make a new file beside the page `path`. Two processes may write one page at the same moment, as the old
/// and the new instance of a service do, so each has a file of its own: what is there is somebody else's,
/// and `create_new` neither opens it nor follows a link. Only what is an hour old goes, for it is from a run
/// that was killed.
fn create_beside(path: &Path) -> io::Result<(fs::File, PathBuf)> {
    for number in 0..1000 {
        let name = if number == 0 { "html.partial".to_string() } else { format!("html.partial{number}") };
        let beside = path.with_extension(name);
        match fs::OpenOptions::new().write(true).create_new(true).open(&beside) {
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {}
            made => return made.map(|new| (new, beside)),
        }
        let written = fs::symlink_metadata(&beside).and_then(|about| about.modified());
        if written.is_ok_and(|at| at.elapsed().is_ok_and(|age| age > Duration::from_secs(3600))) {
            let _ = fs::remove_file(&beside);
        }
    }
    Err(io::Error::other("too many unfinished files beside it"))
}

/// Make the folder of the page `path` in the site's folder `dir`. A link in the place of a folder below
/// `dir` is refused: it would lead the page out of the site.
fn make_folder(dir: &Path, path: &Path) -> io::Result<()> {
    fs::create_dir_all(dir)?;
    let mut folder = dir.to_path_buf();
    for name in path.strip_prefix(dir).ok().and_then(Path::parent).unwrap_or(Path::new("")).components() {
        folder.push(name);
        match fs::symlink_metadata(&folder) {
            Ok(about) if about.is_dir() => {}
            Ok(_) => return Err(io::Error::other(format!("{}: has to be a folder, and not a link or a file", folder.display()))),
            Err(e) if e.kind() == io::ErrorKind::NotFound => fs::create_dir(&folder)?,
            Err(e) => return Err(e),
        }
    }
    Ok(())
}

/// Write `bytes` to a file beside `path`, a page of the site in `dir`, then move it into place.
fn put(dir: &Path, path: &Path, bytes: &[u8]) -> Result<(), SiteError> {
    let failed = |error: io::Error| SiteError::Write { path: path.to_path_buf(), error: error.to_string() };
    make_folder(dir, path).map_err(failed)?;
    let (mut new, beside) = create_beside(path).map_err(failed)?;
    let written = new.write_all(bytes);
    drop(new);
    written.and_then(|()| fs::rename(&beside, path)).map_err(|error| {
        // On a full disk it would hold the room that is left.
        let _ = fs::remove_file(&beside);
        failed(error)
    })
}

impl std::fmt::Display for SiteError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            SiteError::BadLink => f.write_str("a route has no link that leads back to it"),
            SiteError::BadSegment { link, segment } => write!(f, "{link}: the segment {segment} cannot be a folder name"),
            SiteError::Query { .. } => f.write_str("a link with a query cannot be a file"),
            SiteError::Redirect { link } => write!(f, "{link} redirects, which a file cannot do"),
            SiteError::Status { link, status } => write!(f, "{link} has status {status}, not 200"),
            SiteError::Write { path, error } => write!(f, "cannot write {}: {error}", path.display()),
        }
    }
}

impl std::error::Error for SiteError {}
