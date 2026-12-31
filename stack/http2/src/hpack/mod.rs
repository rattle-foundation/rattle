//! HPACK primitives (RFC 7541): integer prefix coding, Huffman coding, and
//! static/dynamic header tables, and whole header blocks.

pub mod block;
pub mod huffman;
pub mod integer;
pub mod table;

pub use block::{Decoder, Encoder, Header, DEFAULT_TABLE_SIZE};
pub use table::{DynamicTable, Entry, Lookup, ENTRY_OVERHEAD, STATIC_LEN, STATIC_TABLE};

/// Errors returned when encoding or decoding HPACK primitives.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    /// Prefix bit width was not in `1..=8`.
    InvalidPrefix,
    /// Input ended before an integer or a string completed.
    Truncated,
    /// Decoded integer exceeded `u64` or continuation-byte limits.
    IntegerOverflow,
    /// Huffman string had invalid or overlong (`> 7` bits) padding.
    InvalidHuffmanPadding,
    /// Huffman string contained an explicit `EOS` symbol.
    HuffmanEos,
    /// An index of 0, or past the end of the static and dynamic tables.
    InvalidIndex,
    /// A dynamic table size update above the limit the settings allow.
    TableSizeTooLarge,
    /// A dynamic table size update after the first field of a block.
    MisplacedSizeUpdate,
    /// The decoded header list is over its size limit.
    HeaderListTooLarge,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Error::InvalidPrefix => f.write_str("the prefix width is not 1 to 8"),
            Error::Truncated => f.write_str("the header block ends too early"),
            Error::IntegerOverflow => f.write_str("an integer is too large"),
            Error::InvalidHuffmanPadding => f.write_str("the padding of a Huffman string is wrong"),
            Error::HuffmanEos => f.write_str("a Huffman string holds the end symbol"),
            Error::InvalidIndex => f.write_str("an index is outside the header tables"),
            Error::TableSizeTooLarge => f.write_str("the table size is over the limit"),
            Error::MisplacedSizeUpdate => f.write_str("a table size update comes after a field"),
            Error::HeaderListTooLarge => f.write_str("the header list is over the limit"),
        }
    }
}

impl std::error::Error for Error {}
