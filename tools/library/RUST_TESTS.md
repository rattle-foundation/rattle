# The tests of Rust's library, run with ours

Written by `rust_tests.py` from the tests of Rust 1.98.0. Don't edit it.

| File | Passes | Fails | Doesn't build | Left out |
|---|---|---|---|---|
| `alloctests/tests/arc` | 5 | 1 | 3 | 7 |
| `alloctests/tests/autotraits` | 1 | 0 | 1 | 3 |
| `alloctests/tests/borrow` | 2 | 0 | 3 | 1 |
| `alloctests/tests/boxed` | 2 | 1 | 1 | 2 |
| `alloctests/tests/c_str` | 1 | 0 | 0 | 0 |
| `alloctests/tests/c_str2` | 12 | 0 | 7 | 1 |
| `alloctests/tests/collections/binary_heap` | 22 | 2 | 0 | 10 |
| `alloctests/tests/collections/eq_diff_len` | 7 | 0 | 0 | 0 |
| `alloctests/tests/cow_str` | 2 | 1 | 2 | 0 |
| `alloctests/tests/fmt` | 8 | 0 | 0 | 0 |
| `alloctests/tests/misc_tests` | 10 | 0 | 1 | 0 |
| `alloctests/tests/rc` | 38 | 1 | 12 | 12 |
| `alloctests/tests/slice` | 99 | 3 | 4 | 1 |
| `alloctests/tests/str` | 107 | 3 | 5 | 18 |
| `alloctests/tests/string` | 51 | 1 | 1 | 7 |
| `alloctests/tests/sync` | 32 | 0 | 9 | 2 |
| `alloctests/tests/task` | 1 | 0 | 0 | 1 |
| `alloctests/tests/vec` | 112 | 16 | 1 | 24 |
| `alloctests/tests/vec_deque` | 66 | 2 | 0 | 37 |
| `coretests/tests/alloc` | 4 | 0 | 2 | 0 |
| `coretests/tests/any` | 5 | 0 | 2 | 1 |
| `coretests/tests/array` | 21 | 2 | 1 | 17 |
| `coretests/tests/ascii` | 19 | 0 | 1 | 4 |
| `coretests/tests/atomic` | 41 | 0 | 0 | 1 |
| `coretests/tests/bool` | 2 | 0 | 0 | 2 |
| `coretests/tests/cell` | 27 | 0 | 8 | 4 |
| `coretests/tests/char` | 24 | 0 | 0 | 10 |
| `coretests/tests/clone` | 2 | 0 | 1 | 5 |
| `coretests/tests/cmp` | 16 | 0 | 0 | 1 |
| `coretests/tests/convert` | 0 | 0 | 1 | 1 |
| `coretests/tests/ffi/cstr` | 2 | 0 | 0 | 2 |
| `coretests/tests/fmt/builders` | 1 | 0 | 0 | 40 |
| `coretests/tests/fmt/float` | 5 | 0 | 0 | 0 |
| `coretests/tests/fmt/mod` | 5 | 0 | 4 | 3 |
| `coretests/tests/fmt/num` | 10 | 0 | 0 | 0 |
| `coretests/tests/hash/mod` | 2 | 0 | 0 | 2 |
| `coretests/tests/hint` | 1 | 0 | 0 | 1 |
| `coretests/tests/intrinsics` | 1 | 0 | 2 | 10 |
| `coretests/tests/iter/adapters/chain` | 10 | 0 | 0 | 4 |
| `coretests/tests/iter/adapters/cloned` | 3 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/copied` | 1 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/cycle` | 1 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/enumerate` | 7 | 0 | 0 | 2 |
| `coretests/tests/iter/adapters/filter` | 4 | 0 | 0 | 2 |
| `coretests/tests/iter/adapters/filter_map` | 4 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/flat_map` | 4 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/flatten` | 4 | 1 | 0 | 8 |
| `coretests/tests/iter/adapters/fuse` | 5 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/inspect` | 2 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/map` | 2 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/peekable` | 9 | 0 | 2 | 4 |
| `coretests/tests/iter/adapters/scan` | 1 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/skip` | 9 | 0 | 0 | 3 |
| `coretests/tests/iter/adapters/skip_while` | 3 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/step_by` | 8 | 1 | 0 | 1 |
| `coretests/tests/iter/adapters/take` | 6 | 0 | 1 | 3 |
| `coretests/tests/iter/adapters/take_while` | 2 | 0 | 0 | 0 |
| `coretests/tests/iter/adapters/zip` | 12 | 0 | 1 | 2 |
| `coretests/tests/iter/mod` | 7 | 0 | 0 | 1 |
| `coretests/tests/iter/range` | 20 | 0 | 1 | 6 |
| `coretests/tests/iter/sources` | 11 | 0 | 0 | 4 |
| `coretests/tests/iter/traits/accum` | 7 | 0 | 0 | 0 |
| `coretests/tests/iter/traits/double_ended` | 7 | 0 | 0 | 0 |
| `coretests/tests/iter/traits/iterator` | 22 | 0 | 1 | 19 |
| `coretests/tests/lazy` | 14 | 0 | 0 | 2 |
| `coretests/tests/macros` | 8 | 0 | 1 | 1 |
| `coretests/tests/mem` | 21 | 0 | 12 | 22 |
| `coretests/tests/net/ip_addr` | 20 | 0 | 1 | 7 |
| `coretests/tests/net/parser` | 8 | 0 | 0 | 0 |
| `coretests/tests/net/socket_addr` | 11 | 0 | 0 | 0 |
| `coretests/tests/nonzero` | 27 | 0 | 1 | 4 |
| `coretests/tests/num/float_iter_sum_identity` | 4 | 0 | 0 | 0 |
| `coretests/tests/num/i32` | 1 | 0 | 0 | 0 |
| `coretests/tests/num/int_log` | 13 | 0 | 0 | 0 |
| `coretests/tests/num/midpoint` | 5 | 0 | 0 | 0 |
| `coretests/tests/num/nan` | 1 | 0 | 0 | 0 |
| `coretests/tests/num/wrapping` | 2 | 0 | 0 | 1 |
| `coretests/tests/ops` | 19 | 0 | 3 | 1 |
| `coretests/tests/ops/control_flow` | 2 | 0 | 0 | 1 |
| `coretests/tests/option` | 31 | 0 | 1 | 3 |
| `coretests/tests/panic/location` | 0 | 0 | 4 | 4 |
| `coretests/tests/pin` | 0 | 0 | 1 | 0 |
| `coretests/tests/pin_macro` | 7 | 0 | 0 | 0 |
| `coretests/tests/ptr` | 12 | 0 | 12 | 11 |
| `coretests/tests/result` | 25 | 0 | 1 | 4 |
| `coretests/tests/slice` | 115 | 0 | 0 | 40 |
| `coretests/tests/str_lossy` | 0 | 0 | 1 | 1 |
| `coretests/tests/task` | 1 | 0 | 1 | 0 |
| `coretests/tests/time` | 35 | 0 | 0 | 20 |
| `coretests/tests/tuple` | 5 | 0 | 0 | 0 |
| `coretests/tests/unicode` | 1 | 0 | 0 | 15 |
| All | 1325 | 35 | 117 | 426 |

