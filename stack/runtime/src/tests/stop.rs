//! `stop`: a held request to stop is waited for, and does not end the program.

/// In a process of its own, so that a fault ends that process and not the tests. Not with Rattle: its standard
/// library has no `Command`.
#[cfg(all(unix, panic = "unwind"))]
#[test]
fn a_held_stop_request_is_waited_for_and_does_not_end_the_program() {
    unsafe extern "C" {
        fn raise(signal: i32) -> i32;
    }
    let name = "tests::stop::a_held_stop_request_is_waited_for_and_does_not_end_the_program";
    if let Ok(signal) = std::env::var("STOP_CHILD") {
        let stop = crate::stop::hold().unwrap();
        let signal: i32 = signal.parse().unwrap();
        // SAFETY: `raise` takes a number; the signal is held back, so it stays pending for this thread.
        assert_eq!(unsafe { raise(signal) }, 0);
        assert_eq!(stop.wait().unwrap(), signal);
        return;
    }
    for signal in [2, 15] {
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args([name, "--exact"])
            .env("STOP_CHILD", signal.to_string())
            .output()
            .unwrap()
            .status;
        assert!(status.success(), "signal {signal}: {status}");
    }
}

#[cfg(windows)]
#[test]
fn a_console_event_is_waited_for() {
    let stop = crate::stop::hold().unwrap();
    assert_eq!(crate::stop::asked(1), 1);
    assert_eq!(stop.wait().unwrap(), 1);
}
