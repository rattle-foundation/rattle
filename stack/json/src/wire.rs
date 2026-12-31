//! What a program's own types become as JSON values, and back.
//!
//! Owns: the `Wire` trait, its impls for the standard types, the
//! `wire_struct!` and `wire_enum!` macros for a type declared elsewhere,
//! `record!`, which declares a type and its JSON form in one place, and
//! `path_to_error`, which says where a refused value is wrong.
//! Never absorbs: text, which is `decode.rs` and `encode.rs`.
//! A number is an `f64`, so an integer travels exactly only within
//! `EXACT`. `from_value` refuses one beyond it, outside its type or not
//! whole rather than rounding it. `to_value` has no way to refuse: a larger
//! integer is written rounded, so send one as a `String`. `Option` is `null` or the value, so
//! `Option<Option<T>>` and `Option<()>` cannot tell their two empties apart.

use crate::Value;

/// Why a value is not the type that was asked for.
///
/// Both parts come from the program and none from the value that was read, so
/// a `Mismatch` can be shown to whoever sent the value.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub struct Mismatch {
    pub why: &'static str,
    /// The innermost field it is about, by its JSON name. `None` if it
    /// is about the whole value.
    pub field: Option<&'static str>,
}

impl Mismatch {
    /// A mismatch of a whole value. [`wire_struct!`](crate::wire_struct) adds
    /// the field.
    pub const fn new(why: &'static str) -> Mismatch {
        Mismatch { why, field: None }
    }

    /// The same, in `field`, unless a field further in is already named.
    pub fn in_field(self, field: &'static str) -> Mismatch {
        Mismatch { field: self.field.or(Some(field)), ..self }
    }
}

/// The reason, after the name of the field if it is about one.
impl std::fmt::Display for Mismatch {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self.field {
            Some(field) => write!(out, "field `{field}`: {}", self.why),
            None => out.write_str(self.why),
        }
    }
}

impl std::error::Error for Mismatch {}

pub trait Wire: Sized {
    fn to_value(&self) -> Value;
    fn from_value(value: &Value) -> Result<Self, Mismatch>;

    /// Reads a field whose key is absent from an object.
    ///
    /// The default refuses the missing key. `Option<T>` overrides this to
    /// return `None`; an explicit `null` still goes through `from_value`.
    fn from_missing() -> Result<Self, Mismatch> {
        Err(Mismatch::new("missing field"))
    }

    /// Appends to `path` the way inside `value` to the part that
    /// `from_value` refuses. The default appends nothing: `value` itself is
    /// what is wrong. Only [`path_to_error`] asks.
    fn locate(_value: &Value, _path: &mut String) {}
}

/// Where `value` is not a `T`, such as `panels[1].azimuth`; `.` for the value
/// as a whole, `None` if it reads as a `T`.
///
/// The path holds only the type's own names and places in arrays, never text
/// from `value`: a key the type does not have ends it at the object that has
/// the key. It reads the parts again at each level of nesting, so ask only
/// after a refusal.
pub fn path_to_error<T: Wire>(value: &Value) -> Option<String> {
    if T::from_value(value).is_ok() {
        return None;
    }
    let mut path = String::new();
    T::locate(value, &mut path);
    if path.is_empty() {
        path.push('.');
    }
    Some(path)
}

/// Adds the name of a field or a variant to a path.
#[doc(hidden)]
pub fn step(path: &mut String, name: &str) {
    if !path.is_empty() {
        path.push('.');
    }
    path.push_str(name);
}

/// Adds a place in an array to a path, and then what is wrong below it.
fn step_into<T: Wire>(path: &mut String, index: usize, item: &Value) {
    path.push('[');
    path.push_str(&index.to_string());
    path.push(']');
    T::locate(item, path);
}

impl Wire for Value {
    fn to_value(&self) -> Value {
        self.clone()
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        Ok(value.clone())
    }
}

impl Wire for () {
    fn to_value(&self) -> Value {
        Value::Null
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::Null => Ok(()),
            _ => Err(Mismatch::new("expected null")),
        }
    }
}

