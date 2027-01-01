#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""check.py STD_SRC [--write]

A hand-written Windows twin (`NAME.windows.rt`) or Mac twin (`NAME.arm64-macos.rt`) is a copy of its original (`NAME.rt`)
with a few lines changed. For each pair named in `PAIRS` this checks two things.

1. The public interface is the same. The interface of a file is its text with every function body cut out: the item
   headers and their contracts (`requires`, `ensures`, `spec`, `always`, `ghost`, `panics_only_if`, ...) stay. The two
   interfaces may differ only on the lines of `INTERFACE_DIFFERENCES`, each with its reason, and they have to differ on
   exactly those.
2. Every other difference is listed. The unified diff between the original and the twin is kept in `twins/NAME.diff`;
   a change of the original (new lines, a changed contract) or of the twin that is not in that file fails the check, so
   that whoever changes `env.rt` reads the twin next to it. `--write` writes the files again.

And no file `NAME.arm64-macos.rt` may be missing from `PAIRS`, except `env/consts`, which
`tests/dialect/conditions/targets` compares with rustc."""
import difflib
import os
import re
import sys

PAIRS = {
    "links": ("fs/links.rt", "fs/links.windows.rt"),
    "consts": ("env/consts.rt", "env/consts.windows.rt"),
    "env": ("env.rt", "env.windows.rt"),
    "strings": ("env/strings.rt", "env/strings.windows.rt"),
    "lookup": ("net/lookup.rt", "net/lookup.windows.rt"),
    "settings": ("net/dns/settings.rt", "net/dns/settings.windows.rt"),
    "signal": ("signal.rt", "signal.windows.rt"),
    "control": ("fs/control.rt", "fs/control.windows.rt"),
    "process": ("process.rt", "process.windows.rt"),
    "status": ("process/status.rt", "process/status.windows.rt"),
    "macos-error": ("io/error.rt", "io/error.arm64-macos.rt"),
    "macos-error-texts": ("third_party/llvm_libc/error_texts.rt", "third_party/llvm_libc/error_texts.arm64-macos.rt"),
    "macos-metadata": ("fs/status.rt", "fs/status.arm64-macos.rt"),
    "macos-options": ("fs/options.rt", "fs/options.arm64-macos.rt"),
    "macos-os": ("os.rt", "os.arm64-macos.rt"),
    "macos-signal": ("signal.rt", "signal.arm64-macos.rt"),
    "macos-status": ("process/status.rt", "process/status.arm64-macos.rt"),
}

# What the interfaces of a pair may differ in: (pair, a line of the original, its line in the twin, the reason).
# An empty twin line means the line is gone. Lines that are only comments are not part of an interface.
INTERFACE_DIFFERENCES = {
    "links": [
        ("use crate::fs::system::{PATH_BYTES, USUAL_PATH_BYTES, start_of, to_string, to_unit};",
         "use crate::fs::system::{to_string, to_unit};", "read_link has no buffer of its own"),
        ("use crate::ffi::{OsString, RefOsStr};", "use crate::ffi::OsString;", "read_link makes its answer of a vector"),
        ("use crate::os::fd::checked;", "", "read_link's answer is no count"),
        ("", "use crate::os::windows::{dirs, files};", "read_link asks for the whole target, and canonicalize for the file's name"),
        ("use crate::env;", "", "canonicalize no longer starts from the working directory"),
        ("use crate::path::{PathBuf, RefPath};\nuse crate::vec::Vec;", "use crate::path::PathBuf;", "canonicalize no longer walks the path"),
        ("const MAX_LINKS: u32 = 40;\nconst TOO_MANY_LINKS: i32 = 40;", "", "Windows counts the links"),
        ("#[partial]\n#[never_panics]\nfn push_reversed(pending: &mut Vec<OsString>, path: RefPath<'_>)", "", "canonicalize no longer walks the path"),
    ],
    "process": [
        ("", "use crate::os::windows::streams;", "`exit` keeps all 32 bits of the code"),
    ],
    # This twin is no copy: a status is an exit code there and the word of `wait4` here. What a program can call is equal.
    "status": [
        ("pub struct ExitStatus(i32);", "pub struct ExitStatus(u32);", "an exit code has 32 bits and no sign"),
        ("use core::marker::Model;\nimpl Model for ExitStatus {\n    ghost Value = { ℤ };\n    ghost ExitStatus = { λ word. word };\n}", "", "the model is the word of `wait4`, and an exit code isn't one"),
        ("        ensures { result ≡ specs.exit_status.is_success self.now }\n    {\n        ensures { result ≡ specs.exit_status.code self.now }\n    {", "", "`specs.exit_status` reads the bits of that word: `code` is the byte in bits 8 to 15 there, and all 32 bits on Windows"),
        ("        ensures { result ≡ raw }\n    {\n        ensures { result ≡ self }\n    {", "", "`from_wait` and `wait_word` take and give the code; no contract without the model"),
        ("    pub(crate) fn from_linux_wait(word: i32) -> ExitStatus\n        ensures { result ≡ word }\n    {", "", "there is no `wait4` on Windows, and `child.windows.rt` uses `from_code`"),
        ("", "    pub(crate) fn from_code(code: u32) -> ExitStatus", "`child.windows.rt` makes a status from a code"),
        ("    fn exited(self) -> bool\n        ensures { result ≡ specs.exit_status.has_exited self }\n    {\n    fn signaled(self) -> bool\nfn signal_name(signal: i32) -> &'static str", "", "private; a child on Windows always exits, and no signal ends it"),
        ("struct Raw(i32);\nimpl Debug for Raw {", "struct Inner(u32);\nimpl Debug for Inner {", "private; Rust prints another name around the number"),
    ],
    "consts": [
        ("pub const FAMILY: &str = \"unix\";", "pub const FAMILY: &str = \"windows\";", "the constants of the target"),
        ("pub const OS: &str = \"linux\";", "pub const OS: &str = \"windows\";", "the constants of the target"),
        ("pub const DLL_EXTENSION: &str = \"so\";", "pub const DLL_EXTENSION: &str = \"dll\";", "the constants of the target"),
        ("pub const DLL_PREFIX: &str = \"lib\";", "pub const DLL_PREFIX: &str = \"\";", "the constants of the target"),
        ("pub const DLL_SUFFIX: &str = \".so\";", "pub const DLL_SUFFIX: &str = \".dll\";", "the constants of the target"),
        ("pub const EXE_EXTENSION: &str = \"\";", "pub const EXE_EXTENSION: &str = \"exe\";", "the constants of the target"),
        ("pub const EXE_SUFFIX: &str = \"\";", "pub const EXE_SUFFIX: &str = \".exe\";", "the constants of the target"),
    ],
    "control": [
        ("use crate::fs::{AsPath, File, Metadata, OpenOptions, Permissions};",
         "use crate::fs::{AsPath, File, Metadata, OpenOptions, Permissions, metadata};", "copy asks the size of the target"),
        ("use crate::fs::system::to_unit;", "use crate::fs::system::{to_string, to_unit};", "copy makes the paths that Windows takes"),
    ],
    "signal": [
        ('use core::marker::Model;\nuse core::mem::ManuallyDrop;\nuse crate::os::fd::{AsFd, AsRawFd, BorrowedFd, OwnedFd, RawFd};\nuse crate::os::linux;\nuse crate::thread;\nconst SIG_BLOCK: u32 = 0;\nconst NEW_DESCRIPTOR: u32 = 0xffff_ffff;\nconst SFD_CLOEXEC: u32 = 0x8_0000;', '', 'the signalfd, the signal mask and the check for a started thread are gone'),
        ('', 'use core::sync::atomic::{AtomicU32, Ordering};\nuse crate::os::windows::error::errno_of;\nuse crate::os::windows::kernel32::{GetLastError, SetConsoleCtrlHandler};\nuse crate::sync::futex;\nconst CTRL_C_EVENT: u32 = 0;\nconst CTRL_BREAK_EVENT: u32 = 1;\nconst CTRL_CLOSE_EVENT: u32 = 2;\nstatic WANTED: AtomicU32 = AtomicU32::new(0);\nstatic PENDING: AtomicU32 = AtomicU32::new(0);\nstatic ARRIVALS: AtomicU32 = AtomicU32::new(0);\nstatic NEVER: AtomicU32 = AtomicU32::new(0);\nconst NOT_YET: u32 = 0;\nconst ADDING: u32 = 1;\nconst ADDED: u32 = 2;\nstatic HANDLER: AtomicU32 = AtomicU32::new(NOT_YET);\nfn event_of(signal: Signal) -> Option<u32>\nfn signal_of(event: u32) -> Option<Signal>\nextern "win64" fn on_event(event: u32) -> i32\n#[unconfined]\nfn install() -> io::Result<()>', 'the console handler, its state and the helpers that read it are new'),
        ("pub struct Signals(OwnedFd);\nimpl Model for Signals {\n    ghost Value = { ℕ };\n    ghost Signals = { λ file. file.descriptor };\nimpl Drop for Signals {\n    #[partial]\n    #[never_panics]\n    #[unconfined]\n    fn drop(&mut self);\n}\nimpl AsFd for Signals {\n    fn as_fd(&self) -> BorrowedFd<'_>\n}\nimpl AsRawFd for Signals {\n    fn as_raw_fd(&self) -> RawFd\n}", '#[derive(Drop)]\npub struct Signals {\n    events: u32,', 'a subscription is a set of events, not a descriptor, so there is no `Model`, `Drop` body, `AsFd` or `AsRawFd`'),
        ('        always io { specs.io.Own (specs.signals.IsSubscribing signals.now io.old) io.log }\n        ensures io { specs.signals.Subscribes signals.now io.old io.new result }\n    {\n        always io { specs.io.Own (specs.signals.IsWaiting self.now io.old) io.log }\n        ensures io { (it : specs.signals.IsWaiting self.now io.old io.new) × specs.signals.Gives it.last.call result }\n    {\n        always io { specs.io.Own (specs.linux.Appends (specs.signals.closing self) io.old) io.log }\n        ensures io { specs.signals.Answers (specs.signals.closing self) io.old io.new result }\n    {', '', 'the clauses about the log of Linux system calls do not hold for Windows'),
        ('#[never_panics]\nfn set_of(signals: &[Signal]) -> [u8; 8]\n    ensures value { result ≡ specs.signals.as_bytes (specs.signals.bits signals.now) }\n    ensures allowed { specs.linux.may_start "rt_sigprocmask_block" [ result ] ≡ true }\n{', '', '`set_of` makes the signal mask of Linux and is gone'),
    ],
    "env": [
        ("", "use crate::os::windows::env::{environment, inputs};", "the twin reads `inputs::ensure` and compares names"),
        ("fn after_name(mut name: &[u8], mut entry: &'static [u8]) -> Option<&'static [u8]>", "fn after_name(name: &[u8], entry: &'static [u8]) -> Option<&'static [u8]>", "private; the twin does not walk `name` and `entry` away"),
    ],
    "lookup": [
        ("", "use crate::os::windows::net::{names, resolve};", "the hosts file's place, which names are `localhost`, and the lookup"),
        ("use crate::net::dns::Resolver;", "", "Windows looks up a name, and not the resolver"),
    ],
    "settings": [
        ("use crate::fs;", "", "of_system no longer reads /etc/resolv.conf, and an interface is not named by a file"),
        ("use crate::io::{self, ErrorKind};", "use crate::io;", "ErrorKind was for the missing resolv.conf"),
        ("use crate::net::{IpAddr, Ipv4Addr, SocketAddr, SocketAddrV6, parse};",
         "use crate::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr, SocketAddrV6, parse};", "of_system makes an IPv6 server"),
        ("", "use crate::os::windows::net::resolve;", "of_system asks Windows for the servers"),
        ("use crate::string::String;", "", "index_of_name built a path"),
        ("#[partial]", "", "index_of_name is gone with /sys/class/net"),
        ("#[never_panics]", "", "index_of_name is gone with /sys/class/net"),
        ("#[unconfined]", "", "index_of_name is gone with /sys/class/net"),
        ("fn index_of_name(name: &str) -> Option<u32>", "", "there is no /sys/class/net on Windows"),
    ],
    "strings": [
        ("", "use crate::vec::Vec;", "temp_dir builds a buffer"),
        ("", "use crate::os::windows::env::buffers::next_size;", "temp_dir's buffer grows by `next_size`, which ends"),
        ("", "use crate::os::windows::kernel32::GetTempPathW;", "temp_dir calls GetTempPathW"),
        ("", "use crate::os::windows::wide::from_wide;", "temp_dir turns UTF-16 into UTF-8"),
        ("use crate::fs;", "", "home_dir no longer reads /etc/passwd"),
        ("use crate::os::linux;", "", "home_dir no longer asks getuid"),
        ("#[partial]", "", "listed_home is gone with /etc/passwd"),
        ("", "#[partial]\n#[unconfined]", "temp_dir calls Windows, so it is partial and unconfined, as home_dir is"),
        ("fn listed_home(line: &[u8], user: u32) -> Option<&[u8]>", "", "listed_home is gone with /etc/passwd"),
        ("    rest: Option<&'a [u8]>,", "    rest: &'a [u8],\n    owes: bool,", "private fields of SplitPaths: a list with an empty piece is not the same as an ended one"),
        ("    ghost SplitPaths = { λ rest. specs.env.bytes_of rest };",
         "    ghost SplitPaths = { λ rest owes. specs.env.bytes_of (Some rest) };", "the model of the private fields"),
        ("    ghost next_gives = { specs.iter.Lifted (specs.env.SplitsPaths λ it. it.bytes) };\n"
         "    ghost remaining = { specs.env.splitting_paths λ it. it.bytes };", "",
         "the clauses say that a colon splits a list of paths, which is false on Windows"),
    ],
    # The Mac's twins. No proof reads them, since `contracts` and `theorem` take no ARM64 target. A clause that is false for
    # macOS's numbers is not in them.
    "macos-os": [
        ("", "pub(crate) mod darwin;", "the tables of macOS's numbers"),
        ("pub(crate) const SOCKET_PATH_BYTES: usize = 108;", "pub(crate) const SOCKET_PATH_BYTES: usize = 104;", "macOS's `sockaddr_un`"),
    ],
    "macos-error": [
        ("", "use crate::os::darwin::{darwin_error, named_in_linux};", "an error keeps macOS's number"),
        ("", "    Linux(i32),\n          | types.io-error-Cause.Linux code ↦ specs.io.error_number (Some code)", "private; an error of Linux that macOS has none for"),
        ("    ensures { result ≡ specs.io.described answer λ errno. errno.field-0 }\n{", "", "`described`: an `Errno` has Linux's number, and the error macOS's"),
        ("        ensures { result ≡ specs.io.error_number (Some code) }\n    {", "", "`from_linux`: the same"),
        ("        ensures { result ≡ errno.field-0 }\n    {", "", "`from_errno`: the same"),
        ("    ghost from_gives = { λ errno error. error ≡ errno.field-0 };", "", "`From<Errno>`: the same"),
        ("        ensures { specs.errors.IsKindOf self.now result }\n    {", "", "`kind`: `specs.errors` has the kinds of Linux's numbers"),
        ("        ensures {\n            (specs.io.error_number result ≡ self.now)\n            ⊎ ((result ≡ None) × ((self.now ≡ 2) ⊎ (self.now ≡ 4)))\n        }\n    {", "", "`raw_os_error`: an error of Linux that macOS has none for gives `None`"),
        ("        ensures {\n            (specs.io.error_number result ≡ self.now)\n            ⊎ ((result ≡ None) × ((self.now ≡ 2) ⊎ (self.now ≡ 4)))\n        }\n    {", "", "`linux_error`: Linux's number, not the error's own"),
        ("", "fn kind_here(code: i32) -> ErrorKind", "private; the kind of a number of macOS"),
    ],
    "macos-error-texts": [
        ("pub(crate) const UNKNOWN_ERROR: &str = \"Unknown error\";", "pub(crate) const UNKNOWN_ERROR: &str = \"Unknown error:\";", "as macOS's `strerror` says it"),
    ],
    "macos-metadata": [
        ("", "fn for_program(device: u64) -> u64", "private; macOS's `dev_t`"),
    ],
    "macos-options": [
        ("const O_ASYNC: u32 = 0o20000;\nconst O_DIRECT: u32 = 0o40000;", "use crate::os::darwin::linux_open_flags;", "`linux_open_flags` refuses each flag that Linux lacks, but O_NOFOLLOW_ANY"),
        ("        requires io {\n            (specs.control.are_valid self.now ≡ true)\n            × specs.fs.IsPath (P-AsPath.text path)\n            × specs.fs.MayOpen File-ghosts.allows this-call.ends io.old\n                (specs.control.IsOpenBy self.now (P-AsPath.text path ++ [ 0 ]))\n        }\n        always io { specs.fs.Follows File-ghosts.allows io.log }\n        ensures io {\n            specs.fs.Opens (λ error. error) this-call.ends io.old io.new\n              (specs.control.IsOpenBy self.now (P-AsPath.text path ++ [ 0 ])) result\n        }", "", "`open`: `specs.control` reads the custom flags as Linux's"),
        ("        ensures valid { specs.control.are_valid self.now ≡ true → result ≡ None }\n        ensures may_add { result ≡ None → specs.control.may_add self.now.custom ≡ true }\n    {", "", "`refusal`: the same"),
        ("        requires { specs.control.may_add self.now.custom ≡ true }\n        ensures may_open { specs.fs.may_open result.0 result.1 ≡ true }\n        ensures flags { result.0 ≡ specs.control.flags self.now }\n        ensures mode {\n            result.1 ≡ cond (specs.control.creates self.now || specs.control.needs_mode self.now.custom) self.now.mode 0\n        }\n    {", "", "`for_linux`: the same"),
    ],
    "macos-signal": [
        ("", "use crate::os::darwin::{darwin_signal, linux_signal};", "convert between public Darwin numbers and the Linux numbers used by the runtime"),
        ("", "        ensures value { result ≡ specs.signals.darwin_number self }\n        ensures range { 1 ≤ result × result ≤ 31 }\n    {",
         "`number` returns the Darwin number, in the same range as a signal in a Mac wait status"),
        ("", "    pub fn from_number(number: u32) -> Option<Signal>\n        ensures { (it : _) → (result ≡ Some it) ↔ (specs.signals.darwin_number it ≡ number) }\n    {",
         "`from_number` accepts the public Darwin number"),
        ("", "    fn linux_number(self) -> u32", "the private helper keeps the Linux contract for the signal mask"),
        ("    pub fn from_number(number: u32) -> Option<Signal>", "    fn from_linux_number(number: u32) -> Option<Signal>",
         "the private helper keeps the Linux contract for signals read from the runtime"),
        ("const NEW_DESCRIPTOR: u32 = 0xffff_ffff;\nconst SFD_CLOEXEC: u32 = 0x8_0000;", "const EVFILT_SIGNAL: i16 = -6;\nconst EV_ADD: u16 = 1;",
         "private; macOS has no `signalfd`, and a kqueue takes its place"),
        ("", "#[derive(Clone, Copy)]\n#[repr(C)]\nstruct Event {\n    ident: usize,\n    filter: i16,\n    flags: u16,\n    filter_flags: u32,\n    data: isize,\n    user_data: usize,\n}",
         "private; Darwin's `struct kevent`"),
        ("", "#[system_call = \"kqueue\"]\nunsafe fn raw_kqueue() -> isize;\n#[system_call = \"kevent\"]\nunsafe fn raw_kevent(\n    queue: u32, changes: *const Event, change_count: u32, events: *mut Event, event_count: u32, timeout: *const u8,\n) -> isize;",
         "private; Darwin's own calls"),
        ("        always io { specs.io.Own (specs.signals.IsSubscribing signals.now io.old) io.log }\n        ensures io { specs.signals.Subscribes signals.now io.old io.new result }\n    {", "",
         "`new`: the clauses are about Linux's `signalfd4`"),
        ("        always io { specs.io.Own (specs.signals.IsWaiting self.now io.old) io.log }\n        ensures io { (it : specs.signals.IsWaiting self.now io.old io.new) × specs.signals.Gives it.last.call result }\n    {", "",
         "`wait`: the clauses are about a read of Linux's `signalfd_siginfo`"),
    ],
    "macos-status": [
        ("        ensures { result ≡ word }\n    {", "use crate::os::darwin::darwin_wait_word;", "`from_linux_wait` makes macOS's word of it"),
    ],
}
KEYWORD = re.compile(r"^\s*(pub(\([^)]*\))?\s+)?(const\s+)?(unsafe\s+)?(extern\s+\"[^\"]*\"\s+)?fn\b")

CLAUSE = re.compile(r"^\s*(requires|ensures|always|panics_only_if|spec|ghost)\b")

def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def interface(text):
    """The lines of `text` outside function bodies, comments left out."""
    out = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if KEYWORD.match(line):
            # The header runs to the line that opens the body: a `{` that nothing closes on its line.
            # The braces of a clause over several lines are not the body's.
            clause = 0
            while True:
                out.append(lines[i])
                opened = lines[i].count("{") - lines[i].count("}")
                if clause or CLAUSE.match(lines[i]):
                    clause += opened
                    i += 1
                    continue
                if opened > 0:
                    break
                if lines[i].rstrip().endswith(";"):
                    # A function without a body (`fn drop(&mut self);`): its header ends here.
                    break
                i += 1
            if lines[i].strip() != "{":
                out[-1] = re.sub(r"\s*\{$", "", lines[i])
            depth = lines[i].count("{") - lines[i].count("}")
            while depth > 0:
                i += 1
                depth += lines[i].count("{") - lines[i].count("}")
        elif line.strip() and not line.strip().startswith("//"):
            out.append(line)
        i += 1
    return out


def main():
    std = sys.argv[1]
    write = "--write" in sys.argv
    here = os.path.dirname(os.path.abspath(__file__))
    bad = []
    for folder, _, files in os.walk(std):
        for file in files:
            path = os.path.relpath(os.path.join(folder, file), std).replace(os.sep, "/")
            if path.endswith(".arm64-macos.rt") and path != "env/consts.arm64-macos.rt" and path not in [twin for _, twin in PAIRS.values()]:
                bad.append(f"{path} isn't in PAIRS")
    for name, (original, twin) in PAIRS.items():
        a, b = read(os.path.join(std, original)), read(os.path.join(std, twin))
        # 1. The interface.
        ia, ib = interface(a), interface(b)
        allowed = INTERFACE_DIFFERENCES.get(name, [])
        differ = [l for l in difflib.unified_diff(ia, ib, lineterm="", n=0)
                  if l[:1] in "+-" and l[:3] not in ("+++", "---")]
        expected = []
        for before, after, _why in allowed:
            expected += [("-" + x) for x in before.split("\n") if x] + [("+" + x) for x in after.split("\n") if x]
        if sorted(differ) != sorted(expected):
            extra = [l for l in differ if l not in expected]
            missing = [l for l in expected if l not in differ]
            bad.append(f"{twin}: the interface differs from {original} on lines that are not allowed {extra}, "
                       f"or lacks allowed ones {missing}")
        # 2. The diff.
        diff = "".join(l.rstrip() + "\n"
                       for l in difflib.unified_diff(a.splitlines(), b.splitlines(), original, twin, lineterm="", n=1))
        path = os.path.join(here, name + ".diff")
        if write:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(diff)
        elif read(path) != diff:
            bad.append(f"{twin} or {original} changed: the difference between them is not twins/{name}.diff any more "
                       "(read it, then --write)")
    for message in bad:
        print(message)
    if not bad:
        print("twins: the interfaces are the same but for the listed lines, "
              "and the differences are those of twins/*.diff")
    sys.exit(1 if bad else 0)


main()
