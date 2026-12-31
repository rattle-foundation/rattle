//! A render failure replaces just the subtree owned by its boundary.
//! Failures travel through `Result` so a nested component can use `?`
//! without changing where the error came from. Panics are not caught.

use ui::element::Element;

/// Attach the component's name where the render error originates.
#[derive(Debug, PartialEq)]
pub struct Failure<E> {
    pub component: &'static str,
    pub error: E,
}

/// Keep one boundary per independently recoverable subtree in the app state.
/// Render on mount and when inputs change. Reading the view never retries.
pub struct Boundary<E> {
    child: Result<Element, Failure<E>>,
}

impl<E> Boundary<E> {
    pub fn new(render: impl FnOnce() -> Result<Element, Failure<E>>) -> Self {
        Self { child: render() }
    }

    /// Render with new inputs unless the fallback is waiting for a retry.
    pub fn refresh(&mut self, render: impl FnOnce() -> Result<Element, Failure<E>>) {
        if self.child.is_ok() {
            self.child = render();
        }
    }

    /// Handle a retry message with the latest inputs. Ignore a second click
    /// if the first one already restored the child.
    pub fn retry(&mut self, render: impl FnOnce() -> Result<Element, Failure<E>>) {
        if self.child.is_err() {
            self.child = render();
        }
    }

    /// The fallback can show the cause and emit a retry event. A failure of
    /// the retry itself replaces the previous cause.
    pub fn view(&self, fallback: impl FnOnce(&Failure<E>) -> Element) -> Element {
        match &self.child {
            Ok(child) => child.clone(),
            Err(failure) => fallback(failure),
        }
    }
}

impl<E> std::fmt::Display for Failure<E> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Failure { component, .. } => write!(f, "the component {component} failed"),
        }
    }
}

impl<E> std::error::Error for Failure<E>
where
    E: std::error::Error + 'static,
{
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        Some(&self.error)
    }
}