impl Wire for bool {
    fn to_value(&self) -> Value {
        Value::Bool(*self)
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::Bool(b) => Ok(*b),
            _ => Err(Mismatch::new("expected a boolean")),
        }
    }
}

impl Wire for f64 {
    fn to_value(&self) -> Value {
        Value::Number(*self)
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::Number(n) => Ok(*n),
            _ => Err(Mismatch::new("expected a number")),
        }
    }
}

/// The largest whole number, 2^53 - 1, that an `f64` holds and that no other
/// whole number is rounded to: 2^53 + 1 is read as 2^53.
pub const EXACT: u64 = (1 << 53) - 1;

macro_rules! integer {
    ($($t:ty),*) => {$(
        impl Wire for $t {
            fn to_value(&self) -> Value {
                Value::Number(*self as f64)
            }
            fn from_value(value: &Value) -> Result<Self, Mismatch> {
                let Value::Number(n) = value else { return Err(Mismatch::new("expected a number")) };
                if n.fract() != 0.0 || *n < <$t>::MIN as f64 || *n > <$t>::MAX as f64 {
                    return Err(Mismatch::new(concat!("not a whole number that fits ", stringify!($t))));
                }
                if n.abs() > EXACT as f64 {
                    return Err(Mismatch::new("a whole number beyond 2^53 - 1, which a JSON number may round"));
                }
                Ok(*n as $t)
            }
        }
    )*};
}
integer!(u8, u16, u32, u64, usize, i8, i16, i32, i64);

impl Wire for String {
    fn to_value(&self) -> Value {
        Value::String(self.clone())
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::String(s) => Ok(s.clone()),
            _ => Err(Mismatch::new("expected a string")),
        }
    }
}

impl<T: Wire> Wire for Option<T> {
    fn to_value(&self) -> Value {
        match self {
            Some(v) => v.to_value(),
            None => Value::Null,
        }
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::Null => Ok(None),
            v => T::from_value(v).map(Some),
        }
    }
    fn from_missing() -> Result<Self, Mismatch> {
        Ok(None)
    }
    fn locate(value: &Value, path: &mut String) {
        if *value != Value::Null {
            T::locate(value, path);
        }
    }
}

impl<T: Wire> Wire for Vec<T> {
    fn to_value(&self) -> Value {
        Value::Array(self.iter().map(Wire::to_value).collect())
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        match value {
            Value::Array(items) => items.iter().map(T::from_value).collect(),
            _ => Err(Mismatch::new("expected an array")),
        }
    }
    fn locate(value: &Value, path: &mut String) {
        let Value::Array(items) = value else { return };
        for (index, item) in items.iter().enumerate() {
            if T::from_value(item).is_err() {
                step_into::<T>(path, index, item);
                return;
            }
        }
    }
}

/// A `Box` is its value, so that a type can hold itself. `decode` refuses
/// nesting past `MAX_DEPTH`, which bounds how deep reading one goes.
impl<T: Wire> Wire for Box<T> {
    fn to_value(&self) -> Value {
        (**self).to_value()
    }
    fn from_value(value: &Value) -> Result<Self, Mismatch> {
        T::from_value(value).map(Box::new)
    }
    fn from_missing() -> Result<Self, Mismatch> {
        T::from_missing().map(Box::new)
    }
    fn locate(value: &Value, path: &mut String) {
        T::locate(value, path);
    }
}

macro_rules! tuple {
    ($n:literal; $($t:ident $i:tt),*) => {
        impl<$($t: Wire),*> Wire for ($($t,)*) {
            fn to_value(&self) -> Value {
                Value::Array(vec![$(self.$i.to_value()),*])
            }
            fn from_value(value: &Value) -> Result<Self, Mismatch> {
                match value {
                    Value::Array(items) if items.len() == $n => Ok(($($t::from_value(&items[$i])?,)*)),
                    _ => Err(Mismatch::new(concat!("expected an array of ", $n))),
                }
            }
            fn locate(value: &Value, path: &mut String) {
                let Value::Array(items) = value else { return };
                if items.len() != $n {
                    return;
                }
                $(if $t::from_value(&items[$i]).is_err() {
                    step_into::<$t>(path, $i, &items[$i]);
                    return;
                })*
            }
        }
    };
}
tuple!(2; A 0, B 1);
tuple!(3; A 0, B 1, C 2);
tuple!(4; A 0, B 1, C 2, D 3);

