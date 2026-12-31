//! Name constraints (RFC 5280 section 4.2.1.10) for the names of one certificate.
//!
//! A CA that has the extension limits the names of the certificates below it in the path: the
//! server's own, and those intermediates that are not self-issued. Three kinds of name are
//! applied: host names (`dNSName`) and addresses (`iPAddress`) of the `subjectAltName`, and
//! directory names (`directoryName`), of the `subjectAltName` and the subject. The common name is
//! not a host name here. The rules, each with its test:
//!
//! - A name of a kind that has a permitted subtree has to be in one of them, and a name in an
//!   excluded subtree is refused, and the excluded subtree wins
//!   (`a_name_has_to_be_in_a_permitted_subtree_and_not_in_an_excluded_one`).
//! - A kind with no subtree limits nothing, and neither does a certificate that has no name of the kind
//!   (`a_kind_with_no_subtree_limits_nothing`).
//! - A host name constraint `example.com` holds for `example.com` and for every name below it; `.example.com`
//!   for every name below it and not for `example.com`; the empty one for every name. Case does not
//!   matter, and labels are whole (`a_host_name_constraint_holds_for_the_name_and_those_below_it`).
//! - A wildcard name `*.example.com` is taken for the names it stands for, `label.example.com` for every label: it is
//!   refused if one of them is excluded, or if all of them are not inside a permitted subtree (so a CA that may issue
//!   for `x.example.com` only cannot issue `*.example.com`) (`a_wildcard_is_checked_for_what_it_stands_for`).
//! - An address constraint is an address and a mask of the same length, 4 or 16 bytes each; an address of the
//!   other length is not in it (`an_address_is_in_a_subtree_if_the_masked_bytes_are_equal`).
//! - A directory name is in a subtree if the subtree's relative distinguished names are its first ones
//!   (`a_directory_name_has_to_be_in_a_permitted_subtree_and_not_in_an_excluded_one`). Two values are
//!   equal if their bytes are, or if both are plain ASCII text that differs in case and spaces only. In an
//!   RDN of several attributes each attribute of the name answers for one of the subtree's at most
//!   (`an_attribute_of_a_directory_name_serves_once_in_a_permitted_subtree`,
//!   `an_attribute_of_a_directory_name_serves_once_in_an_excluded_subtree`).
//!   Other values that differ (text beyond ASCII, BMPString, TeletexString) cannot be compared without
//!   the string preparation of RFC 4518, which is not here: then the name counts as outside a permitted
//!   subtree and as inside an excluded one (`a_directory_name_that_cannot_be_compared_is_refused`).
//! - A constraint of another kind (an e-mail name, a URI, an other name, a registered identifier) in a
//!   critical extension is `UnsupportedConstraint` whatever the names are
//!   (`a_critical_constraint_of_another_kind_is_not_trusted`); in a non-critical one it is
//!   `UnsupportedConstraint` if a certificate below has a name of that kind, for e-mail names also an
//!   `emailAddress` in the subject (`a_constraint_that_is_not_read_refuses_a_name_of_its_kind`).
//! - At most 250,000 comparisons of a name with a subtree for one call, and then `TooMuchWork`
//!   (`the_comparisons_have_a_budget`). A name and a subtree of two kinds count as well
//!   (`a_name_and_a_subtree_of_two_kinds_are_a_comparison`).
//!
//! The names and the constraints are public data. The code is plain and makes no constant-time claim.

use crate::der::{tag, Tlv};
use crate::extensions::NameConstraints;
use crate::name::{GeneralName, Name};
use crate::oid;
use crate::verify::{VerifyError, MAX_NAME_COMPARISONS};
use crate::Certificate;

