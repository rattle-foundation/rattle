#[macro_export]
macro_rules! define { () => { macro_rules! println { ("mine") => { ::std::print!("theirs\n") } } } }