/// The JSON name of an identifier as `stringify!` writes it: a raw
/// identifier such as `r#type` is named `type`.
#[doc(hidden)]
pub fn identifier_name(identifier: &str) -> &str {
    identifier.strip_prefix("r#").unwrap_or(identifier)
}

/// An object's key or a variant's name as its own `String`: the macros call
/// this, so that a caller's own `to_string` cannot stand in the way.
#[doc(hidden)]
pub fn key(name: &str) -> String {
    name.to_string()
}

/// The JSON name of a field or a variant: the one given with `as`, else the
/// identifier's.
#[doc(hidden)]
#[macro_export]
macro_rules! wire_name {
    ($ident:ident) => {
        $crate::wire::identifier_name(stringify!($ident))
    };
    ($ident:ident $name:literal) => {
        $name
    };
}

/// Whether no two of these names are the same JSON name. A name may still be
/// written as a raw identifier. The macros ask at compile time, since of two
/// variants with one name only the first would ever be read.
#[doc(hidden)]
pub const fn distinct(names: &[&str]) -> bool {
    let mut i = 0;
    while i < names.len() {
        let mut j = i + 1;
        while j < names.len() {
            if same_name(names[i].as_bytes(), names[j].as_bytes()) {
                return false;
            }
            j += 1;
        }
        i += 1;
    }
    true
}

const fn same_name(a: &[u8], b: &[u8]) -> bool {
    let mut i = if a.len() >= 2 && a[0] == b'r' && a[1] == b'#' { 2 } else { 0 };
    let mut j = if b.len() >= 2 && b[0] == b'r' && b[1] == b'#' { 2 } else { 0 };
    if a.len() - i != b.len() - j {
        return false;
    }
    while i < a.len() {
        if a[i] != b[j] {
            return false;
        }
        i += 1;
        j += 1;
    }
    true
}

/// Whether every key of `entries` is one of `names`.
#[doc(hidden)]
pub fn known(entries: &[(String, Value)], names: &[&str]) -> bool {
    entries.iter().all(|(key, _)| names.contains(&key.as_str()))
}

/// The field `name` of the object `value`.
#[doc(hidden)]
pub fn field<T: Wire>(value: &Value, name: &'static str) -> Result<T, Mismatch> {
    match value.get(name) {
        Some(present) => T::from_value(present),
        None => T::from_missing(),
    }
    .map_err(|m| m.in_field(name))
}

/// The field `name` of the object `value`, or `None` with the path to what is
/// wrong with it added to `path`.
#[doc(hidden)]
pub fn located<T: Wire>(value: &Value, name: &'static str, path: &mut String) -> Option<T> {
    match field(value, name) {
        Ok(read) => Some(read),
        Err(_) => {
            step(path, name);
            if let Some(present) = value.get(name) {
                T::locate(present, path);
            }
            None
        }
    }
}

/// An enum's value, taken apart: the name of the variant and its data, if
/// it has any. A string is a variant without data, an object with one key a
/// variant with data.
#[doc(hidden)]
pub fn tagged(value: &Value) -> Option<(&str, Option<&Value>)> {
    match value {
        Value::String(name) => Some((name.as_str(), None)),
        Value::Object(entries) => match entries.as_slice() {
            [(name, data)] => Some((name.as_str(), Some(data))),
            _ => None,
        },
        _ => None,
    }
}

/// An internally tagged enum's value, taken apart: the entries of the object
/// and the name of the variant, which is the string at the key `tag`.
#[doc(hidden)]
pub fn discriminated<'a>(value: &'a Value, tag: &'static str, expected: &'static str) -> Result<(&'a [(String, Value)], &'a str), Mismatch> {
    let Value::Object(entries) = value else { return Err(Mismatch::new(expected)) };
    match value.get(tag) {
        Some(Value::String(name)) => Ok((entries.as_slice(), name.as_str())),
        Some(_) => Err(Mismatch::new("expected a string").in_field(tag)),
        None => Err(Mismatch::new("missing field").in_field(tag)),
    }
}

