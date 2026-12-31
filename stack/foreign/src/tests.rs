//! Tests of `foreign`. Each module is for one system, so its tests run only there: `prng` and `file` on Windows
//! (`stack\test.ps1 foreign`), `webview` on macOS. On any other system the crate is empty.

#[cfg(target_os = "macos")]
mod webview {
    use crate::webview::{Act, App, Error, Follow, Happened, Program, Request, Response, hotkey, quit, run};

    struct Owner(#[allow(dead_code)] std::sync::Arc<()>);

    impl Program for Owner {
        fn serve(&mut self, _: u64, _: &Request<'_>) -> Response {
            Response { status: 200, content_type: String::new(), body: Vec::new() }
        }
        fn happened(&mut self, _: u64, _: Happened) {}
        fn chosen(&mut self, _: u64) {}
        fn pressed(&mut self, _: u64) {}
        fn refused(&mut self, _: u64, _: hotkey::Refusal) {}
        fn next(&mut self) -> Option<(u64, Act)> {
            None
        }
    }

    /// The window itself needs the main thread, which the test runner keeps: `stack/ui-desktop/test.py`
    /// opens a real one.
    #[test]
    fn a_window_off_the_main_thread_is_refused_and_its_answers_are_dropped() {
        let owned = std::sync::Arc::new(());
        let kept = owned.clone();
        let result = std::thread::spawn(move || {
            quit(); // with no window, nothing
            let app = App { title: "t", visible: false, scheme: "app", url: "app://localhost/", follow: |_, _| Follow::Refuse };
            run(&app, Box::new(Owner(kept)))
        });
        assert_eq!(result.join().unwrap(), Err(Error::NotMainThread));
        assert_eq!(std::sync::Arc::strong_count(&owned), 1);
    }
}

#[cfg(target_os = "macos")]
mod platform {
    use crate::platform::{Media, answer, ask_media, badge, declared, media_status};

    /// This test program is not in an app, so it has no `Info.plist`; `stack/ui-desktop/native.py` has one.
    #[test]
    fn without_a_reason_in_info_plist_nothing_is_asked() {
        for media in [Media::Camera, Media::Microphone] {
            assert!(!declared(media.key()));
            assert!(!ask_media(media));
            assert!(media_status(media).is_some_and(|status| (0..4).contains(&status)), "{media:?}");
        }
    }

    /// `ask_media` gets this far only in an app with a reason, so the class of its block is looked up here.
    #[test]
    fn macos_has_the_class_of_the_block_and_it_is_looked_up_once() {
        let first = answer().expect("the class of a block");
        assert!(std::ptr::eq(first, answer().unwrap()));
    }

    #[test]
    fn the_dock_icon_is_left_alone_without_a_window() {
        assert_eq!(badge("3"), None);
    }
}

#[cfg(windows)]
mod file {
    use crate::file::path;
    use std::fs;

    /// Its folder has a name of 200 characters three times, so that the path does not fit in the first buffer.
    #[test]
    fn the_path_of_an_open_file_is_where_it_is_now() {
        let top = fs::canonicalize(std::env::temp_dir()).unwrap().join(format!("foreign-file-{}", std::process::id()));
        let deep = (0..3).fold(top.clone(), |folder, _| folder.join("n".repeat(200)));
        fs::create_dir_all(&deep).unwrap();
        for folder in [&top, &deep] {
            let (before, after) = (folder.join("before.txt"), folder.join("after.txt"));
            fs::write(&before, b"page").unwrap();
            let file = fs::File::open(&before).unwrap();
            assert_eq!(path(&file).unwrap().unwrap(), fs::canonicalize(&before).unwrap());
            fs::rename(&before, &after).unwrap();
            assert_eq!(path(&file).unwrap().unwrap(), after);
        }
        fs::remove_dir_all(&top).unwrap();
    }
}

#[cfg(windows)]
mod prng {
    use crate::prng::process_prng;

    #[test]
    fn an_empty_buffer_is_success_at_once() {
        assert!(process_prng(&mut []));
    }

    #[test]
    fn the_system_fills_every_byte_of_every_size_and_two_fills_differ() {
        for len in [1usize, 2, 31, 32, 33, 255, 256, 4097, 70_000] {
            let mut buf = vec![0u8; len];
            assert!(process_prng(&mut buf), "ProcessPrng said no for {len} bytes");
            for piece in buf.chunks(4096).filter(|p| p.len() >= 16) {
                assert!(piece.iter().any(|&b| b != 0), "a piece of a {len}-byte fill was left empty");
            }
            // The very end, so that a call that fills too little is seen at once.
            let tail = &buf[len.saturating_sub(16)..];
            assert!(len < 16 || tail.iter().any(|&b| b != 0), "the end of {len} bytes was not written");
        }
        let mut a = [0u8; 32];
        let mut b = [0u8; 32];
        assert!(process_prng(&mut a) && process_prng(&mut b));
        assert_ne!(a, b, "two 32-byte fills were equal (chance 2^-256)");
        assert_ne!(a, [0u8; 32]);
    }

    #[test]
    fn a_large_buffer_is_filled_by_one_call_and_about_half_of_its_bits_are_ones() {
        let len = 33 << 20;
        let mut buf = vec![0u8; len];
        assert!(process_prng(&mut buf));
        let tail = &buf[len - (1 << 20)..];
        assert!(tail.chunks(4096).all(|p| p.iter().any(|&b| b != 0)), "the end was not written");
        // 4,194,304 of 8,388,608 bits, a standard deviation of 1,448, six deviations allowed (as in
        // `crypto::random`): finds a source that is broken in an obvious way, nothing finer.
        let ones: u64 = tail.iter().map(|b| u64::from(b.count_ones())).sum();
        assert!(ones.abs_diff(4_194_304) < 8_700, "{ones} one bits in a MiB");
    }
}

#[test]
fn what_rattle_gets_for_files_has_the_same_functions() {
    let names = |text: &str| {
        let public = text.lines().filter_map(|line| line.strip_prefix("pub fn "));
        let mut names: Vec<String> = public.map(|rest| rest.split('(').next().unwrap_or(rest).to_string()).collect();
        names.sort();
        names
    };
    assert_eq!(names(include_str!("files_none.rs")), names(include_str!("files.rs")));
}
