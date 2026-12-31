# Safe functions that have a `requires`

A build without proofs checks no `requires`. This list says, for each safe function that the library exports with
one, what a call that breaks it can do there. It is for the crates `core`, `alloc`, `std`, `global`, `heap`, `os` and
`access`, and for [issue 123](https://github.com/rattle-foundation/rattle/issues/123).

- **Checked at run time**: the build calls something that tests the condition and panics, or no caller can break
  it.
- **Wrong value or panic**: it is not tested, and memory stays safe.
- **Unchecked**: it is not tested, and breaking it can corrupt memory. Where it says "?", we are in doubt and count
  it here.

What a condition protects was decided by reading the function, or for `os::linux` by the rule of
`generate-linux-checks.py` and the tests in `logic/linux/signatures`. No call was run to show it. The bodies read are
those for x86-64 Linux; a build for Windows has the same names. A crate that has checks, as each crate that you build
without proofs does, calls the twins that test a bound. With `--unchecked`, and for calls inside the library, nothing
here is tested, and the classes don't hold: a buffer that is too short, for one, lets Linux write past its end.

A name is the one that `rattle contract-list` gives, where `impl-Slots-T::put` is `put` in an `impl` of `Slots<T>`.
`tests/unproved/requires_list.sh` fails if a function with a `requires` is missing here, or if one that is listed is
gone.

## Checked at run time

os::linux: all that the contract asks is a length, a string's end or an optional buffer, and the twin in
`std::os::linux::unproved` tests it.

- `std::os::linux::access`
- `std::os::linux::adjtimex`
- `std::os::linux::bind`
- `std::os::linux::cachestat`
- `std::os::linux::capget`
- `std::os::linux::chdir`
- `std::os::linux::chmod`
- `std::os::linux::chown`
- `std::os::linux::chroot`
- `std::os::linux::clock_adjtime`
- `std::os::linux::clock_settime`
- `std::os::linux::connect`
- `std::os::linux::copy_file_range`
- `std::os::linux::epoll_wait`
- `std::os::linux::faccessat`
- `std::os::linux::faccessat2`
- `std::os::linux::fchmodat`
- `std::os::linux::fchmodat2`
- `std::os::linux::fchownat`
- `std::os::linux::file_getattr`
- `std::os::linux::file_setattr`
- `std::os::linux::fremovexattr`
- `std::os::linux::fsetxattr`
- `std::os::linux::fstat`
- `std::os::linux::fstatfs`
- `std::os::linux::futimesat`
- `std::os::linux::getcpu`
- `std::os::linux::getcwd`
- `std::os::linux::getdents`
- `std::os::linux::getdents64`
- `std::os::linux::getgroups`
- `std::os::linux::getrandom`
- `std::os::linux::getresgid`
- `std::os::linux::getresuid`
- `std::os::linux::getrusage`
- `std::os::linux::gettimeofday`
- `std::os::linux::getxattrat`
- `std::os::linux::inotify_add_watch`
- `std::os::linux::lchown`
- `std::os::linux::link`
- `std::os::linux::linkat`
- `std::os::linux::lremovexattr`
- `std::os::linux::lsetxattr`
- `std::os::linux::lstat`
- `std::os::linux::mkdir`
- `std::os::linux::mkdirat`
- `std::os::linux::mq_getsetattr`
- `std::os::linux::mq_timedreceive`
- `std::os::linux::mq_timedsend`
- `std::os::linux::mq_unlink`
- `std::os::linux::msgsnd`
- `std::os::linux::nanosleep`
- `std::os::linux::newfstatat`
- `std::os::linux::pipe`
- `std::os::linux::pipe2`
- `std::os::linux::readlink`
- `std::os::linux::readlinkat`
- `std::os::linux::removexattr`
- `std::os::linux::removexattrat`
- `std::os::linux::rename`
- `std::os::linux::renameat`
- `std::os::linux::rmdir`
- `std::os::linux::sched_getaffinity`
- `std::os::linux::sched_getattr`
- `std::os::linux::sched_getparam`
- `std::os::linux::sched_rr_get_interval`
- `std::os::linux::semop`
- `std::os::linux::semtimedop`
- `std::os::linux::sendfile`
- `std::os::linux::setdomainname`
- `std::os::linux::sethostname`
- `std::os::linux::settimeofday`
- `std::os::linux::setxattr`
- `std::os::linux::setxattrat`
- `std::os::linux::stat`
- `std::os::linux::statfs`
- `std::os::linux::statx`
- `std::os::linux::symlink`
- `std::os::linux::symlinkat`
- `std::os::linux::time`
- `std::os::linux::timerfd_gettime`
- `std::os::linux::timerfd_settime`
- `std::os::linux::times`
- `std::os::linux::truncate`
- `std::os::linux::uname`
- `std::os::linux::unlink`
- `std::os::linux::unlinkat`
- `std::os::linux::utime`
- `std::os::linux::utimensat`
- `std::os::linux::utimes`

os::linux: the twin tests the lengths. The one `may_pass` condition is on a number that the wrapper passes itself,
so no caller can break it.

- `std::os::linux::accept`
- `std::os::linux::accept4`
- `std::os::linux::getpeername`
- `std::os::linux::getsockname`
- `std::os::linux::lsm_list_modules`

The compiler calls a twin that tests the bound (`compiler/elaborate/src/walk/calls/twins.rt`).

- `alloc::vec::at`
- `alloc::vec::at_mut`
- `alloc::vec::block::impl-Slots-T::put`
- `alloc::vec::block::impl-Slots-T::try_grow`
- `alloc::vec::gap::impl-Gap-T-A::drop_first`
- `alloc::vec::gap::impl-Gap-T-A::first_mut`
- `alloc::vec::gap::impl-Gap-T-A::keep_first`
- `core::slice::arrays::chunk_at_mut`
- `core::slice::arrays::copy_chunk_at`
- `core::slice::copying::copy_run`
- `core::slice::patterns::middle`
- `core::slice::patterns::middle_mut`
- `core::slice::patterns::split_first_mut`
- `core::slice::patterns::split_last_mut`
- `core::slice::slots::clone_from`
- `core::slice::slots::copy_from`
- `core::slice::slots::move_from`
- `core::slice::slots::move_within`

A call of `SliceIndex::index` goes to `checked_subslice`, which tests the range and, for a `str`, the character
boundary.

- `core::slice::bounds::impl-SliceIndex-a-T-for-Bounds::index`
- `core::slice::bounds::impl-SliceIndex-a-mut-T-for-Bounds::index`
- `core::slice::index::SliceIndex::index`
- `core::slice::index::impl-SliceIndex-a-T-for-Range-usize::index`
- `core::slice::index::impl-SliceIndex-a-T-for-RangeFrom-usize::index`
- `core::slice::index::impl-SliceIndex-a-T-for-RangeFull::index`
- `core::slice::index::impl-SliceIndex-a-T-for-RangeInclusive-usize::index`
- `core::slice::index::impl-SliceIndex-a-T-for-RangeTo-usize::index`
- `core::slice::index::impl-SliceIndex-a-T-for-RangeToInclusive-usize::index`
- `core::slice::index::impl-SliceIndex-a-T-for-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-Range-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-RangeFrom-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-RangeFull::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-RangeInclusive-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-RangeTo-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-RangeToInclusive-usize::index`
- `core::slice::index::impl-SliceIndex-a-mut-T-for-usize::index`
- `core::str::bounds::impl-SliceIndex-a-str-for-Bound-usize-Bound-usize::index`
- `core::str::index::impl-SliceIndex-a-str-for-Range-usize::index`
- `core::str::index::impl-SliceIndex-a-str-for-RangeFrom-usize::index`
- `core::str::index::impl-SliceIndex-a-str-for-RangeFull::index`
- `core::str::index::impl-SliceIndex-a-str-for-RangeInclusive-usize::index`
- `core::str::index::impl-SliceIndex-a-str-for-RangeTo-usize::index`
- `core::str::index::impl-SliceIndex-a-str-for-RangeToInclusive-usize::index`

## Wrong value or panic, memory stays safe

os::linux: what stays untested restricts flags, kinds, ids, or what a buffer holds that Linux only reads. Linux
writes no more than the tested lengths allow.

- `std::os::linux::clock_getres`
- `std::os::linux::clock_gettime`
- `std::os::linux::clock_nanosleep`
- `std::os::linux::close_range_cloexec`
- `std::os::linux::epoll_ctl_add`
- `std::os::linux::epoll_ctl_del`
- `std::os::linux::epoll_ctl_mod`
- `std::os::linux::epoll_pwait`
- `std::os::linux::epoll_pwait2`
- `std::os::linux::fgetxattr`
- `std::os::linux::flistxattr`
- `std::os::linux::flock`
- `std::os::linux::getxattr`
- `std::os::linux::kcmp_file`
- `std::os::linux::landlock_add_rule_net_port`
- `std::os::linux::landlock_add_rule_path_beneath`
- `std::os::linux::landlock_create_ruleset`
- `std::os::linux::landlock_restrict_self`
- `std::os::linux::lgetxattr`
- `std::os::linux::listmount`
- `std::os::linux::listxattr`
- `std::os::linux::listxattrat`
- `std::os::linux::llistxattr`
- `std::os::linux::lsm_get_self_attr`
- `std::os::linux::memfd_create`
- `std::os::linux::mknod`
- `std::os::linux::mknodat`
- `std::os::linux::mq_open`
- `std::os::linux::msgget`
- `std::os::linux::msgrcv`
- `std::os::linux::open`
- `std::os::linux::openat`
- `std::os::linux::openat2`
- `std::os::linux::pidfd_open`
- `std::os::linux::poll`
- `std::os::linux::ppoll`
- `std::os::linux::recvfrom`
- `std::os::linux::renameat2`
- `std::os::linux::sched_setaffinity`
- `std::os::linux::sendto`
- `std::os::linux::setpriority`
- `std::os::linux::signalfd4`
- `std::os::linux::socket`
- `std::os::linux::socketpair`
- `std::os::linux::splice`
- `std::os::linux::statmount`
- `std::os::linux::syslog_read_all`
- `std::os::linux::syslog_size_buffer`
- `std::os::linux::tee`

The contract speaks of the callback: its own precondition, or that it keeps a key. The function calls it and relies
on nothing else for memory.

- `core::array::from_fn`
- `core::array::impl-T-N::map`
- `core::cell::keyed_ref_cell::impl-KeyedRefCell-T::try_with`
- `core::cell::keyed_ref_cell::impl-KeyedRefCell-T::with`
- `core::iter::iterator::Iterator::all`
- `core::iter::iterator::Iterator::any`
- `core::iter::iterator::Iterator::find`
- `core::iter::iterator::Iterator::find_map`
- `core::iter::iterator::Iterator::fold`
- `core::iter::iterator::Iterator::for_each`
- `core::iter::iterator::Iterator::position`
- `core::iter::iterator::Iterator::try_fold`
- `core::iter::iterator::Iterator::try_for_each`
- `core::iter::traits::DoubleEndedIterator::rfind`
- `core::iter::traits::DoubleEndedIterator::rfold`
- `core::iter::traits::DoubleEndedIterator::try_rfold`
- `core::num::impl-bool::ok_or_else`
- `core::num::impl-bool::then`
- `core::object::calls::impl-Fn-A-for-a-dyn-Fn-A-Output-R-Unconditional-Drop-Send-Sync-b::call`
- `core::object::calls::impl-Fn-A-for-a-dyn-Fn-A-Output-R-Unconditional-Drop-Send-b::call`
- `core::object::calls::impl-Fn-A-for-a-dyn-Fn-A-Output-R-Unconditional-Drop-Sync-b::call`
- `core::object::calls::impl-Fn-A-for-a-dyn-Fn-A-Output-R-Unconditional-Drop-b::call`
- `core::object::calls::impl-FnMut-A-for-a-mut-dyn-FnMut-A-Output-R-Unconditional-Drop-Send-Sync-b::call_mut`
- `core::object::calls::impl-FnMut-A-for-a-mut-dyn-FnMut-A-Output-R-Unconditional-Drop-Send-b::call_mut`
- `core::object::calls::impl-FnMut-A-for-a-mut-dyn-FnMut-A-Output-R-Unconditional-Drop-Sync-b::call_mut`
- `core::object::calls::impl-FnMut-A-for-a-mut-dyn-FnMut-A-Output-R-Unconditional-Drop-b::call_mut`
- `core::object::shim::FnOnce::call_once`
- `core::object::shim::impl-FnOnce-Arguments-for-F::call_once`
- `core::ops::Fn::call`
- `core::ops::FnMut::call_mut`
- `core::ops::FnOnce::call_once`
- `core::ops::impl-Fn-Arguments-for-a-F::call`
- `core::ops::impl-FnMut-Arguments-for-F::call_mut`
- `core::ops::impl-FnMut-Arguments-for-a-mut-F::call_mut`
- `core::ops::impl-FnOnce-Arguments-for-F::call_once`
- `core::option::defaulting::impl-Option-T::map_or_default`
- `core::option::impl-Option-T-3::and_then`
- `core::option::impl-Option-T-3::inspect`
- `core::option::impl-Option-T-3::is_none_or`
- `core::option::impl-Option-T-3::is_some_and`
- `core::option::impl-Option-T-3::map`
- `core::option::impl-Option-T-3::map_or`
- `core::option::impl-Option-T-3::map_or_else`
- `core::option::impl-Option-T-3::ok_or_else`
- `core::option::impl-Option-T-3::or_else`
- `core::option::impl-Option-T-3::unwrap_or_else`
- `core::option::impl-Option-T-4::filter`
- `core::option::impl-Option-T-4::get_or_insert_with`
- `core::ptr::addresses::impl-const-T-2::map_addr`
- `core::ptr::addresses::impl-mut-T::map_addr`
- `core::result::defaulting::impl-Result-T-E::map_or_default`
- `core::result::impl-Result-T-E::and_then`
- `core::result::impl-Result-T-E::inspect`
- `core::result::impl-Result-T-E::inspect_err`
- `core::result::impl-Result-T-E::is_err_and`
- `core::result::impl-Result-T-E::is_ok_and`
- `core::result::impl-Result-T-E::map`
- `core::result::impl-Result-T-E::map_err`
- `core::result::impl-Result-T-E::map_or`
- `core::result::impl-Result-T-E::map_or_else`
- `core::result::impl-Result-T-E::or_else`
- `core::result::impl-Result-T-E::unwrap_or_else`
- `core::slice::sort::impl-MutSlice-a-T::select_nth_unstable_by`
- `core::slice::sort::impl-MutSlice-a-T::select_nth_unstable_by_key`
- `core::slice::sort::impl-MutSlice-a-T::sort_unstable_by`
- `core::slice::sort::impl-MutSlice-a-T::sort_unstable_by_key`
- `core::sync::set_once::impl-SetOnce-T::set_with`
- `std::panic::catch_unwind`
- `std::slice::sort::Sort::sort_by`
- `std::slice::sort::Sort::sort_by_cached_key`
- `std::slice::sort::Sort::sort_by_key`
- `std::sync::keyed_mutex::impl-KeyedMutex-T::with`
- `std::thread::builder::impl-Builder::spawn`
- `std::thread::builder::impl-Builder::spawn_scoped`
- `std::thread::join`
- `std::thread::join_with_stack`
- `std::thread::scoped::impl-Scope-env::defer`
- `std::thread::scoped::impl-Scope-env::defer_without_panics`
- `std::thread::scoped::impl-Scope-env::spawn`
- `std::thread::scoped::impl-Scope-env::spawn_with_stack`
- `std::thread::scoped::scope`
- `std::thread::spawn`
- `std::thread::spawn_detached`
- `std::thread::spawn_detached_with_stack`
- `std::thread::spawn_with_stack`

It frees a container that should be empty, so whatever is left leaks.

- `alloc::vec::impl-Vec-T-A::destroy_empty`
- `std::collections::btree_map::impl-BTreeMap-K-V::destroy_empty`
- `std::collections::hash_map::map::impl-HashMap-K-V-S::destroy_empty`
- `std::collections::linked_list::impl-LinkedList-T::destroy_empty`
- `std::collections::vec_deque::impl-VecDeque-T::destroy_empty`

What the contract speaks of is a ghost value or a proof, with no effect at run time.

- `core::algebra::impl-Element-A::exchange`
- `core::algebra::impl-Element-A::join`
- `core::algebra::impl-Element-A::split`
- `core::algebra::impl-Element-Halves::advance`
- `core::algebra::impl-Element-Halves::update`
- `core::future::Future::finish`
- `core::future::references::impl-Future-for-PinDyn-D::finish`
- `core::future::references::impl-Future-for-a-mut-F::finish`
- `core::future::references::impl-Future-for-a-pin-mut-F::finish`
- `core::future::sources::impl-Future-for-Pending-T::finish`
- `core::future::sources::impl-Future-for-PollFn-F::finish`
- `core::future::sources::impl-Future-for-Ready-T::finish`

A wrong argument gives a wrong value or keeps a wrong one.

- `core::cell::keyed_cell::impl-KeyedCell-T::replace`
- `core::num::impl-f64::sqrt`
- `core::slice::disjoint::GetDisjointMutIndex::span`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-Range-usize::narrow`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-Range-usize::span`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-RangeInclusive-usize::narrow`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-RangeInclusive-usize::span`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-usize::span`
- `core::sync::keyed_once::impl-KeyedOnce-K-T::set`

It asks for an order that the comparison serves. The indexes don't depend on what it answers.

- `core::slice::sort::heap::sort_heap`
- `core::slice::sort::order::Order::is_less`
- `core::slice::sort::order::impl-Order-T-for-By-a-T-F::is_less`
- `core::slice::sort::order::impl-Order-T-for-ByKey-a-T-F-K::is_less`
- `core::slice::sort::order::impl-Order-T-for-ByLooseOrd::is_less`
- `core::slice::sort::order::impl-Order-T-for-ByOrd::is_less`

It asks what a program may do with files and sockets, or what a system call is given. Linux checks the lengths that
it gets.

- `std::fs::create::impl-File::create_dir`
- `std::fs::file::impl-File::create`
- `std::fs::file::impl-File::open`
- `std::fs::file::impl-Logged-for-File::metadata`
- `std::fs::file::impl-Logged-for-File::position`
- `std::fs::file::impl-Logged-for-File::read`
- `std::fs::file::impl-Logged-for-File::read_at`
- `std::fs::file::impl-Logged-for-File::read_entries`
- `std::fs::file::impl-Logged-for-File::seek_to`
- `std::fs::file::impl-Logged-for-File::seek_to_end`
- `std::fs::file::impl-Logged-for-File::set_len`
- `std::fs::file::impl-Logged-for-File::sync_all`
- `std::fs::file::impl-Logged-for-File::sync_data`
- `std::fs::file::impl-Logged-for-File::write`
- `std::fs::file::impl-Logged-for-File::write_at`
- `std::fs::logged::Logged::metadata`
- `std::fs::logged::Logged::position`
- `std::fs::logged::Logged::read`
- `std::fs::logged::Logged::read_at`
- `std::fs::logged::Logged::read_entries`
- `std::fs::logged::Logged::seek_to`
- `std::fs::logged::Logged::seek_to_end`
- `std::fs::logged::Logged::set_len`
- `std::fs::logged::Logged::sync_all`
- `std::fs::logged::Logged::sync_data`
- `std::fs::logged::Logged::write`
- `std::fs::logged::Logged::write_at`
- `std::fs::logged::stream::access::impl-Stream-AnyAccess::into_inner`
- `std::fs::logged::stream::access::impl-Stream-AnyAccess::new`
- `std::fs::logged::stream::impl-Stream-AnyPrint::into_inner`
- `std::fs::logged::stream::impl-Stream-AnyPrint::new`
- `std::fs::logged::stream::impl-Stream-AnyRead::into_inner`
- `std::fs::logged::stream::impl-Stream-AnyRead::new`
- `std::fs::logged::stream::impl-Stream-AnyScan::into_inner`
- `std::fs::logged::stream::impl-Stream-AnyScan::new`
- `std::fs::logged::stream::impl-Stream-AnyWrite::into_inner`
- `std::fs::logged::stream::impl-Stream-AnyWrite::new`
- `std::fs::metadata::impl-File::metadata_of`
- `std::fs::options::impl-OpenOptions::open`
- `std::fs::remove::impl-File::remove`
- `std::fs::remove::impl-File::remove_dir`
- `std::fs::rename::impl-File::rename`
- `std::io::messages::receive_message`
- `std::io::messages::send_message`
- `std::io::read`
- `std::io::session::impl-StdinSession::read`
- `std::io::session::impl-StdoutSession::write`
- `std::io::session::stdin_session`
- `std::io::session::stdout_session`
- `std::io::vectored::read_vectored_with`
- `std::io::vectored::write_vectored_with`
- `std::io::write`

It asks for a discipline with locks, and breaking it can deadlock.

- `std::sync::mutex::condvar::impl-Condvar::wait`
- `std::sync::mutex::condvar::impl-Condvar::wait_while`
- `std::sync::mutex::condvar::timed::impl-Condvar::wait_timeout`
- `std::sync::mutex::condvar::timed::impl-Condvar::wait_timeout_while`
- `std::sync::promise::Branded::run`
- `std::sync::promise::with_brand`

## Unchecked: breaking it can corrupt memory

os::linux: the handle's room is a number inside the buffer, which `may_start` bounds and nothing tests.

- `std::os::linux::name_to_handle_at`

os::linux: the caller passes the address that Linux writes to as a number, which `may_pass` asks to be 0.

- `std::os::linux::accept4_no_address`
- `std::os::linux::recvfrom_no_address`

os::linux: the caller passes the command or option number, which `may_pass` fixes and nothing tests. Other commands
write through an argument.

- `std::os::linux::fcntl_add_seals`
- `std::os::linux::fcntl_dupfd`
- `std::os::linux::fcntl_dupfd_cloexec`
- `std::os::linux::fcntl_get_seals`
- `std::os::linux::fcntl_getfd`
- `std::os::linux::fcntl_getfl`
- `std::os::linux::fcntl_getlk`
- `std::os::linux::fcntl_getpipe_sz`
- `std::os::linux::fcntl_ofd_getlk`
- `std::os::linux::fcntl_ofd_setlk`
- `std::os::linux::fcntl_ofd_setlkw`
- `std::os::linux::fcntl_setfd`
- `std::os::linux::fcntl_setlk`
- `std::os::linux::fcntl_setlkw`
- `std::os::linux::fcntl_setpipe_sz`
- `std::os::linux::ioctl_ficlone`
- `std::os::linux::ioctl_fionbio`
- `std::os::linux::ioctl_fionread`
- `std::os::linux::ioctl_tcgets`
- `std::os::linux::ioctl_tiocgwinsz`
- `std::os::linux::ioctl_tiocoutq`
- `std::os::linux::keyctl_get_keyring_id`
- `std::os::linux::keyctl_read`
- `std::os::linux::msgctl_rmid`
- `std::os::linux::msgctl_stat`
- `std::os::linux::prctl_get_dumpable`
- `std::os::linux::prctl_get_name`
- `std::os::linux::prctl_get_no_new_privs`
- `std::os::linux::prctl_set_dumpable`
- `std::os::linux::prctl_set_name`
- `std::os::linux::prctl_set_no_new_privs`
- `std::os::linux::quotactl_fd_get_user`
- `std::os::linux::quotactl_get_user`
- `std::os::linux::semctl_getval`
- `std::os::linux::semctl_rmid`
- `std::os::linux::semctl_setval`
- `std::os::linux::semctl_stat`

os::linux: the caller passes level and option. For some options, such as `SO_GET_FILTER`, Linux counts the length in
other units and writes past the buffer.

- `std::os::linux::getsockopt_broadcast`
- `std::os::linux::getsockopt_error`
- `std::os::linux::getsockopt_ip_multicast_loop`
- `std::os::linux::getsockopt_ip_multicast_ttl`
- `std::os::linux::getsockopt_ip_ttl`
- `std::os::linux::getsockopt_ipv6_multicast_hops`
- `std::os::linux::getsockopt_ipv6_multicast_loop`
- `std::os::linux::getsockopt_ipv6_unicast_hops`
- `std::os::linux::getsockopt_ipv6_v6only`
- `std::os::linux::getsockopt_keepalive`
- `std::os::linux::getsockopt_keepcnt`
- `std::os::linux::getsockopt_keepidle`
- `std::os::linux::getsockopt_keepintvl`
- `std::os::linux::getsockopt_linger`
- `std::os::linux::getsockopt_nodelay`
- `std::os::linux::getsockopt_peercred`
- `std::os::linux::getsockopt_quickack`
- `std::os::linux::getsockopt_rcvbuf`
- `std::os::linux::getsockopt_rcvtimeo`
- `std::os::linux::getsockopt_reuseaddr`
- `std::os::linux::getsockopt_reuseport`
- `std::os::linux::getsockopt_rto_max_ms`
- `std::os::linux::getsockopt_rto_min_us`
- `std::os::linux::getsockopt_sndbuf`
- `std::os::linux::getsockopt_sndtimeo`
- `std::os::linux::getsockopt_tcp_info`
- `std::os::linux::getsockopt_type`
- `std::os::linux::getsockopt_user_timeout`

os::linux: the sets have 128 bytes, and nothing tests that the number of descriptors is 1024.

- `std::os::linux::pselect6`
- `std::os::linux::select`

It asks its callback to leave every slot full. A callback that does not leaves the items uninitialized.

- `core::slice::slots::with_slots`

The twin tests the index or the length. Nothing tests that the slots it asks for are full.

- `alloc::vec::block::impl-Slots-T-2::into_vec`
- `alloc::vec::block::impl-Slots-T-2::take`
- `alloc::vec::block::impl-Slots-T::at`
- `alloc::vec::block::impl-Slots-T::at_mut`

It asks that the slot is full, and nothing tests that.

- `core::slice::slots::values`
- `core::slice::slots::values_mut`
- `core::slot::impl-Slot-T-2::clear`
- `core::slot::impl-Slot-T-2::take`
- `core::slot::impl-Slot-T::get`
- `core::slot::impl-Slot-T::get_mut`
- `core::slot::take_array`

No bound is tested.

- `alloc::vec::copying::extend_from_own`
- `core::patterns::take`
- `core::patterns::take_several`
- `core::slice::sort::heap::greater_child`
- `core::slice::sort::heap::sift_down`
- `core::slice::sort::stable::sort_stably`

No bound is tested. A crate with checks, which is each crate that you build yourself, gets another method of this
name, which panics.

- `core::slice::impl-MutSlice-a-T::split_at_mut`
- `core::slice::impl-RefSlice-a-T::split_at`

The free form of an index, with no bound tested.

- `core::slice::impl-MutSlice-a-T-3::index_mut`
- `core::slice::impl-RefSlice-a-T::index`

It indexes a part without a test, so an empty part gives a reference outside it.

- `core::slice::disjoint::GetDisjointMutIndex::narrow`
- `core::slice::disjoint::impl-GetDisjointMutIndex-a-T-for-usize::narrow`

A size above the allocator's largest indexes outside its table of bins.

- `heap::allocate`

## Unchecked: breaking it can corrupt memory (?)

os::linux: for an unknown version in the header, Linux writes into the first buffer, which is a shared slice.

- `std::os::linux::capset`

os::linux: the caller passes level and option. No option that writes memory is known to us here, but we did not
check them all.

- `std::os::linux::setsockopt_broadcast`
- `std::os::linux::setsockopt_ip_add_membership`
- `std::os::linux::setsockopt_ip_drop_membership`
- `std::os::linux::setsockopt_ip_multicast_loop`
- `std::os::linux::setsockopt_ip_multicast_ttl`
- `std::os::linux::setsockopt_ip_ttl`
- `std::os::linux::setsockopt_ipv6_add_membership`
- `std::os::linux::setsockopt_ipv6_drop_membership`
- `std::os::linux::setsockopt_ipv6_multicast_hops`
- `std::os::linux::setsockopt_ipv6_multicast_loop`
- `std::os::linux::setsockopt_ipv6_unicast_hops`
- `std::os::linux::setsockopt_ipv6_v6only`
- `std::os::linux::setsockopt_keepalive`
- `std::os::linux::setsockopt_keepcnt`
- `std::os::linux::setsockopt_keepidle`
- `std::os::linux::setsockopt_keepintvl`
- `std::os::linux::setsockopt_linger`
- `std::os::linux::setsockopt_nodelay`
- `std::os::linux::setsockopt_quickack`
- `std::os::linux::setsockopt_rcvbuf`
- `std::os::linux::setsockopt_rcvtimeo`
- `std::os::linux::setsockopt_reuseaddr`
- `std::os::linux::setsockopt_reuseport`
- `std::os::linux::setsockopt_rto_max_ms`
- `std::os::linux::setsockopt_rto_min_us`
- `std::os::linux::setsockopt_sndbuf`
- `std::os::linux::setsockopt_sndtimeo`
- `std::os::linux::setsockopt_user_timeout`

os::linux: it can change a limit that the runtime may rely on.

- `std::os::linux::prlimit64`

An alignment that is no power of two goes on to the allocator that the program links, which we did not read.

- `alloc::alloc::allocate_bytes`
- `alloc::alloc::try_allocate_bytes`
- `core::alloc::allocator::Allocator::allocate`
- `core::alloc::allocator::Allocator::allocate_zeroed`
- `global::extern-allocate`
- `global::extern-allocate_zeroed`

A place beyond the number's room may overflow its fixed arrays.

- `core::str::print_float::rounded::impl-Magnitude::spell_rounded`