Left out is what rustc refuses or doesn't pass as a program of its own, mostly for a nightly feature, and a test in a
module or a macro. `rust_tests.txt` names each test that isn't counted as passing, but for those in a module or a macro.

| Why it fails or doesn't build | Tests |
|---|---|
| this has no size, so it has to be behind a reference, or in a type such as `Box` | 22 |
| it panics: assertion `left == right` failed | 14 |
| only a `const fn` can be called here, and no thread local can be used | 8 |
| this type or trait has no member `into_raw` | 7 |
| it panics: explicit panic | 6 |
| this type or trait has no member `new_cyclic` | 6 |
| it ended with -5 and should panic | 4 |
| a field that is aligned to more than its struct's `packed` allows isn't supported yet | 3 |
| `&[&mut [i32]]` doesn't implement `LoosePartialEq<&[&[i32]]>`, since `&mut [i32]` doesn't implement `LoosePartialEq<&[i32]>` | 2 |
| `Deref` and `Fn` for pointers, and some operators' impls for numbers aren't supported yet | 2 |
| `[MaybeUninit<_>; 64]` has no method `write_clone_of_slice` in scope | 2 |
| `[MaybeUninit<_>; 64]` has no method `write_copy_of_slice` in scope | 2 |
| expected `&str`, found `Cow<&str, String>` | 2 |
| expected `ArcSlice<i32>`, found `Arc<[i32; 3]>` | 2 |
| expected `RcSlice<i32>`, found `Rc<[i32; 3]>` | 2 |
| nothing named `assert_matches` is in scope | 2 |
| this type or trait has no member `map_split` | 2 |
| `&CStr` can't be indexed | 1 |
| `&mut String` doesn't implement `ToTarget<Target = _>` | 1 |
| `&str` has no method `make_ascii_uppercase` in scope | 1 |
| `(Vec<i32, Global>, Vec<i32, Global>, Vec<i32, Global>)` doesn't implement `FromIterator<(i32, i32, i32)>` | 1 |
| `...` isn't supported, in a variadic function or in a range | 1 |
| `ArcSlice<u32>` doesn't implement `TryInto<Arc<[u32; 3]>>`, since `Arc<[u32; 3]>` doesn't implement `TryFrom<ArcSlice<u32>>` | 1 |
| `B` doesn't implement `TryFrom<A>` | 1 |
| `Box<_, Global>` doesn't implement `FromIterator<usize>` | 1 |
| `Iter<i32>` has no method `as_ref` in scope | 1 |
| `Layout` has no method `repeat_packed` in scope | 1 |
| `MaybeUninit<u32>` doesn't implement `Debug` | 1 |
| `NonZero<i32>` doesn't implement `LowerExp` | 1 |
| `Option<Utf8Chunk>` doesn't implement `LoosePartialEq<Option<Utf8Chunk>>`, since `Utf8Chunk` doesn't implement `LoosePartialEq<Utf8Chunk>` | 1 |
| `Range<u32>` doesn't implement `RangeBounds<&u32>` | 1 |
| `RangeInclusive<NonZero<usize>>` doesn't have the method `step_by` of `Iterator`, since `NonZero<usize>` doesn't implement `Step` | 1 |
| `RcPath` doesn't implement `From<Cow<RefPath, PathBuf>>` | 1 |
| `RcSlice<u32>` doesn't implement `TryInto<Rc<[u32; 3]>>`, since `Rc<[u32; 3]>` doesn't implement `TryFrom<RcSlice<u32>>` | 1 |
| `Ref<i32>` doesn't implement `Clone` | 1 |
| `RefCell<usize>` has no method `as_ptr` in scope | 1 |
| `String` has no method `split_at_mut` in scope | 1 |
| `T` doesn't implement `Any`, since `T` doesn't implement `Spelled` | 1 |
| `Take<Repeat<i32>>` doesn't implement `DoubleEndedIterator<Item = i32>`, since `Repeat<i32>` doesn't implement `ExactSizeIterator<Item = i32>` | 1 |
| `[MaybeUninit<_>; 1]` has no method `write_clone_of_slice` in scope | 1 |
| `[MaybeUninit<i32>; 64]` has no method `write_clone_of_slice` in scope | 1 |
| `[MaybeUninit<i32>; 64]` has no method `write_copy_of_slice` in scope | 1 |
| a constant can't depend on a generic parameter, except to forward a bound's constant, or its impl's const parameter (a `usize` in a trait's impl) | 1 |
| a constant or a static that holds a raw pointer can't borrow a temporary yet | 1 |
| a value is dropped while it is borrowed | 1 |
| an associated type here isn't the type that is needed | 1 |
| expected `&CStr`, found `&_` | 1 |
| expected `&String`, found `&str` | 1 |
| expected `&[u8]`, found `&_` | 1 |
| expected `&_`, found `&CStr` | 1 |
| expected `(&mut [i32; 1], &mut [i32; 1])`, found `(&mut [i32], &mut [i32])` | 1 |
| expected `*const _`, found `&str` | 1 |
| expected `ArcSlice<u32>`, found `Arc<[u32; 3]>` | 1 |
| expected `Ipv4Addr`, found `IpAddr` | 1 |
| expected `RcSlice<u32>`, found `Rc<[u32; 3]>` | 1 |
| expected `RefOsStr`, found `&_` | 1 |
| it ended with -5 | 1 |
| it ended with 0 and should panic | 1 |
| it panics: aborting iteration | 1 |
| it panics: assertion `left == right` failed: specialization was applied | 1 |
| it panics: assertion failed: c1.into_owned().capacity() >= 25 | 1 |
| it panics: assertion failed: nth < num_to_create | 1 |
| it panics: assertion failed: self.index != 4 | 1 |
| it panics: bomb limit exceeded | 1 |
| it panics: panic at index: 2 | 1 |
| it panics: panic! at the clone | 1 |
| it took too long | 1 |
| no macro named `test` is in scope | 1 |
| not supported yet: `str`, a slice or a `dyn` as an argument of this trait | 1 |
| nothing named `array_map_drops_unmapped_elements_on_panic` is in scope | 1 |
| nothing named `intrinsics` is in scope | 1 |
| nothing named `slice_from_raw_parts` is in scope | 1 |
| nothing named `test_nested_zip_panic_safety` is in scope | 1 |
| nothing named `test_transmute_copy_grow_panics` is in scope | 1 |
| nothing named `uninit_write_clone_of_slice_mid_panic` is in scope | 1 |
| this depends on itself, or on an item that has an error | 1 |
| this has to work for every lifetime, and doesn't | 1 |
| this method takes 2 generic arguments | 1 |
| this operator doesn't apply to `!` | 1 |
| this type or trait has no member `new_uninit_slice` | 1 |
| unions aren't supported yet | 1 |
