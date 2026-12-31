# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""The package extension, which makes build files for packages of crates that bring none.

A package is a folder with a `Rattle.json` and its crates' sources, and nothing in it runs when Bazel reads it. Each of
its crates becomes a `rattle_library` as in this module, so it is proved like one. See rfcs/0000-packages.md.

A package comes from a `path` (a folder), or from a `url` (a zip archive) and its `sha256`. The archive is unpacked only
after the checksum matches, and then is read like a folder. It is a zip, since the tar reader of Bazel 9.3.1 makes hard links
to files outside of it. And only the entries below one folder are taken, since both readers write outside of it for a name
with `..`.

A package's manifest may name what it requires as a version, or as `{"version", "from"}`, the form of `cargo rattle publish`,
where `from` is the project's address. `deps` and `test_deps` may name any crate of a required package, whatever it is
called. Two crates may not reach each other through a `test_deps`, since Bazel can't build that. An entry of the program's `packages` with a `from` then has to have the same. An entry with a `url` then has to
have a `from`, since an archive says nothing about its project; one with a `path` may go without, for work on two packages
side by side.
"""

_MANIFEST = "Rattle.json"
_FOLDERS = ["lemmas", "proofs", "specs", "src"]
_SOURCES = (".antt", ".rs", ".rt")
# In lowercase, since a disk that ignores case finds BUILD.bazel as build.bazel.
_BUILD_FILES = ["build", "build.bazel", "module.bazel", "repo.bazel", "workspace", "workspace.bazel"]

# Starlark has no `while`, so a walk through a crate's folders needs a limit.
_MOST_FOLDERS = 10000

# The largest number that a setting takes. Bazel's own limit is at 32 bits.
_MOST = 1 << 20

# The largest archive, in bytes. A package is source code.
_MOST_BYTES = 32 << 20

# The longest package address, in characters (rfcs/0000-packages.md).
_MOST_ADDRESS = 200

# Where a fetched archive goes. A crate can't have this name, which has a dash. REPO.bazel keeps Bazel from loading
# a BUILD file in it, as the archive can have one anywhere outside of the crates' folders.
_ARCHIVE = "crate-archive"

_LETTERS = "abcdefghijklmnopqrstuvwxyz"
_DIGITS = "0123456789"
_HEX = "0123456789abcdef"

# Windows opens these as devices, not files, in any folder.
_DEVICES = ["con", "prn", "aux", "nul"] + ["com%d" % n for n in range(10)] + ["lpt%d" % n for n in range(10)]

# The seven crates that come with `std`, reserved from packages (issue #706).
# Optional library crates (`arena`, `bump`, `gpu`, `half`) stay free to use.
_STD_CRATES = ["access", "alloc", "core", "global", "heap", "os", "std"]

# What a crate may set, with the type of each. `rattle_library` describes them.
_SETTINGS = {
    "axioms": "list",
    "const_eval": "bool",
    "deps": "list",
    "large": "bool",
    "proof_megabytes": "int",
    "sliced": "bool",
    "test_deps": "list",
    "threads": "int",
    "unproved": "list",
    "unproved_tests": "list",
}

# The file of a package's repository that lists its crates.
_NAMES = "crate-names.json"
_NAMES_REPOSITORY = ".crates"  # no package's name has a dot

# The RFC has this for a program's manifest too, and no code reads it there. So that manifest can't have it, rather than
# have it ignored. A package's manifest can: see `_requires`.
_LATER = ["requires"]

_BUILD = """load("{rules}", "rattle_library")

