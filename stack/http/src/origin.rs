//! Whether the `Origin` that a browser sent (RFC 6454 section 7) is this site.

/// Whether `origin` names `host`, the request's `Host`: `http://` or `https://`, then the host with its port as
/// `Host` has them, in any case, and nothing after. `over_tls` says that browsers reach this site over TLS: then
/// only an `https://` origin is this site, since a page of the same name that came over plain HTTP may be
/// anyone's. With `false`, both schemes are taken.
pub fn is_this_site(origin: &str, host: &str, over_tls: bool) -> bool {
    let authority = origin.strip_prefix("https://").or_else(|| origin.strip_prefix("http://").filter(|_| !over_tls));
    authority.is_some_and(|authority| authority.eq_ignore_ascii_case(host))
}

/// Whether `host`, a `Host` with or without a port, names this computer itself: `localhost`, an IPv4 address in
/// 127.0.0.0/8 or `[::1]`. Nobody elsewhere on the network can serve a page under such a name.
pub fn is_loopback(host: &str) -> bool {
    if let Some(rest) = host.strip_prefix('[') {
        return rest.split_once(']').is_some_and(|(address, _)| address == "::1");
    }
    let name = host.split_once(':').map_or(host, |(name, _)| name);
    let four = name.split('.').count() == 4 && name.split('.').all(|part| part.parse::<u8>().is_ok());
    name.eq_ignore_ascii_case("localhost") || (four && name.starts_with("127."))
}

/// What [`is_this_site`] takes as `over_tls` when an app has said neither that it is reached over TLS nor that it
/// is served over plain HTTP: a proxy may end TLS in front, so only a loopback host, or a browser that says
/// itself where the page is from (`sec_fetch_site`, which covers the scheme), lets `http://` through.
pub fn needs_https(host: Option<&str>, sec_fetch_site: Option<&str>) -> bool {
    sec_fetch_site.is_none() && !host.is_some_and(is_loopback)
}
