pub struct Marker;
impl PartialEq<Marker> for i32 { fn eq(&self, _: &Marker) -> bool { false } }
impl std::str::FromStr for Marker { type Err = u8; fn from_str(_: &str) -> Result<Marker, u8> { Ok(Marker) } }