rattle_library(
{attributes}
)
"""

def _check_keys(what, value, required, optional = []):
    if type(value) != "dict":
        fail("%s has to be an object, not %s" % (what, value))
    for key in value:
        if key in _LATER and key not in optional:
            fail("%s has `%s`, which a Bazel build does not support yet" % (what, key))
        if key not in required and key not in optional:
            fail("%s has an unknown key `%s`" % (what, key))
    for key in required:
        if key not in value:
            fail("%s needs `%s`" % (what, key))

def _check_version(what, version):
    parts = version.split(".") if type(version) == "string" else []
    if len(parts) != 3 or [it for it in parts if not it.isdigit() or it != str(int(it))]:
        fail("%s needs a version of three numbers, like \"0.1.0\", not %s" % (what, version))

def _consists_of(text, characters):
    return not [it for it in text.elems() if it not in characters]

def _check_source(what, package):
    """Where the package is from: a `path`, or a `url` with its `sha256`, and one of the two."""
    if "path" in package and "url" in package:
        fail("%s has a `path` and a `url`, and needs one of them" % what)
    if "path" not in package and "url" not in package:
        fail("%s needs a `path` or a `url`" % what)
    if "path" in package:
        if "sha256" in package:
            fail("%s has a `sha256`, which goes with a `url` and not with a `path`" % what)
        _quoted("`path` of %s" % what, package["path"])
        return
    _quoted("`url` of %s" % what, package["url"])
    if not package["url"].startswith(("https://", "file:///")):
        fail("the `url` of %s has to start with https:// (or file:/// for a file), not %s" % (what, package["url"]))
    if "sha256" not in package:
        fail("%s needs a `sha256`, with its `url`" % what)
    sha256 = package["sha256"]
    if type(sha256) != "string" or len(sha256) != 64 or not _consists_of(sha256, _HEX):
        fail("the `sha256` of %s has to be 64 lowercase hex digits, not %s" % (what, repr(sha256)))

def _check_from(what, address):
    """The package's project address: a lowercase host name and path (rfcs/0000-packages.md)."""
    where = "`from` of %s" % what
    if type(address) != "string" or not address:
        fail("%s has to be a non-empty package address, not %s" % (where, repr(address)))
    if len(address) > _MOST_ADDRESS:
        fail("%s has %d characters, and an address can have at most %d" % (where, len(address), _MOST_ADDRESS))
    if "://" in address or address.lower().startswith(("http:", "https:")):
        fail("%s cannot include a protocol like `https://`: %s" % (where, repr(address)))
    if "/" not in address:
        fail("%s has to be a lowercase host name followed by `/` and a path, not %s" % (where, repr(address)))
    host, path = address.split("/", 1)
    if ":" in host:
        fail("%s cannot include a port in its host: %s" % (where, repr(address)))
    if not _consists_of(host, _LETTERS + _DIGITS + ".-"):
        fail("%s has a host with characters other than lowercase letters, digits, `.` and `-`: %s" % (where, repr(address)))
    labels = host.split(".")
    if len(labels) < 2 or [it for it in labels if not it or len(it) > 63 or it[0] == "-" or it[-1] == "-"]:
        fail("%s has a host that is not a domain name with a dot in it: %s" % (where, repr(address)))
    if labels[-1][:1] not in _LETTERS.elems():
        fail("%s has a host that looks like an IP address: %s" % (where, repr(address)))
    if path.endswith("/"):
        fail("%s has a path that ends in `/`: %s" % (where, repr(address)))
    for part in path.split("/"):
        if not part or part in [".", ".."]:
            fail("%s has a path with an empty, `.` or `..` part: %s" % (where, repr(address)))
        if not _consists_of(part, _LETTERS + _DIGITS + "-._~"):
            fail("%s has a path with characters other than lowercase letters, digits, `-._~` and `/`: %s" % (where, repr(address)))
        if part.endswith(".git"):
            fail("%s has a path part that ends in `.git`: %s" % (where, repr(address)))

def _library(ctx):
    """The names of our own library's crates."""
    folder = ctx.path(Label("//library/std:BUILD.bazel")).dirname.dirname
    return [it.basename for it in folder.readdir() if it.get_child("BUILD.bazel").exists]

def _read(ctx, file):
    manifest = json.decode(ctx.read(file), default = None)
    if manifest == None:
        fail("%s is not valid JSON" % file)
    return manifest

def _child(folder, name):
    """What `folder` has under this name. It can't be a link, which could lead out of the package."""
    child = folder.get_child(name)
    if not child.exists:
        fail("%s is missing, or is a symbolic link to nothing" % child)
    if str(child.realpath) != str(folder.realpath.get_child(name)):
        fail("%s is a symbolic link, which a package can't have" % child)
    return child

def _crate_folder(what, package, path):
    parts = path.split("/") if type(path) == "string" else [""]
    if parts == ["."]:
        return package
    if [it for it in parts if it in ["", ".", ".."]]:
        fail("%s needs a `path` in its package, like \"http\" or \".\", not \"%s\"" % (what, path))
    folder = package
    for part in parts:
        folder = _child(folder, part)
    if not folder.is_dir:
        fail("%s has the `path` \"%s\", which is no folder" % (what, path))
    return folder

