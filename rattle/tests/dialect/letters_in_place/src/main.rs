// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Rust has `make_ascii_lowercase` on `str`, where a dot on a `String` finds it. Our library has it on `String`. A
//! program's trait with a method of that name hides it only where it does in Rust.

/// The trait is another type's.
mod another_type {
    trait Letters {
        fn make_ascii_lowercase(&mut self) -> usize;
        fn make_ascii_uppercase(&mut self) -> usize;
    }

    struct Words(Vec<String>);

    impl Letters for Words {
        fn make_ascii_lowercase(&mut self) -> usize {
            for word in &mut self.0 {
                word.make_ascii_lowercase();
            }
            self.0.len()
        }

        fn make_ascii_uppercase(&mut self) -> usize {
            self.0.iter_mut().for_each(|word| word.make_ascii_uppercase());
            self.0.len()
        }
    }

    fn lower(text: &mut String) {
        text.make_ascii_lowercase();
    }

    pub fn run() {
        let mut words = Words(vec![String::from("One"), String::from("Two")]);
        println!("{} {:?}", words.make_ascii_lowercase(), words.0);
        println!("{} {:?}", words.make_ascii_uppercase(), words.0);
        let mut text = String::from("Three");
        lower(&mut text);
        println!("{text}");
        text.make_ascii_uppercase();
        println!("{text}");
    }
}

/// For `str`, whose own method comes first.
mod for_text {
    trait Letters {
        fn make_ascii_lowercase(&mut self) {
            println!("the trait's");
        }
    }

    impl Letters for str {}

    pub fn run() {
        let mut text = String::from("Four");
        text.make_ascii_lowercase();
        println!("{text}");
    }
}

/// For `String`, which comes before `str`.
mod for_string {
    trait Letters {
        fn make_ascii_lowercase(&mut self) -> &'static str;
    }

    impl Letters for String {
        fn make_ascii_lowercase(&mut self) -> &'static str {
            "the String's"
        }
    }

    pub fn run() {
        let mut text = String::from("Five");
        println!("{} {}", text.make_ascii_lowercase(), String::make_ascii_lowercase(&mut text));
        println!("{text}");
    }
}

/// For anything, so for `String` too.
mod for_all {
    trait Letters {
        fn make_ascii_uppercase(&mut self) -> &'static str {
            "anything's"
        }
    }

    impl<T> Letters for T {}

    pub fn run() {
        let mut text = String::from("Six");
        println!("{}", text.make_ascii_uppercase());
        println!("{text}");
    }
}

/// For `&mut String`, which is the receiver itself, so it comes before the `String` and its `str`.
mod for_the_borrow {
    trait Letters {
        fn make_ascii_lowercase(&mut self);
        fn make_ascii_uppercase(self) -> usize;
    }

    impl Letters for &mut String {
        fn make_ascii_lowercase(&mut self) {
            self.push_str(" the trait's");
        }

        fn make_ascii_uppercase(self) -> usize {
            self.len()
        }
    }

    fn change(mut text: &mut String) -> usize {
        text.make_ascii_lowercase();
        text.make_ascii_uppercase()
    }

    pub fn run() {
        let mut text = String::from("Seven");
        println!("{}", change(&mut text));
        text.make_ascii_uppercase();
        println!("{text}");
    }
}

/// For any `&mut`.
mod for_any_borrow {
    trait Letters {
        fn make_ascii_lowercase(&mut self) -> &'static str {
            "a borrow's"
        }
    }

    impl<T: ?Sized> Letters for &mut T {}

    pub fn run() {
        let mut all = vec![String::from("Eight"), String::from("Nine")];
        for mut text in all.iter_mut() {
            println!("{}", text.make_ascii_lowercase());
        }
        all[1].make_ascii_lowercase();
        println!("{all:?}");
    }
}

/// By `&self` for a `&str`, which would take a `&&str`. So the text's own comes first.
mod for_a_reference {
    trait Letters {
        fn make_ascii_lowercase(&self) -> String;
        fn make_ascii_uppercase(self) -> String;
    }

    impl Letters for &str {
        fn make_ascii_lowercase(&self) -> String {
            self.to_ascii_lowercase()
        }

        fn make_ascii_uppercase(self) -> String {
            self.to_ascii_uppercase()
        }
    }

    pub fn run() {
        let mut text = String::from("Ten");
        text.make_ascii_lowercase();
        println!("{text} {}", text.make_ascii_uppercase());
        println!("{}", "TEN".make_ascii_lowercase());
        println!("{text}");
    }
}

/// With a bound that `String` doesn't meet, or for another type's reference or slice.
mod for_others {
    trait Letters {
        fn make_ascii_lowercase(&self) -> &'static str {
            "a copy's"
        }
    }

    impl<T: Copy> Letters for T {}

    struct Name(String);

    trait Upper {
        fn make_ascii_uppercase(self) -> String;
    }

    impl Upper for &Name {
        fn make_ascii_uppercase(self) -> String {
            self.0.to_ascii_uppercase()
        }
    }

    impl Upper for &[u8] {
        fn make_ascii_uppercase(self) -> String {
            String::from_utf8_lossy(self).to_uppercase()
        }
    }

    pub fn run() {
        let mut text = String::from("Eleven");
        text.make_ascii_lowercase();
        println!("{text}");
        text.make_ascii_uppercase();
        println!("{text} {}", 'x'.make_ascii_lowercase());
        println!("{}", Name(String::from("twelve")).make_ascii_uppercase());
        println!("{}", b"twelve"[..].make_ascii_uppercase());
    }
}

/// What has no `self` is never found by a dot.
mod without_self {
    trait Letters {
        #[allow(non_upper_case_globals)]
        const make_ascii_uppercase: u8;

        fn make_ascii_lowercase(text: &str) -> String;
    }

    impl Letters for String {
        const make_ascii_uppercase: u8 = 13;

        fn make_ascii_lowercase(text: &str) -> String {
            text.to_ascii_lowercase()
        }
    }

    pub fn run() {
        let mut text = String::from("Thirteen");
        text.make_ascii_uppercase();
        println!("{text}");
        text.make_ascii_lowercase();
        println!("{text}");
        println!("{} {}", String::make_ascii_uppercase, String::make_ascii_lowercase("AB"));
    }
}

fn main() {
    another_type::run();
    for_text::run();
    for_string::run();
    for_all::run();
    for_the_borrow::run();
    for_any_borrow::run();
    for_a_reference::run();
    for_others::run();
    without_self::run();
}
