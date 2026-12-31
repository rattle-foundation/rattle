//! A local component registry: a directory of `.rs` files, one per component.
//!
//! The registry never uses a network. `list` names the components in a
//! directory, and `install` copies one into a project's `components` directory
//! without replacing an existing file.

use std::fs::{self, File};
#[cfg(not(windows))]
use std::fs::OpenOptions;
#[cfg(windows)]
use foreign::files;
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};

/// Lists the component names in `registry`, sorted by name.
///
/// A component is a regular `<name>.rs` file. Other files and directories are
/// ignored.
pub fn list(registry: &Path) -> io::Result<Vec<String>> {
    let mut names = Vec::new();
    for entry in fs::read_dir(registry).map_err(|error| at(registry, error))? {
        let entry = entry.map_err(|error| at(registry, error))?;
        let path = entry.path();
        let is_rust = match path.extension() {
            Some(extension) => extension == "rs",
            None => false,
        };
        if !path.is_file() || !is_rust {
            continue;
        }
        let Some(name) = path.file_stem().and_then(|name| name.to_str()) else {
            continue;
        };
        if valid_name(name) {
            names.push(name.to_string());
        }
    }
    names.sort();
    Ok(names)
}

/// Copies `name` from `registry` to `PROJECT/components/name.rs`.
///
/// The source is read before anything is written. Canonical paths keep the
/// source inside the registry and the destination inside the project, even
/// when a folder is a link, also when one becomes a link while this runs. An
/// existing destination is refused, so installing a component cannot overwrite
/// local work.
pub fn install(registry: &Path, name: &str, project: &Path) -> io::Result<PathBuf> {
    if !valid_name(name) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("invalid component name {name:?}"),
        ));
    }

    let registry_root = canonical_path(registry)?;
    let source = registry_root.join(format!("{name}.rs"));
    let source = canonical_path(&source)?;
    contain(&source, &registry_root)?;
    let mut bytes = Vec::new();
    open_inside(&source, &registry_root)?.read_to_end(&mut bytes).map_err(|error| at(&source, error))?;

    fs::create_dir_all(project).map_err(|error| at(project, error))?;
    let project_root = canonical_path(project)?;
    let components = project.join("components");
    let components_root = match fs::symlink_metadata(&components) {
        Ok(_) => canonical_path(&components)?,
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            create_components(&components, &project_root)?;
            canonical_path(&components)?
        }
        Err(error) => return Err(at(&components, error)),
    };
    contain(&components_root, &project_root)?;

    let file_name = format!("{name}.rs");
    let requested_destination = components.join(&file_name);
    let destination = match fs::canonicalize(&requested_destination) {
        Ok(path) => {
            contain(&path, &project_root)?;
            path
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            // The parent is canonical and the final name is one Normal component.
            let path = components_root.join(&file_name);
            contain(&path, &project_root)?;
            path
        }
        Err(error) => return Err(at(&requested_destination, error)),
    };
    let mut file = create_inside(&destination, &project_root)?;
    file.write_all(&bytes).map_err(|error| at(&destination, error))?;
    Ok(requested_destination)
}

/// Opens `source`, a canonical path in `root`, and then asks what was opened:
/// who can write the tree can put a link there, or a linked folder above it,
/// between the check of the path and the open. Unix sees a link at the end of
/// the path; macOS opens none at all, and Linux, which can name what a handle
/// holds, sees one above it too.
#[cfg(not(windows))]
pub(crate) fn open_inside(source: &Path, root: &Path) -> io::Result<File> {
    let mut read = OpenOptions::new();
    read.read(true);
    #[cfg(unix)]
    no_links(&mut read);
    between("checked");
    let file = read.open(source).map_err(|error| at(source, error))?;
    between("opened");
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let held = file.metadata().map_err(|error| at(source, error))?;
        let named = fs::symlink_metadata(source).map_err(|error| at(source, error))?;
        if (held.dev(), held.ino()) != (named.dev(), named.ino()) {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("{} is a link to what may be outside {}", source.display(), root.display()),
            ));
        }
    }
    #[cfg(target_os = "linux")]
    contain(&held_path(&file)?, root)?;
    #[cfg(not(unix))]
    let _ = root;
    Ok(file)
}

/// Creates the new file `destination`, whose folder was found to be in `root`.
/// On Linux the folder is opened first, looked at through that handle, and the
/// file is made through it too, so a link put in the folder's place afterwards
/// changes nothing. macOS refuses a link in the path as it opens.
#[cfg(not(windows))]
pub(crate) fn create_inside(destination: &Path, root: &Path) -> io::Result<File> {
    let mut create = OpenOptions::new();
    create.write(true).create_new(true);
    #[cfg(unix)]
    no_links(&mut create);
    #[cfg(target_os = "linux")]
    if let (Some(folder), Some(name)) = (destination.parent(), destination.file_name()) {
        use std::os::fd::AsRawFd;
        let held = File::open(folder).map_err(|error| at(folder, error))?;
        contain(&held_path(&held)?, root)?;
        between("held");
        let through = PathBuf::from(format!("/proc/self/fd/{}", held.as_raw_fd())).join(name);
        return create.open(through).map_err(|error| at(destination, error));
    }
    #[cfg(not(target_os = "linux"))]
    let _ = root;
    #[cfg(not(target_os = "linux"))]
    between("held");
    create.open(destination).map_err(|error| at(destination, error))
}