def _named(ctx, sources, others):
    """Those of `others`, files of `src` with another ending, whose name a source has in a string: what an `include_str!`,
    an `include_bytes!` or a `#[path]` can lead to. `cargo rattle prove` takes the same (`_named_files`)."""
    names = {}
    if others:
        for path, file in sources.items():
            if path.endswith((".rs", ".rt")):
                names.update({it: True for it in ctx.read(file).replace("\"", "/").split("/")})
    return {path: file for path, file in others.items() if file.basename in names}

def _sources(ctx, crate):
    """The crate's source files and the files that they include, by their paths from its folder."""
    found, others = {}, {}

    # `readdir` has Bazel watch what is in the folder, so that a new one of these is seen, and `exists` would not.
    folders = [(it.basename, _child(crate, it.basename)) for it in crate.readdir() if it.basename in _FOLDERS]
    for _ in range(_MOST_FOLDERS):
        if not folders:
            return found | _named(ctx, found, others)
        path, folder = folders.pop()
        for name in [it.basename for it in folder.readdir()]:
            file = _child(folder, name)
            if "=" in name:
                fail("%s has an `=` in its name. The compiler is given a file as NAME=PATH and can't tell which `=` ends the name: rename the file or the folder" % file)
            if name.lower() in _BUILD_FILES or name.endswith(".bzl"):
                fail("%s is a file for Bazel, which a package can't have" % file)
            if file.is_dir:
                folders.append((path + "/" + name, file))
            elif name.endswith(_SOURCES):
                found[path + "/" + name] = file
            elif path.split("/")[0] == "src":
                others[path + "/" + name] = file
    fail("%s has more than %d folders" % (crate, _MOST_FOLDERS))

def _quoted(what, text):
    """The text as a string of a build file. It has nothing that could end that string."""
    if type(text) != "string" or [it for it in text.elems() if it < " " or it in "\"\\"]:
        fail("%s has to be text without quotes, backslashes and control characters, not %s" % (what, repr(text)))
    return '"%s"' % text

def _meets(have, want):
    """Whether the version `have` will do where `want` is required: at least it, with the same first number, or the same
    first two if that is 0 (rfcs/0000-packages.md, "Versions")."""
    have, want = [[int(it) for it in v.split(".")] for v in [have, want]]
    return have >= want and have[:1 if want[0] else 2] == want[:1 if want[0] else 2]

def _requires(what, manifest, listed, froms, unnamed, program):
    """The packages that a package's manifest requires. The program's `packages` has to list each, at a version that
    will do: the build chooses none. A requirement is a version, or `{"version", "from"}` where `from` is the project's
    address, and then an entry of `packages` that has a `from` has to have the same, and one in `unnamed`, with a `url`
    and no `from`, is refused (rfcs/0000-packages.md)."""
    requires = manifest.get("requires", {})
    if type(requires) != "dict":
        fail("`requires` of %s has to be an object" % what)
    for name, version in requires.items():
        if not name or name[0] not in _LETTERS.elems() or not _consists_of(name, _LETTERS + _DIGITS + "_-") or name == manifest["name"]:
            fail("`requires` of %s has to name other packages, not %s" % (what, repr(name)))
        where = "`requires` of %s, for %s," % (what, name)
        if type(version) == "dict":
            _check_keys(where, version, ["from", "version"])
            _check_from(where, version["from"])
            if name in froms and froms[name] != version["from"]:
                fail("%s requires %s from %s, and `packages` of %s has it from %s" %
                     (what, name, version["from"], program, froms[name]))
            if name in unnamed:
                fail("%s requires %s from %s, and `packages` of %s has it by a `url` without `from`. Add the line `\"from\": \"%s\"` to its entry" %
                     (what, name, version["from"], program, version["from"]))
            version = version["version"]
        _check_version(where, version)
        if name not in listed or not _meets(listed[name], version):
            fail("%s requires %s %s, and `packages` of %s has %s. List it there at that version or a compatible later one" %
                 (what, name, version, program, "version " + listed[name] if name in listed else "no such package"))
    return requires.keys()

def _required_froms(manifest):
    """The `from` of each requirement that has one."""
    requires = manifest.get("requires") if type(manifest) == "dict" else None
    if type(requires) != "dict":
        return {}
    return {name: want["from"] for name, want in requires.items() if type(want) == "dict" and type(want.get("from")) == "string"}