/// Implements [`Wire`] for a struct with named fields, as an object with
/// one key per field, without `r#` for a raw identifier; `field as "name"`
/// gives a field another name in JSON. Reading refuses a key the struct does
/// not have; a missing key is refused unless the field is an `Option`. An
/// explicit `null` is still read by the field's `from_value` implementation.
/// A [`Mismatch`] in a field names that field.
///
/// ```ignore
/// struct Point { x: f64, y: f64 }
/// json::wire_struct!(Point { x, y as "height" });
/// ```
#[macro_export]
macro_rules! wire_struct {
    ($ty:ident { $($field:ident $(as $name:literal)?),* $(,)? }) => {
        const _: () = assert!($crate::wire::distinct(&[$($crate::wire_name_as_written!($field $($name)?)),*]), "two fields with one JSON name");
        impl $crate::Wire for $ty {
            fn to_value(&self) -> $crate::Value {
                $crate::Value::Object(::std::vec![$(($crate::wire::key($crate::wire_name!($field $($name)?)), $crate::Wire::to_value(&self.$field))),*])
            }
            fn from_value(value: &$crate::Value) -> ::core::result::Result<Self, $crate::Mismatch> {
                let $crate::Value::Object(entries) = value else {
                    return ::core::result::Result::Err($crate::Mismatch::new(concat!("expected an object for ", stringify!($ty))));
                };
                if !$crate::wire::known(entries, &[$($crate::wire_name!($field $($name)?)),*]) {
                    return ::core::result::Result::Err($crate::Mismatch::new(concat!("a key that ", stringify!($ty), " does not have")));
                }
                ::core::result::Result::Ok($ty { $($field: $crate::wire::field(value, $crate::wire_name!($field $($name)?))?,)* })
            }
            fn locate(value: &$crate::Value, path: &mut ::std::string::String) {
                let $crate::Value::Object(entries) = value else { return };
                if !$crate::wire::known(entries, &[$($crate::wire_name!($field $($name)?)),*]) {
                    return;
                }
                // The fields are read as `from_value` reads them, and the first that fails writes the path.
                let _ = || -> ::core::option::Option<$ty> { ::core::option::Option::Some($ty { $($field: $crate::wire::located(value, $crate::wire_name!($field $($name)?), path)?,)* }) }();
            }
        }
    };
}

/// A name as it stands in the source, for [`distinct`](wire::distinct).
#[doc(hidden)]
#[macro_export]
macro_rules! wire_name_as_written {
    ($ident:ident) => {
        stringify!($ident)
    };
    ($ident:ident $name:literal) => {
        $name
    };
}

