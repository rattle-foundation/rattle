// SPDX-License-Identifier: Apache-2.0

//! Pure-Rust SPIR-V 1.0 compute shader emitter and dynamic Vulkan 1.0 launcher.

pub mod ptx;
pub mod runtime;
pub mod spirv;

pub use runtime::{Arg, Error, LOCAL_SIZE_X, VulkanDevice};
pub use spirv::{
    SPIRV_MAGIC, SPIRV_VERSION_1_0, emit_saxpy, emit_squared_relu, emit_vector_add, words_to_bytes,
};

/// Writes `text` to `out`. A reader that has gone, such as `head` when it has its lines, has what it
/// wanted: that is no error.
pub fn print(text: &str, out: &mut impl std::io::Write) -> Result<(), String> {
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(error) if error.kind() != std::io::ErrorKind::BrokenPipe => Err(format!("can't write to standard output: {error}")),
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests;
#[cfg(test)]
mod ptx_tests;