def _check_one_project(package, froms, others):
    """Fails where another package requires a name of `froms` from another address: a program has one package of a name
    (rfcs/0000-packages.md)."""
    for other, theirs in sorted(others.items()):
        for name, address in sorted(froms.items()):
            if name in theirs and theirs[name] != address:
                fail(("the package `%s` requires %s from %s, while the package `%s` requires it from %s. A program has " +
                      "one package of a name") % (package, name, address, other, theirs[name]))

def _listed_crates(rctx, package):
    """What the repository of crate names of `package` says: its crates, with the names in the `deps` and `test_deps` of
    each, and its `requires`."""
    other = rctx.name.removesuffix(rctx.attr.package) + package + _NAMES_REPOSITORY
    return json.decode(rctx.read(rctx.path(Label("@@%s//:%s" % (other, _NAMES)))))

def _named_crate(rctx, files, package, name):
    """The package and crate that `name` in a crate of `package` is, or None for a crate of the library."""
    if name in files[package]["crates"]:
        return (package, name)
    for other in files[package]["requires"]:
        if other in rctx.attr.listed:
            if other not in files:
                files[other] = _listed_crates(rctx, other)
            if name in files[other]["crates"]:
                return (other, name)
    return None

def _check_test_cycles(rctx, files):
    """Fails where crates lead back to each other through a `test_deps`. A library names its tests' target, which names
    the crates of `test_deps`, so Bazel would find a cycle of targets and not say which `test_deps` makes it."""
    own = rctx.attr.package
    for name in sorted(files[own]["crates"]):
        # Each place in the walk has the `test_deps` that the way there went through, if any.
        todo, seen = [((own, name), None)], {}
        for _ in range(_MOST_FOLDERS):
            if not todo:
                break
            at, via = todo.pop()
            for key in ["deps", "test_deps"]:
                for dep in files[at[0]]["crates"][at[1]][key]:
                    it = _named_crate(rctx, files, at[0], dep)
                    if it == None:
                        continue
                    how = via or ((at, it) if key == "test_deps" else None)
                    if how and it == (own, name):
                        fail(("the crate `%s` of the package `%s` names `%s` of the package `%s` in `test_deps`, and they " +
                              "lead back to each other, which Bazel can't build, as each library names its tests. Take " +
                              "`%s` out of that `test_deps`, or break the way back") %
                             (how[0][1], how[0][0], how[1][1], how[1][0], how[1][1]))
                    if (it, how != None) not in seen:
                        seen[(it, how != None)] = True
                        todo.append((it, how))

def _providers(rctx, required):
    """The packages of `required` that bring each crate, by the file of crate names of each: a crate need not be named
    after its package. The file is in a repository of its own, which reads nothing of another package, so two packages
    that require each other do not make a cycle. The repositories of one extension differ in the end of their names."""
    providers = {}
    for package in required:
        for name in _listed_crates(rctx, package)["crates"]:
            providers[name] = providers.get(name, []) + [package]
    return providers

def _dep(what, name, crates, library, providers):
    _quoted(what, name)
    if name in crates:
        return "//" + name
    owners = providers.get(name, [])
    if name in library:
        # The optional crates of the library stay free for packages, so here the name could mean either.
        if owners:
            fail("%s names `%s`, which is a crate of Rattle's library and also one of the package `%s` in `requires`" %
                 (what, name, owners[0]))
        return str(Label("//library/" + name))
    if len(owners) == 1:
        return "@%s//%s" % (owners[0], name)
    if owners:
        fail("%s names `%s`, which the packages `%s` and `%s` of `requires` both have" % (what, name, owners[0], owners[1]))
    fail("%s names `%s`, which is neither a crate of its package nor of Rattle's library, nor of a package in `requires`" % (what, name))

def _setting(what, key, value, crates, library, providers):
    what = "`%s` of %s" % (key, what)
    if type(value) != _SETTINGS[key]:
        fail("%s has to be a%s, not %s" % (what, {"bool": " boolean", "int": " whole number", "list": " list"}[_SETTINGS[key]], repr(value)))
    if type(value) == "list":
        if key in ["deps", "test_deps"]:
            value = [_dep(what, it, crates, library, providers) for it in value]
        return "[%s]" % ", ".join([_quoted(what, it) for it in value])
    if type(value) == "int" and (value < 1 or value > _MOST):
        fail("%s has to be from 1 to %d, not %d" % (what, _MOST, value))
    return str(value)

