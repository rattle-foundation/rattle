//! `Wire`, `record!`, `to_string` and `from_str`: a declared type reads
//! back only from values of its own shape.

use crate::{from_str, to_string, Mismatch, Unreadable, Value, Wire};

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
    assert_eq!(i64::from_value(&n(-9_007_199_254_740_992.0)), Ok(-9_007_199_254_740_992));
    assert!(u64::from_value(&n(9_007_199_254_740_994.0)).is_err(), "an integer past 2^53 was rounded");
    assert!(i32::from_value(&n(0.5)).is_err());
    assert_eq!(Option::<u8>::from_value(&Value::Null), Ok(None));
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