/// Checks the names of `cert` against `nc`, and counts the comparisons in `used`.
pub(crate) fn apply(nc: &NameConstraints<'_>, critical: bool, cert: &Certificate<'_>, used: &mut usize) -> Result<(), VerifyError> {
    let supported = |g: &GeneralName<'_>| matches!(g, GeneralName::DnsName(_) | GeneralName::IpAddress(_) | GeneralName::DirectoryName(_));
    if critical && !nc.permitted.iter().chain(&nc.excluded).all(supported) {
        return Err(VerifyError::UnsupportedConstraint);
    }
    let permits_dns = nc.permitted.iter().any(|g| matches!(g, GeneralName::DnsName(_)));
    let permits_ip = nc.permitted.iter().any(|g| matches!(g, GeneralName::IpAddress(_)));
    let permits_dn = nc.permitted.iter().any(|g| matches!(g, GeneralName::DirectoryName(_)));
    // A constraint that is not read (and here not critical) may not have a name to limit.
    let mut unread = [false; KINDS];
    for constraint in nc.permitted.iter().chain(&nc.excluded).filter(|g| !supported(g)) {
        unread[kind(constraint)] = true;
    }
    let names = cert.extensions.subject_alt_name.iter().flatten();
    if names.clone().any(|n| unread[kind(n)]) || (unread[RFC822] && cert.subject.attribute(oid::EMAIL_ADDRESS).is_some()) {
        return Err(VerifyError::UnsupportedConstraint);
    }
    // The subject is a directory name, if there is a constraint on those and it is not empty.
    let limits_dn = nc.permitted.iter().chain(&nc.excluded).any(|g| matches!(g, GeneralName::DirectoryName(_)));
    let subject = [GeneralName::DirectoryName(cert.subject)];
    let subject = subject.iter().filter(|_| limits_dn && !cert.subject.is_empty());
    for name in subject.chain(names.filter(|n| supported(n))) {
        for excluded in &nc.excluded {
            spend(used)?;
            if within(name, excluded, true, used)? {
                return Err(VerifyError::ConstraintViolated);
            }
        }
        let limited = if matches!(name, GeneralName::DnsName(_)) { permits_dns } else { permits_ip };
        let limited = if matches!(name, GeneralName::DirectoryName(_)) { permits_dn } else { limited };
        if !limited {
            continue;
        }
        let mut found = false;
        for permitted in &nc.permitted {
            spend(used)?;
            if within(name, permitted, false, used)? {
                found = true;
                break;
            }
        }
        if !found {
            return Err(VerifyError::ConstraintViolated);
        }
    }
    Ok(())
}

const RFC822: usize = 1;
const KINDS: usize = 9;

/// The tag number of the choice.
fn kind(name: &GeneralName<'_>) -> usize {
    match name {
        GeneralName::OtherName(_) => 0,
        GeneralName::Rfc822Name(_) => RFC822,
        GeneralName::DnsName(_) => 2,
        GeneralName::X400Address(_) => 3,
        GeneralName::DirectoryName(_) => 4,
        GeneralName::EdiPartyName(_) => 5,
        GeneralName::Uri(_) => 6,
        GeneralName::IpAddress(_) => 7,
        GeneralName::RegisteredId(_) => 8,
    }
}

fn spend(used: &mut usize) -> Result<(), VerifyError> {
    *used += 1;
    if *used > MAX_NAME_COMPARISONS {
        return Err(VerifyError::TooMuchWork);
    }
    Ok(())
}

/// Whether `name` is in the subtree `constraint`. For a wildcard name, whether one of the names
/// that it stands for is (`any`), or all of them are (not `any`, for a permitted subtree).
/// For a directory name that cannot be compared, the answer is `any`: refused either way.
/// A name is in no subtree of another kind.
fn within(name: &GeneralName<'_>, constraint: &GeneralName<'_>, any: bool, used: &mut usize) -> Result<bool, VerifyError> {
    Ok(match (name, constraint) {
        (GeneralName::DnsName(n), GeneralName::DnsName(c)) => dns_within(n, c, any),
        (GeneralName::IpAddress(n), GeneralName::IpAddress(c)) => ip_within(n, c),
        (GeneralName::DirectoryName(n), GeneralName::DirectoryName(c)) => dn_within(n, c, any, used)?,
        _ => false,
    })
}

/// Whether the RDNs of `base` are the first ones of `name` (RFC 5280 section 7.1). Each pair of
/// attributes that is looked at is counted.
fn dn_within(name: &Name<'_>, base: &Name<'_>, unsure_counts: bool, used: &mut usize) -> Result<bool, VerifyError> {
    let name = name.rdns().map_err(VerifyError::Malformed)?;
    let base = base.rdns().map_err(VerifyError::Malformed)?;
    if base.len() > name.len() {
        return Ok(false);
    }
    let mut unsure = false;
    for (wanted, has) in base.iter().zip(&name) {
        if wanted.len() != has.len() {
            return Ok(false);
        }
        // Each attribute of the name serves one wanted attribute at most. First those that are
        // equal for certain.
        let mut taken = vec![false; has.len()];
        let mut open = Vec::new();
        for (id, value) in wanted {
            if !take(has, &mut taken, id, value, Some(true), used)? {
                open.push((*id, value));
            }
        }
        // Then those that cannot be compared. Plain text first: it can only be paired with a
        // value that is not, and any other value with whatever is left.
        for plain in [true, false] {
            for &(id, value) in open.iter().filter(|(_, v)| plain_text(v) == plain) {
                if !take(has, &mut taken, id, value, None, used)? {
                    return Ok(false);
                }
                unsure = true;
            }
        }
    }
    if unsure {
        return Ok(unsure_counts);
    }
    Ok(true)
}