/// Windows has no open that refuses a link anywhere in a path. So the file is
/// opened, and then its handle is asked where it is: that is the file that is
/// read, whatever the path names by now. A reparse point that is no link, as a
/// file of a cloud folder has, is followed like any file.
#[cfg(windows)]
pub(crate) fn open_inside(source: &Path, root: &Path) -> io::Result<File> {
    between("checked");
    let file = File::open(source).map_err(|error| at(source, error))?;
    between("opened");
    contain(&files::final_path(&file).map_err(|error| at(source, error))?, root)?;
    Ok(file)
}

/// [`create_inside`] on Windows: the folder is opened, found to be in `root`
/// through its handle, and the file is made in that folder, not by a path.
#[cfg(windows)]
pub(crate) fn create_inside(destination: &Path, root: &Path) -> io::Result<File> {
    let (Some(folder), Some(name)) = (destination.parent(), destination.file_name()) else {
        return Err(at(destination, io::ErrorKind::InvalidInput.into()));
    };
    let held = hold(folder, root)?;
    between("held");
    let file = files::create_file(&held, name).map_err(|error| at(destination, error))?;
    between("made");
    Ok(file)
}

/// Opens `folder` and refuses it unless what was opened is in `root`. It and the
/// folders above it stay where they are while the handle lives.
#[cfg(windows)]
pub(crate) fn hold(folder: &Path, root: &Path) -> io::Result<File> {
    let held = files::open_folder(folder).map_err(|error| at(folder, error))?;
    contain(&files::final_path(&held).map_err(|error| at(folder, error))?, root)?;
    Ok(held)
}

/// Makes the project's missing folder `components`, in the held project folder.
#[cfg(windows)]
fn create_components(components: &Path, project_root: &Path) -> io::Result<()> {
    let project = hold(project_root, project_root)?;
    between("project");
    files::create_folder(&project, "components".as_ref()).map_err(|error| at(components, error))?;
    Ok(())
}

/// As on Windows, through the handle of the held project folder.
#[cfg(target_os = "linux")]
fn create_components(components: &Path, project_root: &Path) -> io::Result<()> {
    use std::os::fd::AsRawFd;
    let project = File::open(project_root).map_err(|error| at(project_root, error))?;
    contain(&held_path(&project)?, project_root)?;
    between("project");
    match fs::create_dir(format!("/proc/self/fd/{}/components", project.as_raw_fd())) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => Err(at(components, error)),
        _ => Ok(()),
    }
}

#[cfg(not(any(target_os = "linux", windows)))]
fn create_components(components: &Path, _project_root: &Path) -> io::Result<()> {
    fs::create_dir_all(components).map_err(|error| at(components, error))
}

/// Where the tests act as another writer, between two steps.
fn between(_step: &str) {
    #[cfg(test)]
    seam::at(_step);
}

#[cfg(test)]
pub(crate) mod seam {
    use std::cell::RefCell;

    thread_local! {
        /// Leaked: a proof has no drop at the end of the thread for a closure of any type.
        static ACT: RefCell<Option<&'static mut dyn FnMut(&str)>> = const { RefCell::new(None) };
    }

    pub(crate) fn set(act: impl FnMut(&str) + 'static) {
        let act: &'static mut dyn FnMut(&str) = Box::leak(Box::new(act));
        ACT.with(|slot| *slot.borrow_mut() = Some(act));
    }

    pub(crate) fn at(step: &str) {
        ACT.with(|slot| {
            if let Some(act) = slot.borrow_mut().as_mut() {
                act(step);
            }
        });
    }
}

/// On macOS the open itself refuses a link anywhere in the path, which is a
/// canonical one and so has none (`O_NOFOLLOW_ANY`, since macOS 11).
#[cfg(unix)]
fn no_links(options: &mut OpenOptions) {
    use std::os::unix::fs::OpenOptionsExt;
    if cfg!(target_os = "macos") {
        options.custom_flags(0x2000_0000);
    }
}

/// Where the file that `file` holds is now.
#[cfg(target_os = "linux")]
fn held_path(file: &File) -> io::Result<PathBuf> {
    use std::os::fd::AsRawFd;
    let link = PathBuf::from(format!("/proc/self/fd/{}", file.as_raw_fd()));
    fs::read_link(&link).map_err(|error| at(&link, error))
}

/// Canonicalizes a path and keeps its path in any error.
fn canonical_path(path: &Path) -> io::Result<PathBuf> {
    fs::canonicalize(path).map_err(|error| at(path, error))
}

/// Refuses a canonical path outside its canonical root.
fn contain(path: &Path, root: &Path) -> io::Result<()> {
    if path.starts_with(root) {
        Ok(())
    } else {
        Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("{} is outside {}", path.display(), root.display()),
        ))
    }
}

/// A component name is one normal file name, not a path or a Windows prefix.
fn valid_name(name: &str) -> bool {
    if name.is_empty()
        || name == "."
        || name == ".."
        || name.contains(':')
        || name.contains('/')
        || name.contains('\\')
    {
        return false;
    }
    let mut components = Path::new(name).components();
    matches!(components.next(), Some(Component::Normal(_))) && components.next().is_none()
}

/// Keeps the path in an I/O error, so the CLI can tell what was refused.
fn at(path: &Path, error: io::Error) -> io::Error {
    io::Error::new(error.kind(), format!("{}: {error}", path.display()))
}