/// Implements [`Wire`] for an enum. A variant without data is its name, a
/// string; a variant with data is an object with that one key, holding the
/// value of `Variant(T)` or the fields of `Variant { a: T }` as an object,
/// read as [`wire_struct!`] reads them. `as "name"` renames a variant or a
/// field. A variant with two or more values is not taken: give them names.
///
/// `Ty as tag "key"` is the form that many APIs send: every variant is one
/// object, whose `key` holds the variant's name, beside the variant's fields.
/// Writing puts it first; reading takes it at any place. A variant that holds
/// a value, `Variant(T)`, and a field with the name of the key do not compile.
///
/// ```ignore
/// enum Event { Ping, Charge as "charge.succeeded" { amount: u64, currency: String } }
/// json::wire_enum!(Event as tag "type" { Ping as "ping", Charge as "charge.succeeded" { amount: u64, currency: String } });
/// // {"type":"ping"}   {"type":"charge.succeeded","amount":2000,"currency":"eur"}
/// ```
///
/// ```ignore
/// enum Shape { Dot, Circle(f64), Rect { width: f64, height: f64 } }
/// json::wire_enum!(Shape { Dot as "dot", Circle(f64), Rect { width: f64, height: f64 } });
/// // "dot"   {"Circle":2}   {"Rect":{"width":1,"height":2}}
/// ```
#[macro_export]
macro_rules! wire_enum {
    // The rule below hands each variant on in brackets: its name, `0` and the
    // type of the value it holds if it holds one, and its fields if it has
    // fields. `Ty::Variant {}` and `Ty::Variant { 0: value }` are Rust for a
    // variant without data and one with a value, so one rule builds all three.
    (@impl $ty:ident $({ $variant:ident [$($name:literal)?] [$($zero:tt $inner:ty)?] [$({ $($field:ident [$($fname:literal)?])* })?] })*) => {
        const _: () = assert!($crate::wire::distinct(&[$($crate::wire_name_as_written!($variant $($name)?)),*]), "two variants with one JSON name");
        $($(const _: () = assert!($crate::wire::distinct(&[$($crate::wire_name_as_written!($field $($fname)?)),*]), "two fields with one JSON name");)?)*
        impl $crate::Wire for $ty {
            fn to_value(&self) -> $crate::Value {
                match self {
                    $($ty::$variant { $($zero: held,)? $($($field,)*)? } => {
                        let name = $crate::wire::key($crate::wire_name!($variant $($name)?));
                        let data: ::core::option::Option<$crate::Value> = ::core::option::Option::None
                            $(.or(::core::option::Option::Some(<$inner as $crate::Wire>::to_value(held))))?
                            $(.or(::core::option::Option::Some($crate::Value::Object(::std::vec![$(($crate::wire::key($crate::wire_name!($field $($fname)?)), $crate::Wire::to_value($field))),*]))))?;
                        match data {
                            ::core::option::Option::Some(data) => $crate::Value::Object(::std::vec![(name, data)]),
                            ::core::option::Option::None => $crate::Value::String(name),
                        }
                    })*
                }
            }
            fn from_value(value: &$crate::Value) -> ::core::result::Result<Self, $crate::Mismatch> {
                let unknown = $crate::Mismatch::new(concat!("not a variant of ", stringify!($ty)));
                let ::core::option::Option::Some((tag, data)) = $crate::wire::tagged(value) else { return ::core::result::Result::Err(unknown) };
                $(if tag == $crate::wire_name!($variant $($name)?) {
                    // (neither group is there for a variant without data; `[]` for `Variant {}` is not empty)
                    let holds = false $(|| stringify!($zero) == "0")? $(|| stringify!([$($field)*]) != "")?;
                    if holds != data.is_some() {
                        return ::core::result::Result::Err($crate::Mismatch::new(if holds { "a variant that needs its data" } else { "a variant that takes no data" }));
                    }
                    $(
                        let held: $inner = match data {
                            ::core::option::Option::Some(data) => <$inner as $crate::Wire>::from_value(data)?,
                            ::core::option::Option::None => return ::core::result::Result::Err(unknown),
                        };
                    )?
                    $(
                        let ::core::option::Option::Some(object) = data else { return ::core::result::Result::Err(unknown) };
                        let $crate::Value::Object(entries) = object else {
                            return ::core::result::Result::Err($crate::Mismatch::new(concat!("expected an object for a variant of ", stringify!($ty))));
                        };
                        if !$crate::wire::known(entries, &[$($crate::wire_name!($field $($fname)?)),*]) {
                            return ::core::result::Result::Err($crate::Mismatch::new(concat!("a key that a variant of ", stringify!($ty), " does not have")));
                        }
                    )?
                    return ::core::result::Result::Ok($ty::$variant { $($zero: held,)? $($($field: $crate::wire::field(object, $crate::wire_name!($field $($fname)?))?,)*)? });
                })*
                ::core::result::Result::Err(unknown)
            }
            fn locate(value: &$crate::Value, path: &mut ::std::string::String) {
                let ::core::option::Option::Some((tag, ::core::option::Option::Some(data))) = $crate::wire::tagged(value) else { return };
                let _ = data; // (an enum without data has nothing to look into)
                $(if tag == $crate::wire_name!($variant $($name)?) {
                    $crate::wire::step(path, $crate::wire_name!($variant $($name)?));
                    $(
                        let _ = stringify!($zero);
                        <$inner as $crate::Wire>::locate(data, path);
                    )?
                    $(
                        let $crate::Value::Object(entries) = data else { return };
                        if !$crate::wire::known(entries, &[$($crate::wire_name!($field $($fname)?)),*]) {
                            return;
                        }
                        let _ = || -> ::core::option::Option<$ty> { ::core::option::Option::Some($ty::$variant { $($field: $crate::wire::located(data, $crate::wire_name!($field $($fname)?), path)?,)* }) }();
                    )?
                })*
            }
        }
    };
    // The internally tagged form. A tuple variant is refused; `loop {}` only
    // keeps the compiler from adding errors of its own to that one.
    (@tagged $ty:ident $tag:literal $({ $variant:ident [$($name:literal)?] [$($zero:tt $inner:ty)?] [$({ $($field:ident [$($fname:literal)?])* })?] })*) => {
        const _: () = assert!($crate::wire::distinct(&[$($crate::wire_name_as_written!($variant $($name)?)),*]), "two variants with one JSON name");
        $($(const _: () = assert!($crate::wire::distinct(&[$($crate::wire_name_as_written!($field $($fname)?)),*]), "two fields with one JSON name");)?)*
        $($($(const _: () = assert!($crate::wire::distinct(&[$tag, $crate::wire_name_as_written!($field $($fname)?)]), "a field with the name of the tag");)*)?)*
        $($(const _: () = { let _ = stringify!($zero); ::core::compile_error!("a variant that holds a value can't be tagged: give it named fields") };)?)*
        impl $crate::Wire for $ty {
            fn to_value(&self) -> $crate::Value {
                match self {
                    $($ty::$variant { $($($field,)*)? .. } => $crate::Value::Object(::std::vec![
                        ($crate::wire::key($tag), $crate::Value::String($crate::wire::key($crate::wire_name!($variant $($name)?)))),
                        $($(($crate::wire::key($crate::wire_name!($field $($fname)?)), $crate::Wire::to_value($field)),)*)?
                    ]),)*
                }
            }
            fn from_value(value: &$crate::Value) -> ::core::result::Result<Self, $crate::Mismatch> {
                let (entries, name) = $crate::wire::discriminated(value, $tag, concat!("expected an object for ", stringify!($ty)))?;
                $(if name == $crate::wire_name!($variant $($name)?) {
                    if !$crate::wire::known(entries, &[$tag, $($($crate::wire_name!($field $($fname)?)),*)?]) {
                        return ::core::result::Result::Err($crate::Mismatch::new(concat!("a key that a variant of ", stringify!($ty), " does not have")));
                    }
                    return ::core::result::Result::Ok($ty::$variant { $($zero: loop {},)? $($($field: $crate::wire::field(value, $crate::wire_name!($field $($fname)?))?,)*)? });
                })*
                ::core::result::Result::Err($crate::Mismatch::new(concat!("not a variant of ", stringify!($ty))).in_field($tag))
            }
            fn locate(value: &$crate::Value, path: &mut ::std::string::String) {
                let $crate::Value::Object(_) = value else { return };
                let ::core::result::Result::Ok((entries, name)) = $crate::wire::discriminated(value, $tag, "") else {
                    $crate::wire::step(path, $tag);
                    return;
                };
                $(if name == $crate::wire_name!($variant $($name)?) {
                    if !$crate::wire::known(entries, &[$tag, $($($crate::wire_name!($field $($fname)?)),*)?]) {
                        return;
                    }
                    $(
                        let _ = || -> ::core::option::Option<$ty> { ::core::option::Option::Some($ty::$variant { $($field: $crate::wire::located(value, $crate::wire_name!($field $($fname)?), path)?,)* }) }();
                    )?
                    return;
                })*
                $crate::wire::step(path, $tag);
            }
        }
    };
    ($ty:ident as tag $tag:literal { $($variant:ident $(as $name:literal)? $(($inner:ty))? $({ $($field:ident $(as $fname:literal)? : $fty:ty),* $(,)? })?),* $(,)? }) => {
        $crate::wire_enum!(@tagged $ty $tag $({ $variant [$($name)?] [$(0 $inner)?] [$({ $($field [$($fname)?])* })?] })*);
    };
    ($ty:ident { $($variant:ident $(as $name:literal)? $(($inner:ty))? $({ $($field:ident $(as $fname:literal)? : $fty:ty),* $(,)? })?),* $(,)? }) => {
        $crate::wire_enum!(@impl $ty $({ $variant [$($name)?] [$(0 $inner)?] [$({ $($field [$($fname)?])* })?] })*);
    };
}