def _fetch(rctx):
    """The folder of a package that comes as an archive, which is unpacked after the checksum is right."""
    what = "the package `%s`" % rctx.attr.package
    file = _ARCHIVE + ".zip"
    got = rctx.download(rctx.attr.url, file, sha256 = rctx.attr.sha256, allow_fail = True)
    if not got.success:
        fail("%s could not be downloaded from %s with the sha256 %s: %s" % (what, rctx.attr.url, rctx.attr.sha256, got.error))
    if got.size_bytes > _MOST_BYTES:
        fail("the archive of %s has %d bytes, and a package can have %d" % (what, got.size_bytes, _MOST_BYTES))

    # Only the entries below this folder are taken. That is also what keeps one named `../x` from landing outside.
    folder = "%s-%s" % (rctx.attr.package, rctx.attr.version)
    rctx.extract(file, _ARCHIVE, strip_prefix = folder, type = "zip")
    rctx.delete(file)
    rctx.file("REPO.bazel", 'ignore_directories(["%s"])\n' % _ARCHIVE)
    return rctx.path(_ARCHIVE)

def _open(rctx):
    """The folder of the package, its manifest's file, and what that holds."""
    if rctx.attr.url:
        package = _fetch(rctx)
    else:
        package = rctx.path(rctx.attr.program).dirname.get_child(rctx.attr.path).realpath
    if not package.get_child(_MANIFEST).exists:
        fail("the package `%s` has no %s in %s" % (rctx.attr.package, _MANIFEST, package))
    file = _child(package, _MANIFEST)
    return package, file, _read(rctx, file)

def _package_impl(rctx):
    package, file, manifest = _open(rctx)
    _check_keys(str(file), manifest, ["crates", "name", "version"], ["rattle", "requires"])
    for key, expected in {"name": rctx.attr.package, "version": rctx.attr.version}.items():
        if manifest[key] != expected:
            fail("%s has the %s %s, but %s asks for %s" % (file, key, manifest[key], rctx.attr.program, expected))
    _quoted("`rattle` of %s" % file, manifest.get("rattle", ""))

    required = _requires(str(file), manifest, rctx.attr.listed, rctx.attr.froms, rctx.attr.unnamed, rctx.attr.program)
    crates, library = manifest["crates"], _library(rctx)
    if type(crates) != "dict" or not crates:
        fail("`crates` of %s has to be an object with at least one crate" % file)
    froms = _required_froms(manifest)
    if froms:
        _check_one_project(rctx.attr.package, froms, {it: _listed_crates(rctx, it)["froms"] for it in rctx.attr.listed if it != rctx.attr.package})
    providers = _providers(rctx, required)
    _check_test_cycles(rctx, {rctx.attr.package: _summary(manifest)})
    crate_prefix = manifest["name"].replace("-", "_")
    for name, crate in crates.items():
        what = "the crate `%s` of %s" % (name, file)
        if name[:1] not in _LETTERS.elems() or not _consists_of(name, _LETTERS + _DIGITS + "_"):
            fail("%s needs a name of lowercase letters, digits and underscores that starts with a letter" % what)
        if name in _DEVICES:
            fail("%s has the name of a device of Windows" % what)
        if name in _STD_CRATES:
            fail("%s has the name of a crate in Rattle's standard library" % what)
        if "___" in name and name != crate_prefix:
            if not name.startswith(crate_prefix + "___"):
                fail("%s has to start with `%s` before `___`, followed by a crate name" % (what, crate_prefix))
            tail = name[len(crate_prefix) + 3:]
            if not tail or tail.startswith("_") or tail.endswith("_") or "__" in tail:
                fail("%s has to start with `%s` before `___`, followed by a crate name" % (what, crate_prefix))
        _check_keys(what, crate, ["path"], _SETTINGS.keys())

        for path, source in _sources(rctx, _crate_folder(what, package, crate["path"])).items():
            rctx.symlink(source, name + "/" + path)
        settings = {key: _setting(what, key, crate[key], crates, library, providers) for key in sorted(crate) if key != "path"}
        lines = ["    %s = %s," % it for it in ({"name": _quoted(what, name)} | settings).items()]
        rctx.file(name + "/BUILD.bazel", _BUILD.format(attributes = "\n".join(lines), rules = Label(":rules.bzl")), executable = False)

