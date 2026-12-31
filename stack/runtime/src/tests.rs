mod executor;
mod future;
#[cfg(any(unix, windows))]
mod net;
#[cfg(any(unix, windows))]
mod stop;
mod time;

#[test]
fn an_error_goes_through_question_mark() {
    fn through<E: std::error::Error + 'static>(error: E) -> Result<(), Box<dyn std::error::Error>> {
        Err::<(), E>(error)?;
        Ok(())
    }
    fn text<E: std::error::Error + 'static>(error: E) -> String {
        through(error).unwrap_err().to_string()
    }
    assert_eq!(text(crate::JoinError::Panicked("s3cret".to_string())), "the task panicked");
    assert_eq!(text(crate::Elapsed), "the time ran out");
}