/// Declares a struct with named fields, or an enum, and implements [`Wire`]
/// for it, so the type and its JSON form cannot drift apart. Attributes and
/// visibility pass through unchanged, and `as "name"` renames a field or a
/// variant in JSON. `enum Ty as tag "key"` puts a variant's name in the key
/// `key` of its object, as [`wire_enum!`](crate::wire_enum) says. Not taken: generics, tuple structs, and `#[cfg]` on a
/// field or a variant.
///
/// ```ignore
/// json::record! {
///     #[derive(Debug, PartialEq)]
///     pub struct Point { pub x: f64, pub y as "height": f64, label: Option<String> }
/// }
/// json::record! {
///     pub enum Shape { Dot, Circle(f64), Rect { width: f64, height: f64 } }
/// }
/// json::record! {
///     pub enum Figure as tag "type" { Circle as "circle" { radius: u32 } } // {"type":"circle","radius":2}
/// }
/// ```
#[macro_export]
macro_rules! record {
    ($(#[$meta:meta])* $vis:vis struct $ty:ident { $($(#[$fmeta:meta])* $fvis:vis $field:ident $(as $name:literal)? : $fty:ty),* $(,)? }) => {
        $(#[$meta])* $vis struct $ty { $($(#[$fmeta])* $fvis $field: $fty),* }
        $crate::wire_struct!($ty { $($field $(as $name)?),* });
    };
    ($(#[$meta:meta])* $vis:vis enum $ty:ident as tag $tag:literal { $($(#[$vmeta:meta])* $variant:ident $(as $name:literal)? $(($inner:ty))? $({ $($(#[$fmeta:meta])* $field:ident $(as $fname:literal)? : $fty:ty),* $(,)? })?),* $(,)? }) => {
        $(#[$meta])* $vis enum $ty { $($(#[$vmeta])* $variant $(($inner))? $({ $($(#[$fmeta])* $field: $fty),* })?),* }
        $crate::wire_enum!($ty as tag $tag { $($variant $(as $name)? $(($inner))? $({ $($field $(as $fname)? : $fty),* })?),* });
    };
    ($(#[$meta:meta])* $vis:vis enum $ty:ident { $($(#[$vmeta:meta])* $variant:ident $(as $name:literal)? $(($inner:ty))? $({ $($(#[$fmeta:meta])* $field:ident $(as $fname:literal)? : $fty:ty),* $(,)? })?),* $(,)? }) => {
        $(#[$meta])* $vis enum $ty { $($(#[$vmeta])* $variant $(($inner))? $({ $($(#[$fmeta])* $field: $fty),* })?),* }
        $crate::wire_enum!($ty { $($variant $(as $name)? $(($inner))? $({ $($field $(as $fname)? : $fty),* })?),* });
    };
}

/// Why text did not read as the type that was asked for.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Unreadable {
    /// The text is not JSON.
    Text(crate::Refused),
    /// The text is JSON, but not of this type's shape.
    Shape(Mismatch),
}

/// What is wrong, and for text that is not JSON the byte where that was found.
impl std::fmt::Display for Unreadable {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Unreadable::Text(refused) => write!(out, "not JSON: {} at byte {}", refused.why, refused.at),
            Unreadable::Shape(mismatch) => mismatch.fmt(out),
        }
    }
}

impl std::error::Error for Unreadable {}

/// `value` written as JSON text.
pub fn to_string<T: Wire>(value: &T) -> String {
    crate::encode(&value.to_value())
}

/// JSON text read as a `T`.
pub fn from_str<T: Wire>(text: &str) -> Result<T, Unreadable> {
    let value = crate::decode(text).map_err(Unreadable::Text)?;
    T::from_value(&value).map_err(Unreadable::Shape)
}

#[cfg(test)]
mod tests;
