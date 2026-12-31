//! `Wire`, `record!`, `to_string` and `from_str`: a declared type reads
//! back only from values of its own shape.

use crate::{decode, from_str, path_to_error, to_string, Mismatch, Unreadable, Value, Wire};

crate::record! {
    /// A pin on a map.
    #[derive(Clone, Debug, PartialEq)]
    pub struct Pin {
        pub label: String,
        pub at: (f64, f64),
        pub count: u32,
        note: Option<String>,
        pub kind: Kind,
    }
}

crate::record! {
    #[derive(Clone, Copy, Debug, PartialEq)]
    pub enum Kind { Cafe, Park }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct RequiredValue { pub value: Value }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct RequiredUnit { pub unit: () }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct OptionalValue { pub value: Option<Value> }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct RawFields {
        pub r#type: String,
        pub r#ref: Option<String>,
        pub name: String,
    }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    #[allow(non_camel_case_types)]
    pub enum RawVariant { r#match }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct Panel { pub tilt: f64, pub azimuth: f64 }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct Site { pub latitude: f64, pub panels: Vec<Panel>, pub spare: Option<Panel>, pub albedo: Option<f64> }
}

fn pin() -> Pin {
    Pin { label: "Elm".into(), at: (1.5, -2.0), count: 3, note: None, kind: Kind::Park }
}

#[test]
fn a_record_writes_its_fields_in_order_and_reads_them_back() {
    let text = to_string(&pin());
    assert_eq!(text, r#"{"label":"Elm","at":[1.5,-2],"count":3,"note":null,"kind":"Park"}"#);
    assert_eq!(from_str::<Pin>(&text), Ok(pin()));
    // An Option field may be left out; nothing else may.
    let short = r#"{"label":"Elm","at":[1.5,-2],"count":3,"kind":"Park"}"#;
    assert_eq!(from_str::<Pin>(short), Ok(pin()));
    let noted = Pin { note: Some("open late".into()), ..pin() };
    assert_eq!(from_str::<Pin>(&to_string(&noted)), Ok(noted));
    assert_eq!(from_str::<Vec<Kind>>(r#"["Cafe","Park"]"#), Ok(vec![Kind::Cafe, Kind::Park]));
}

#[test]
fn records_read_back_only_their_own_shape() {
    let shape = |text: &str| match from_str::<Pin>(text) {
        Err(Unreadable::Shape(mismatch)) => mismatch.why,
        other => panic!("{text} read as {other:?}"),
    };
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5,-2],"count":3,"kind":"Park","extra":1}"#), "a key that Pin does not have");
    // The key is named even when another is missing or null.
    assert_eq!(
        from_str::<RequiredValue>(r#"{"extra":null}"#),
        Err(Unreadable::Shape(Mismatch::new("a key that RequiredValue does not have"))),
    );
    assert_eq!(
        from_str::<OptionalValue>(r#"{"value":null,"extra":1}"#),
        Err(Unreadable::Shape(Mismatch::new("a key that OptionalValue does not have"))),
    );
    assert_eq!(shape(r#"{"at":[1.5,-2],"count":3,"kind":"Park"}"#), "missing field");
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5],"count":3,"kind":"Park"}"#), "expected an array of 2");
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5,-2,0],"count":3,"kind":"Park"}"#), "expected an array of 2");
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5,-2],"count":3.5,"kind":"Park"}"#), "not a whole number that fits u32");
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5,-2],"count":-1,"kind":"Park"}"#), "not a whole number that fits u32");
    assert_eq!(shape(r#"{"label":"Elm","at":[1.5,-2],"count":3,"kind":"park"}"#), "not a variant of Kind");
    assert_eq!(shape(r#"[]"#), "expected an object for Pin");
    assert!(matches!(from_str::<Pin>(r#"{"label":}"#), Err(Unreadable::Text(_))));

    let n = Value::Number;
    assert_eq!(u8::from_value(&n(255.0)), Ok(255));
    assert!(u8::from_value(&n(256.0)).is_err());
    assert_eq!(i64::from_value(&n(-9_007_199_254_740_992.0)), Err(Mismatch::new("a whole number beyond 2^53 - 1, which a JSON number may round")));
    assert_eq!(u64::from_value(&n(-1.0)), Err(Mismatch::new("not a whole number that fits u64")));
    assert!(i32::from_value(&n(0.5)).is_err());
    assert_eq!(Option::<u8>::from_value(&Value::Null), Ok(None));
}

#[test]
fn raw_identifiers_write_and_read_plain_json_names() {
    let raw = RawFields { r#type: "article".into(), r#ref: Some("source".into()), name: "Elm".into() };
    let text = to_string(&raw);
    assert_eq!(text, r#"{"type":"article","ref":"source","name":"Elm"}"#);
    assert_eq!(from_str::<RawFields>(&text), Ok(raw));

    let short = RawFields { r#type: "article".into(), r#ref: None, name: "Elm".into() };
    assert_eq!(from_str::<RawFields>(r#"{"type":"article","name":"Elm"}"#), Ok(short));
    assert!(from_str::<RawFields>(r#"{"r#type":"article","name":"Elm"}"#).is_err());
    let missing = Mismatch { why: "missing field", field: Some("type") };
    assert_eq!(from_str::<RawFields>(r#"{"name":"Elm"}"#), Err(Unreadable::Shape(missing)));

    assert_eq!(to_string(&RawVariant::r#match), r#""match""#);
    assert_eq!(from_str::<RawVariant>(r#""match""#), Ok(RawVariant::r#match));
    assert_eq!(
        from_str::<RawVariant>(r#""r#match""#),
        Err(Unreadable::Shape(Mismatch::new("not a variant of RawVariant"))),
    );
}

#[test]
fn missing_keys_are_not_explicit_null() {
    let missing = |field| Unreadable::Shape(Mismatch::new("missing field").in_field(field));
    assert_eq!(from_str::<RequiredValue>("{}"), Err(missing("value")));
    assert_eq!(
        from_str::<RequiredValue>(r#"{"value":null}"#),
        Ok(RequiredValue { value: Value::Null }),
    );
    assert_eq!(
        from_str::<RequiredValue>(r#"{"value":1}"#),
        Ok(RequiredValue { value: Value::Number(1.0) }),
    );

    assert_eq!(from_str::<RequiredUnit>("{}"), Err(missing("unit")));
    assert_eq!(
        from_str::<RequiredUnit>(r#"{"unit":null}"#),
        Ok(RequiredUnit { unit: () }),
    );
    assert_eq!(
        from_str::<RequiredUnit>(r#"{"unit":1}"#),
        Err(Unreadable::Shape(Mismatch::new("expected null").in_field("unit"))),
    );

    assert_eq!(from_str::<OptionalValue>("{}"), Ok(OptionalValue { value: None }));
    assert_eq!(
        from_str::<OptionalValue>(r#"{"value":null}"#),
        Ok(OptionalValue { value: None }),
    );
    assert_eq!(
        from_str::<OptionalValue>(r#"{"value":1}"#),
        Ok(OptionalValue { value: Some(Value::Number(1.0)) }),
    );
}

#[test]
fn an_integer_that_two_texts_could_mean_is_refused() {
    // 2^53 - 1 is the last whole number that no other whole number is read as.
    assert_eq!(from_str::<u64>("9007199254740991"), Ok(9_007_199_254_740_991));
    assert_eq!(from_str::<i64>("9007199254740991"), Ok(9_007_199_254_740_991));
    assert_eq!(from_str::<i64>("-9007199254740991"), Ok(-9_007_199_254_740_991));
    // 2^53 + 1 is read as 2^53, so neither can be told from the other.
    let mut taken = Vec::new();
    for text in ["9007199254740993", "9007199254740992", "18446744073709551615"] {
        taken.extend(from_str::<u64>(text).ok().map(|n| format!("{text} as u64 {n}")));
    }
    for text in ["9007199254740993", "-9007199254740993", "9007199254740992", "-9007199254740992", "-9223372036854775808"] {
        taken.extend(from_str::<i64>(text).ok().map(|n| format!("{text} as i64 {n}")));
    }
    assert!(taken.is_empty(), "{taken:#?}");
}

#[test]
fn a_mismatch_names_the_innermost_field() {
    for (text, why, field) in [
        (r#"{"latitude":1}"#, "missing field", Some("panels")),
        (r#"{"latitude":"1","panels":[]}"#, "expected a number", Some("latitude")),
        (r#"{"latitude":1,"panels":[],"albedo":"1"}"#, "expected a number", Some("albedo")),
        (r#"{"latitude":1,"panels":[1]}"#, "expected an object for Panel", Some("panels")),
        // The field of the record inside, not the one that holds it.
        (r#"{"latitude":1,"panels":[{"tilt":1,"azimuth":2},{"tilt":1}]}"#, "missing field", Some("azimuth")),
        (r#"{"latitude":1,"panels":[{"tilt":"1","azimuth":2}]}"#, "expected a number", Some("tilt")),
        (r#"{"latitude":1,"panels":[],"spare":{"tilt":1}}"#, "missing field", Some("azimuth")),
        // The whole value has no field.
        ("[]", "expected an object for Site", None),
    ] {
        assert_eq!(from_str::<Site>(text), Err(Unreadable::Shape(Mismatch { why, field })), "{text}");
    }
}

#[test]
fn a_mismatch_holds_nothing_from_the_text() {
    // An unknown key is not named, only the field whose record has it.
    for (text, why, field) in [
        (r#"{"latitude":1,"panels":[],"secret":1}"#, "a key that Site does not have", None),
        (r#"{"latitude":1,"panels":[{"tilt":1,"azimuth":2,"secret":3}]}"#, "a key that Panel does not have", Some("panels")),
        (r#"{"latitude":"secret","panels":[]}"#, "expected a number", Some("latitude")),
    ] {
        let error = from_str::<Site>(text).unwrap_err();
        assert_eq!(error, Unreadable::Shape(Mismatch { why, field }), "{text}");
        assert!(!format!("{error:?}").contains("secret"), "{error:?}");
    }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct Mount { pub tilt: f64, pub azimuth as "direction": f64 }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct Roof { pub panels: Vec<Mount>, pub spare: Option<Mount>, pub shape: Option<Shape>, pub at: (u8, i32) }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub enum Shape {
        Dot as "dot",
        Circle(f64),
        Poly(Vec<u8>),
        Rect { width: u32, r#type as "kind": Option<String> },
        Empty {},
    }
}

// The same form for types declared elsewhere.
#[derive(Debug, PartialEq)]
struct Tag { id: u8 }
crate::wire_struct!(Tag { id as "ID" });
#[derive(Debug, PartialEq)]
enum Sign { Stop, Speed(u8) }
crate::wire_enum!(Sign { Stop as "stop", Speed(u8) });

fn refused<T: Wire + std::fmt::Debug>(text: &str) -> (&'static str, String) {
    let value = decode(text).unwrap();
    let why = T::from_value(&value).expect_err(text).why;
    (why, path_to_error::<T>(&value).expect(text))
}

#[test]
fn a_renamed_field_is_written_and_read_by_its_json_name_only() {
    let panel = Mount { tilt: 30.0, azimuth: 180.0 };
    let text = to_string(&panel);
    assert_eq!(text, r#"{"tilt":30,"direction":180}"#);
    assert_eq!(from_str::<Mount>(&text), Ok(panel));
    assert!(from_str::<Mount>(r#"{"tilt":30,"azimuth":180}"#).is_err());
    assert_eq!(to_string(&Tag { id: 3 }), r#"{"ID":3}"#);
    assert_eq!(from_str::<Tag>(r#"{"ID":3}"#), Ok(Tag { id: 3 }));
}

#[test]
fn an_enum_reads_back_only_its_own_variants_and_data() {
    for (shape, text) in [
        (Shape::Dot, r#""dot""#),
        (Shape::Circle(1.5), r#"{"Circle":1.5}"#),
        (Shape::Poly(vec![3, 4]), r#"{"Poly":[3,4]}"#),
        (Shape::Rect { width: 2, r#type: Some("a".into()) }, r#"{"Rect":{"width":2,"kind":"a"}}"#),
        (Shape::Empty {}, r#"{"Empty":{}}"#),
    ] {
        assert_eq!(to_string(&shape), text);
        assert_eq!(from_str::<Shape>(text), Ok(shape));
    }
    assert_eq!(from_str::<Shape>(r#"{"Rect":{"width":2}}"#), Ok(Shape::Rect { width: 2, r#type: None }));
    assert_eq!(to_string(&Sign::Stop), r#""stop""#);
    assert_eq!(from_str::<Sign>(r#"{"Speed":30}"#), Ok(Sign::Speed(30)));

    let why = |text: &str| refused::<Shape>(text).0;
    assert_eq!(why(r#""Dot""#), "not a variant of Shape");
    assert_eq!(why(r#""Square""#), "not a variant of Shape");
    assert_eq!(why(r#"{"Square":1}"#), "not a variant of Shape");
    assert_eq!(why(r#"{}"#), "not a variant of Shape");
    assert_eq!(why(r#"{"Circle":1,"Poly":[]}"#), "not a variant of Shape");
    assert_eq!(why("7"), "not a variant of Shape");
    assert_eq!(why(r#""Circle""#), "a variant that needs its data");
    assert_eq!(why(r#""Empty""#), "a variant that needs its data");
    assert_eq!(why(r#"{"dot":null}"#), "a variant that takes no data");
    assert_eq!(why(r#"{"Rect":[2]}"#), "expected an object for a variant of Shape");
    assert_eq!(why(r#"{"Rect":{"width":2,"depth":1}}"#), "a key that a variant of Shape does not have");
    assert_eq!(why(r#"{"Rect":{}}"#), "missing field");
    assert_eq!(why(r#"{"Rect":{"width":4294967296}}"#), "not a whole number that fits u32");
}

#[test]
fn the_path_to_an_error_names_fields_places_and_variants() {
    let path = |text: &str| refused::<Roof>(text).1;
    let good = r#""at":[1,2]"#;
    let site = |panels: &str, rest: &str| format!(r#"{{"panels":{panels}{rest},{good}}}"#);
    assert_eq!(path(r#"{"at":[1,2]}"#), "panels");
    assert_eq!(path(&site("7", "")), "panels");
    assert_eq!(path(&site(r#"[{"tilt":1,"direction":2},{"tilt":1}]"#, "")), "panels[1].direction");
    assert_eq!(path(&site(r#"[{"tilt":"1","direction":2}]"#, "")), "panels[0].tilt");
    assert_eq!(path(&site("[]", r#","spare":{"tilt":1,"direction":[]}"#)), "spare.direction");
    assert_eq!(path(&site("[]", r#","shape":{"Poly":[0,256]}"#)), "shape.Poly[1]");
    assert_eq!(path(&site("[]", r#","shape":{"Rect":{"width":-1}}"#)), "shape.Rect.width");
    assert_eq!(path(&site("[]", r#","shape":{"Rect":{"width":1,"kind":2}}"#)), "shape.Rect.kind");
    assert_eq!(path(r#"{"panels":[],"at":[1,2.5]}"#), "at[1]");
    assert_eq!(path(r#"{"panels":[],"at":[1]}"#), "at");
    // A key that is not the type's is not repeated: the path ends at its object.
    assert_eq!(path(&site(r#"[{"tilt":1,"direction":2,"<secret>":3}]"#, "")), "panels[0]");
    assert_eq!(path(&site("[]", r#","shape":{"Rect":{"<secret>":1}}"#)), "shape.Rect");
    assert_eq!(path(&site("[]", r#","shape":{"<secret>":1}"#)), "shape");
    assert_eq!(path(&site("[]", r#","<secret>":1"#)), ".");
    assert_eq!(path("[]"), ".");
    assert_eq!(refused::<Vec<Mount>>("[7]").1, "[0]");
    assert_eq!(path_to_error::<Roof>(&decode(&site("[]", "")).unwrap()), None);
}

#[test]
fn two_names_that_are_one_json_name_are_told_apart() {
    use crate::wire::distinct;
    assert!(distinct(&[]));
    assert!(distinct(&["a", "b", "ab", "r#c"]));
    assert!(!distinct(&["a", "b", "a"]));
    assert!(!distinct(&["r#type", "type"]));
    assert!(!distinct(&["type", "r#type"]));
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub enum Expr {
        Lit(f64),
        Neg(Box<Expr>),
        Add { left: Box<Expr>, right: Box<Expr> },
        Note { of: Option<Box<Expr>>, a: (String, String, String, String), b: Vec<Vec<String>> },
    }
}

#[test]
fn a_type_that_holds_itself_reads_back_through_a_box() {
    let sum = Expr::Add { left: Box::new(Expr::Lit(1.0)), right: Box::new(Expr::Neg(Box::new(Expr::Lit(2.0)))) };
    let text = r#"{"Add":{"left":{"Lit":1},"right":{"Neg":{"Lit":2}}}}"#;
    assert_eq!(to_string(&sum), text);
    assert_eq!(from_str::<Expr>(text), Ok(sum));
    assert_eq!(refused::<Expr>(r#"{"Add":{"left":{"Lit":1},"right":{"Neg":{"Lit":""}}}}"#).1, "Add.right.Neg.Lit");
    // Nothing for a key that is absent, as for the `Option` in the box.
    assert_eq!(<Box<Option<u8>> as Wire>::from_missing(), Ok(Box::new(None)));
    assert_eq!(<Box<u8> as Wire>::from_missing(), Err(Mismatch::new("missing field")));
}

#[test]
fn the_deepest_text_that_decodes_reads_as_a_type_that_holds_itself() {
    let nested = |n: usize, leaf: &str| format!("{}{leaf}{}", r#"{"Neg":"#.repeat(n), "}".repeat(n));
    let deepest = nested(crate::MAX_DEPTH - 1, r#"{"Lit":0}"#);
    assert!(from_str::<Expr>(&deepest).is_ok());
    let value = decode(&nested(crate::MAX_DEPTH - 1, r#"{"Lit":""}"#)).unwrap();
    assert_eq!(path_to_error::<Expr>(&value), Some(format!("{}Lit", "Neg.".repeat(crate::MAX_DEPTH - 1))));
    let too_deep = nested(crate::MAX_DEPTH, r#"{"Lit":0}"#);
    assert!(matches!(from_str::<Expr>(&too_deep), Err(Unreadable::Text(_))));
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub enum Figure as tag "type" {
        Dot as "dot",
        Empty {},
        Circle as "circle" { radius: u32 },
        Rect { width: u32, r#ref as "label": Option<String> },
    }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    pub struct Drawing { pub figures: Vec<Figure> }
}

// The same form for a type declared elsewhere.
#[derive(Debug, PartialEq)]
enum Command { Stop, Go { speed: u8 } }
crate::wire_enum!(Command as tag "op" { Stop, Go { speed: u8 } });

#[test]
fn a_tagged_enum_writes_the_tag_first_and_reads_it_anywhere() {
    for (figure, text) in [
        (Figure::Dot, r#"{"type":"dot"}"#),
        (Figure::Empty {}, r#"{"type":"Empty"}"#),
        (Figure::Circle { radius: 2 }, r#"{"type":"circle","radius":2}"#),
        (Figure::Rect { width: 1, r#ref: Some("a".into()) }, r#"{"type":"Rect","width":1,"label":"a"}"#),
    ] {
        assert_eq!(to_string(&figure), text);
        assert_eq!(from_str::<Figure>(text), Ok(figure));
    }
    assert_eq!(from_str::<Figure>(r#"{"radius":2,"type":"circle"}"#), Ok(Figure::Circle { radius: 2 }));
    assert_eq!(from_str::<Figure>(r#"{"type":"Rect","width":1}"#), Ok(Figure::Rect { width: 1, r#ref: None }));
    assert_eq!(to_string(&Command::Go { speed: 3 }), r#"{"op":"Go","speed":3}"#);
    assert_eq!(from_str::<Command>(r#"{"op":"Stop"}"#), Ok(Command::Stop));
}

#[test]
fn a_tagged_enum_refuses_what_is_not_its_own_and_names_the_field() {
    for (text, why, field) in [
        (r#"{"radius":2}"#, "missing field", Some("type")),
        (r#"{}"#, "missing field", Some("type")),
        (r#"{"type":1,"radius":2}"#, "expected a string", Some("type")),
        (r#"{"type":null}"#, "expected a string", Some("type")),
        (r#"{"type":"Circle","radius":2}"#, "not a variant of Figure", Some("type")),
        (r#"{"type":"circle"}"#, "missing field", Some("radius")),
        (r#"{"type":"circle","radius":-1}"#, "not a whole number that fits u32", Some("radius")),
        (r#"{"type":"circle","radius":2,"<secret>":1}"#, "a key that a variant of Figure does not have", None),
        (r#"{"type":"dot","radius":2}"#, "a key that a variant of Figure does not have", None),
        (r#""dot""#, "expected an object for Figure", None),
        (r#"{"dot":{}}"#, "missing field", Some("type")),
        ("[]", "expected an object for Figure", None),
    ] {
        assert_eq!(from_str::<Figure>(text), Err(Unreadable::Shape(Mismatch { why, field })), "{text}");
    }
}

#[test]
fn the_path_into_a_tagged_enum_is_that_of_a_struct() {
    let path = |figure: &str| refused::<Drawing>(&format!(r#"{{"figures":[{{"type":"dot"}},{figure}]}}"#)).1;
    assert_eq!(path(r#"{"type":"circle","radius":"2"}"#), "figures[1].radius");
    assert_eq!(path(r#"{"type":"circle"}"#), "figures[1].radius");
    assert_eq!(path(r#"{"type":"Rect","width":1,"label":2}"#), "figures[1].label");
    assert_eq!(path(r#"{"radius":2}"#), "figures[1].type");
    assert_eq!(path(r#"{"type":7}"#), "figures[1].type");
    assert_eq!(path(r#"{"type":"<secret>"}"#), "figures[1].type");
    assert_eq!(path(r#"{"type":"dot","<secret>":1}"#), "figures[1]");
    assert_eq!(path("7"), "figures[1]");
}

/// The macros in a module with names of its own for what they are built from.
#[allow(dead_code)]
mod names_of_its_own {
    pub type Result<T> = std::result::Result<T, u8>;
    pub struct Option;
    pub struct String;
    pub struct Vec;
    pub struct Box;
    pub struct Value;

    crate::record! {
        #[derive(Debug, PartialEq)]
        pub struct Plain { pub x: u8 }
    }
    crate::record! {
        #[derive(Debug, PartialEq)]
        pub enum Choice { Unit, One(u8), Named { x: u8 } }
    }
    crate::record! {
        #[derive(Debug, PartialEq)]
        pub enum Marked as tag "t" { Unit, Named { x: u8 } }
    }

    pub mod variants {
        #[derive(Debug, PartialEq)]
        pub enum Mode { None, Some(u8), Ok, Err }
        #[allow(unused_imports)]
        use Mode::*;
        crate::wire_enum!(Mode { None, Some(u8), Ok, Err });
    }
}

#[test]
fn the_macros_do_not_depend_on_what_the_caller_calls_things() {
    use names_of_its_own::{variants::Mode, Choice, Marked, Plain};
    assert_eq!(from_str::<Plain>(&to_string(&Plain { x: 1 })), Ok(Plain { x: 1 }));
    for choice in [Choice::Unit, Choice::One(2), Choice::Named { x: 3 }] {
        assert_eq!(from_str::<Choice>(&to_string(&choice)), Ok(choice));
    }
    for marked in [Marked::Unit, Marked::Named { x: 4 }] {
        assert_eq!(from_str::<Marked>(&to_string(&marked)), Ok(marked));
    }
    for mode in [Mode::None, Mode::Some(2), Mode::Ok, Mode::Err] {
        assert_eq!(from_str::<Mode>(&to_string(&mode)), Ok(mode));
    }
}

#[test]
fn a_mismatch_names_a_renamed_field_by_its_json_name() {
    let field = |text: &str| Roof::from_value(&decode(text).unwrap()).expect_err(text).field;
    assert_eq!(field(r#"{"panels":[{"tilt":1}],"at":[1,2]}"#), Some("direction"));
    assert_eq!(field(r#"{"panels":[],"shape":{"Rect":{"width":1,"kind":2}},"at":[1,2]}"#), Some("kind"));
    assert_eq!(field(r#"{"panels":[],"shape":{"Circle":""},"at":[1,2]}"#), Some("shape"));
}

#[test]
fn a_refusal_shows_itself_and_is_an_error() {
    let shown = |text: &str| {
        let error: Box<dyn std::error::Error> = Box::new(from_str::<Pin>(text).expect_err(text));
        error.to_string()
    };
    assert_eq!(shown("[]"), "expected an object for Pin");
    assert_eq!(shown(r#"{"label":1}"#), "field `label`: expected a string");
    assert_eq!(shown("x"), format!("not JSON: {} at byte 0", decode("x").expect_err("x").why));
    let mismatch: &dyn std::error::Error = &Mismatch::new("missing field").in_field("at");
    assert_eq!(mismatch.to_string(), "field `at`: missing field");
}

// As many variants without data as one `record!` is asked to take: no step of the macro may be one per variant.
crate::record! {
    #[derive(Debug, PartialEq)]
    enum Many {
        V0, V1, V2, V3, V4, V5, V6, V7,
        V8, V9, V10, V11, V12, V13, V14, V15,
        V16, V17, V18, V19, V20, V21, V22, V23,
        V24, V25, V26, V27, V28, V29, V30, V31,
        V32, V33, V34, V35, V36, V37, V38, V39,
        V40, V41, V42, V43, V44, V45, V46, V47,
        V48, V49, V50, V51, V52, V53, V54, V55,
        V56, V57, V58, V59, V60, V61, V62, V63,
        V64, V65, V66, V67, V68, V69, V70, V71,
        V72, V73, V74, V75, V76, V77, V78, V79,
        V80, V81, V82, V83, V84, V85, V86, V87,
        V88, V89, V90, V91, V92, V93, V94, V95,
        V96, V97, V98, V99, V100, V101, V102, V103,
        V104, V105, V106, V107, V108, V109, V110, V111,
        V112, V113, V114, V115, V116, V117, V118, V119,
        V120, V121, V122, V123, V124, V125, V126, V127,
    }
}

crate::record! {
    #[derive(Debug, PartialEq)]
    enum Renamed {
        V0 as "n0", V1 as "n1", V2 as "n2", V3 as "n3", V4 as "n4", V5 as "n5", V6 as "n6", V7 as "n7",
        V8 as "n8", V9 as "n9", V10 as "n10", V11 as "n11", V12 as "n12", V13 as "n13", V14 as "n14", V15 as "n15",
        V16 as "n16", V17 as "n17", V18 as "n18", V19 as "n19", V20 as "n20", V21 as "n21", V22 as "n22", V23 as "n23",
        V24 as "n24", V25 as "n25", V26 as "n26", V27 as "n27", V28 as "n28", V29 as "n29", V30 as "n30", V31 as "n31",
        V32 as "n32", V33 as "n33", V34 as "n34", V35 as "n35", V36 as "n36", V37 as "n37", V38 as "n38", V39 as "n39",
        V40 as "n40", V41 as "n41", V42 as "n42", V43 as "n43", V44 as "n44", V45 as "n45", V46 as "n46", V47 as "n47",
        V48 as "n48", V49 as "n49", V50 as "n50", V51 as "n51", V52 as "n52", V53 as "n53", V54 as "n54", V55 as "n55",
        V56 as "n56", V57 as "n57", V58 as "n58", V59 as "n59", V60 as "n60", V61 as "n61", V62 as "n62", V63 as "n63",
        V64 as "n64", V65 as "n65", V66 as "n66", V67 as "n67", V68 as "n68", V69 as "n69", V70 as "n70", V71 as "n71",
        V72 as "n72", V73 as "n73", V74 as "n74", V75 as "n75", V76 as "n76", V77 as "n77", V78 as "n78", V79 as "n79",
        V80 as "n80", V81 as "n81", V82 as "n82", V83 as "n83", V84 as "n84", V85 as "n85", V86 as "n86", V87 as "n87",
        V88 as "n88", V89 as "n89", V90 as "n90", V91 as "n91", V92 as "n92", V93 as "n93", V94 as "n94", V95 as "n95",
        V96 as "n96", V97 as "n97", V98 as "n98", V99 as "n99", V100 as "n100", V101 as "n101", V102 as "n102", V103 as "n103",
        V104 as "n104", V105 as "n105", V106 as "n106", V107 as "n107", V108 as "n108", V109 as "n109", V110 as "n110", V111 as "n111",
        V112 as "n112", V113 as "n113", V114 as "n114", V115 as "n115", V116 as "n116", V117 as "n117", V118 as "n118", V119 as "n119",
        V120 as "n120", V121 as "n121", V122 as "n122", V123 as "n123", V124 as "n124", V125 as "n125", V126 as "n126", V127 as "n127",
    }
}

#[test]
fn an_enum_of_128_variants_without_data_reads_back() {
    assert_eq!(to_string(&Many::V127), "\"V127\"");
    assert_eq!(from_str::<Many>("\"V0\""), Ok(Many::V0));
    assert_eq!(to_string(&Renamed::V127), "\"n127\"");
    assert_eq!(from_str::<Renamed>("\"n0\""), Ok(Renamed::V0));
    assert!(from_str::<Renamed>("\"V0\"").is_err());
}