def _summary(manifest):
    """The file of crate names, from a manifest that may be wrong in any way."""
    crates = manifest.get("crates") if type(manifest) == "dict" else None
    table = {}
    if type(crates) == "dict":
        for name, crate in crates.items():
            table[name] = {}
            for key in ["deps", "test_deps"]:
                named = crate.get(key) if type(crate) == "dict" else None
                table[name][key] = [it for it in named if type(it) == "string"] if type(named) == "list" else []
    requires = manifest.get("requires") if type(manifest) == "dict" else None
    return {"crates": table, "requires": sorted(requires) if type(requires) == "dict" else [], "froms": _required_froms(manifest)}

def _names_impl(rctx):
    manifest = _open(rctx)[2]

    # A label needs a package at the root. What is wrong with the manifest, the package's own repository says.
    rctx.file("BUILD.bazel", "", executable = False)
    rctx.file(_NAMES, json.encode(_summary(manifest)), executable = False)
    if rctx.attr.url:
        rctx.delete(_ARCHIVE)

_names = repository_rule(
    implementation = _names_impl,
    attrs = {
        "package": attr.string(mandatory = True),
        "path": attr.string(),
        "program": attr.label(mandatory = True),
        "sha256": attr.string(),
        "url": attr.string(),
        "version": attr.string(mandatory = True),
    },
)

_package = repository_rule(
    implementation = _package_impl,
    attrs = {
        "froms": attr.string_dict(doc = "The project address of each package whose entry has a `from`."),
        "listed": attr.string_dict(doc = "The version of each package that the program's manifest lists."),
        "package": attr.string(doc = "Its name.", mandatory = True),
        "path": attr.string(doc = "Its folder, from that of the program's manifest."),
        "program": attr.label(doc = "The program's manifest.", mandatory = True),
        "sha256": attr.string(doc = "The checksum of its archive."),
        "unnamed": attr.string_list(doc = "The packages whose entry has a `url` and no `from`."),
        "url": attr.string(doc = "Where its archive is."),
        "version": attr.string(doc = "The version that the program asks for.", mandatory = True),
    },
)

def _crates_impl(mctx):
    files = []
    for module in mctx.modules:
        # Another module's choice of packages would be one more thing to trust.
        if module.tags.from_file and not module.is_root:
            fail("the module `%s` uses cargo rattle, but only the program's own module can" % module.name)
        files += [it.file for it in module.tags.from_file]
    if len(files) > 1:
        fail("a program has one %s, so use `crates.from_file` once" % _MANIFEST)

    for file in files:
        manifest = _read(mctx, file)
        _check_keys(str(file), manifest, ["packages"])
        if type(manifest["packages"]) != "dict":
            fail("`packages` of %s has to be an object" % file)
        seen, listed, packages = {}, {}, []
        for name, package in manifest["packages"].items():
            what = "the package `%s` of %s" % (name, file)
            if name[:1] not in _LETTERS.elems() or not _consists_of(name, _LETTERS + _DIGITS + "_-"):
                fail("%s needs a name of lowercase letters, digits, underscores and dashes that starts with a letter" % what)
            if name in _DEVICES:
                fail("%s has the name of a device of Windows" % what)
            crate_name = name.replace("-", "_")
            if crate_name in _STD_CRATES:
                fail("%s has the name of a crate in Rattle's standard library" % what)
            if crate_name in seen:
                fail("%s and `%s` both normalize to the crate name `%s`" % (what, seen[crate_name], crate_name))
            seen[crate_name] = name
            _check_keys(what, package, ["version"], ["from", "path", "sha256", "url"])
            _check_version(what, package["version"])
            _check_source(what, package)
            if "from" in package:
                _check_from(what, package["from"])
            listed[name] = package["version"]
            packages.append((name, package))
        froms = {name: package["from"] for name, package in packages if "from" in package}
        unnamed = [name for name, package in packages if "url" in package and "from" not in package]
        for name, package in packages:
            source = {k: package[k] for k in ["path", "sha256", "url"] if k in package}
            _package(name = name, package = name, program = file, version = package["version"], listed = listed, froms = froms, unnamed = unnamed, **source)
            _names(name = name + _NAMES_REPOSITORY, package = name, program = file, version = package["version"], **source)

    # It depends on these files alone, so the lock file needs no copy of it.
    return mctx.extension_metadata(reproducible = True)

crates = module_extension(
    doc = "Makes a repository of each package that a program's Rattle.json lists, with its crates at `@PACKAGE//CRATE`.",
    implementation = _crates_impl,
    tag_classes = {
        "from_file": tag_class(attrs = {"file": attr.label(doc = "The program's Rattle.json.", mandatory = True)}),
    },
)