/// Takes the first attribute of `has` that is still free, has the type `id` and compares with
/// `value` as `wanted` says. False if there is none.
fn take(has: &[(&[u8], Tlv<'_>)], taken: &mut [bool], id: &[u8], value: &Tlv<'_>, wanted: Option<bool>, used: &mut usize) -> Result<bool, VerifyError> {
    for (i, (other_id, other)) in has.iter().enumerate() {
        spend(used)?;
        if !taken[i] && *other_id == id && same_value(value, other) == wanted {
            taken[i] = true;
            return Ok(true);
        }
    }
    Ok(false)
}

/// Whether two attribute values are the same text, or `None` if this cannot tell.
fn same_value(a: &Tlv<'_>, b: &Tlv<'_>) -> Option<bool> {
    if a.tag == b.tag && a.content == b.content {
        return Some(true);
    }
    if !plain_text(a) || !plain_text(b) {
        return None;
    }
    let mut x = a.content.split(|&c| c == b' ').filter(|w| !w.is_empty());
    let mut y = b.content.split(|&c| c == b' ').filter(|w| !w.is_empty());
    loop {
        match (x.next(), y.next()) {
            (None, None) => return Some(true),
            (Some(v), Some(w)) if v.eq_ignore_ascii_case(w) => {}
            _ => return Some(false),
        }
    }
}

fn plain_text(value: &Tlv<'_>) -> bool {
    let text = matches!(
        value.tag,
        tag::UTF8_STRING | tag::PRINTABLE_STRING | tag::IA5_STRING | tag::VISIBLE_STRING | tag::NUMERIC_STRING
    );
    text && value.content.iter().all(|&c| (0x20..0x7F).contains(&c))
}

fn ends_with_ignoring_case(name: &[u8], suffix: &[u8]) -> bool {
    name.len() >= suffix.len() && name[name.len() - suffix.len()..].eq_ignore_ascii_case(suffix)
}

/// A plain (no wildcard) host name against a host name constraint.
fn plain_within(name: &[u8], constraint: &[u8]) -> bool {
    if constraint.is_empty() {
        return true;
    }
    if constraint[0] == b'.' {
        return name.len() > constraint.len() && ends_with_ignoring_case(name, constraint);
    }
    name.eq_ignore_ascii_case(constraint) || (name.len() > constraint.len() && name[name.len() - constraint.len() - 1] == b'.' && ends_with_ignoring_case(name, constraint))
}

fn dns_within(name: &[u8], constraint: &[u8], any: bool) -> bool {
    let Some(rest) = name.strip_prefix(b"*.") else {
        return plain_within(name, constraint);
    };
    // The names that `*.rest` stand for are `label.rest`, for every label. All of them are in the
    // subtree `c` (the constraint without its leading dot) if `rest` is `c` or ends with `.c`: then each
    // `label.rest` is below `c`, whatever the label is. A subtree that is one name below `rest`
    // (`x.rest`) holds for that label only, so it does not hold for all of them. The empty subtree holds for all.
    // A leading dot means "below" (`plain_within`): `label.rest` is never below a subtree that is one
    // label below `rest`, so that last branch is for a constraint without the dot.
    let (c, leading_dot) = match constraint.strip_prefix(b".") {
        Some(c) => (c, true),
        None => (constraint, false),
    };
    let all = constraint.is_empty()
        || rest.eq_ignore_ascii_case(c)
        || (rest.len() > c.len() && rest[rest.len() - c.len() - 1] == b'.' && ends_with_ignoring_case(rest, c));
    if !any {
        return all;
    }
    if all {
        return true;
    }
    // One of them is in the subtree if the subtree is one label below `rest` (`a.rest`).
    !leading_dot
        && c.len() > rest.len()
        && c[c.len() - rest.len() - 1] == b'.'
        && ends_with_ignoring_case(c, rest)
        && !c[..c.len() - rest.len() - 1].contains(&b'.')
}

/// `constraint` is an address and a mask, as long as two addresses.
fn ip_within(name: &[u8], constraint: &[u8]) -> bool {
    if constraint.len() != name.len() * 2 {
        return false;
    }
    let (address, mask) = constraint.split_at(name.len());
    name.iter().zip(address).zip(mask).all(|((n, a), m)| n & m == a & m)
}
