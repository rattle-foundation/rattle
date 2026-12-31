use crate::constraints::apply;
use crate::verify::{VerifyError, MAX_NAME_COMPARISONS};
use crate::{oid, Certificate};
use super::*;
use std::time::Instant;

fn subtree(base: &[u8]) -> Vec<u8> {
    seq(&[base])
}

/// A certificate that has the constraints, and one that has the names. Then `apply`.
fn check_with(critical: bool, permitted: &[Vec<u8>], excluded: &[Vec<u8>], names: &[Vec<u8>], used: &mut usize) -> Result<(), VerifyError> {
    let list = |tag: u8, items: &[Vec<u8>]| -> Vec<u8> {
        if items.is_empty() {
            Vec::new()
        } else {
            let subtrees: Vec<Vec<u8>> = items.iter().map(|i| subtree(i)).collect();
            let refs: Vec<&[u8]> = subtrees.iter().map(|s| s.as_slice()).collect();
            tlv(tag, &cat(&refs))
        }
    };
    let constraints = ext(oid::NAME_CONSTRAINTS, critical, &seq(&[&list(0xA0, permitted), &list(0xA1, excluded)]));
    let ca = leak(with_exts(vec![constraints]).build());
    let refs: Vec<&[u8]> = names.iter().map(|n| n.as_slice()).collect();
    let server = leak(with_exts(vec![san(&refs)]).build());
    let ca = Certificate::parse(ca).unwrap();
    let nc = ca.extensions.name_constraints.as_ref().unwrap();
    apply(nc, critical, &Certificate::parse(server).unwrap(), used)
}

fn check(permitted: &[Vec<u8>], excluded: &[Vec<u8>], names: &[Vec<u8>]) -> Result<(), VerifyError> {
    check_with(true, permitted, excluded, names, &mut 0)
}

fn ip(octets: &[u8]) -> Vec<u8> {
    ip_entry(octets)
}

const REFUSED: Result<(), VerifyError> = Err(VerifyError::ConstraintViolated);

#[test]
fn a_name_has_to_be_in_a_permitted_subtree_and_not_in_an_excluded_one() {
    let names = [dns("www.example.com")];
    assert_eq!(check(&[dns("example.com")], &[], &names), Ok(()));
    assert_eq!(check(&[dns("other.com")], &[], &names), REFUSED);
    assert_eq!(check(&[dns("other.com"), dns("example.com")], &[], &names), Ok(()));
    assert_eq!(check(&[], &[dns("example.com")], &names), REFUSED);
    assert_eq!(check(&[], &[dns("other.com")], &names), Ok(()));
    // The excluded subtree wins over the permitted one.
    assert_eq!(check(&[dns("example.com")], &[dns("www.example.com")], &names), REFUSED);
    // Every name has to pass, not one of them.
    assert_eq!(check(&[dns("example.com")], &[], &[dns("a.example.com"), dns("b.other.com")]), REFUSED);
    assert_eq!(check(&[], &[dns("b.other.com")], &[dns("a.example.com"), dns("b.other.com")]), REFUSED);
}

#[test]
fn a_kind_with_no_subtree_limits_nothing() {
    // Only host names are limited: an address and a host name of a certificate are two kinds.
    assert_eq!(check(&[dns("example.com")], &[], &[ip(&[192, 0, 2, 1])]), Ok(()));
    assert_eq!(check(&[], &[dns("example.com")], &[ip(&[192, 0, 2, 1])]), Ok(()));
    let net = [192, 0, 2, 0, 255, 255, 255, 0];
    assert_eq!(check(&[ip(&net)], &[], &[dns("any.example")]), Ok(()));
}

#[test]
fn a_host_name_constraint_holds_for_the_name_and_those_below_it() {
    let cases: [(&str, &str, bool); 14] = [
        ("example.com", "example.com", true),
        ("example.com", "EXAMPLE.com", true),
        ("Example.COM", "a.example.com", true),
        ("example.com", "a.b.example.com", true),
        ("example.com", "badexample.com", false),
        ("example.com", "example.com.evil", false),
        ("example.com", "com", false),
        (".example.com", "a.example.com", true),
        (".example.com", "example.com", false),
        (".example.com", "badexample.com", false),
        ("", "example.com", true),
        ("a.example.com", "example.com", false),
        ("com", "example.com", true),
        ("example.com", "xexample.com", false),
    ];
    for (constraint, name, within) in cases {
        let permitted = check(&[dns(constraint)], &[], &[dns(name)]);
        assert_eq!(permitted, if within { Ok(()) } else { REFUSED }, "{name} in {constraint}");
        let excluded = check(&[], &[dns(constraint)], &[dns(name)]);
        assert_eq!(excluded, if within { REFUSED } else { Ok(()) }, "{name} not in {constraint}");
    }
}

#[test]
fn a_wildcard_is_checked_for_what_it_stands_for() {
    let w = [dns("*.example.com")];
    // Permitted: all that it stands for has to be inside.
    assert_eq!(check(&[dns("example.com")], &[], &w), Ok(()));
    assert_eq!(check(&[dns(".example.com")], &[], &w), Ok(()));
    assert_eq!(check(&[dns("a.example.com")], &[], &w), REFUSED);
    // A subtree that is one name below `example.com` holds for one label only, so not for all that `*` stands for.
    assert_eq!(check(&[dns("x.example.com")], &[], &w), REFUSED);
    assert_eq!(check(&[dns("X.Example.com")], &[], &w), REFUSED);
    assert_eq!(check(&[dns("x.example.com"), dns("example.com")], &[], &w), Ok(()));
    assert_eq!(check(&[dns("")], &[], &w), Ok(()));
    assert_eq!(check(&[dns("example.com")], &[], &[dns("*.badexample.com")]), REFUSED);
    assert_eq!(check(&[dns("example.com")], &[], &[dns("*.sub.example.com")]), Ok(()));
    assert_eq!(check(&[dns("other.com")], &[], &w), REFUSED);
    // Excluded: one of the names that it stands for is enough.
    assert_eq!(check(&[], &[dns("example.com")], &w), REFUSED);
    assert_eq!(check(&[], &[dns("a.example.com")], &w), REFUSED);
    assert_eq!(check(&[], &[dns("a.b.example.com")], &w), Ok(()));
    assert_eq!(check(&[], &[dns("other.com")], &w), Ok(()));
    assert_eq!(check(&[], &[dns("com")], &w), REFUSED);
    // A leading dot means "below", and none of the names that `*` stands for is below a
    // subtree that is one label deeper (`.x.example.com` holds nothing of `*.example.com`).
    assert_eq!(check(&[], &[dns(".x.example.com")], &w), Ok(()));
    assert_eq!(check(&[], &[dns(".example.com")], &w), REFUSED);
}

#[test]
fn an_address_is_in_a_subtree_if_the_masked_bytes_are_equal() {
    let net4 = [192, 0, 2, 0, 255, 255, 255, 0];
    assert_eq!(check(&[ip(&net4)], &[], &[ip(&[192, 0, 2, 77])]), Ok(()));
    assert_eq!(check(&[ip(&net4)], &[], &[ip(&[192, 0, 3, 1])]), REFUSED);
    assert_eq!(check(&[], &[ip(&net4)], &[ip(&[192, 0, 2, 77])]), REFUSED);
    assert_eq!(check(&[], &[ip(&net4)], &[ip(&[192, 0, 3, 1])]), Ok(()));
    // A mask that is not at a byte's end.
    let half = [10, 0, 0, 0, 255, 128, 0, 0];
    assert_eq!(check(&[ip(&half)], &[], &[ip(&[10, 127, 255, 255])]), Ok(()));
    assert_eq!(check(&[ip(&half)], &[], &[ip(&[10, 128, 0, 0])]), REFUSED);
    // An address of the other length is in no subtree of this one: it is refused if there is a permitted one.
    let mut net6 = vec![0x20, 0x01, 0x0d, 0xb8];
    net6.extend([0; 12]);
    net6.extend([0xFF; 4]);
    net6.extend([0; 12]);
    let mut host6 = vec![0x20, 0x01, 0x0d, 0xb8];
    host6.extend([0; 11]);
    host6.push(1);
    assert_eq!(check(&[ip(&net6)], &[], &[ip(&host6)]), Ok(()));
    assert_eq!(check(&[ip(&net6)], &[], &[ip(&[192, 0, 2, 1])]), REFUSED);
    assert_eq!(check(&[], &[ip(&net6)], &[ip(&[192, 0, 2, 1])]), Ok(()));
    assert_eq!(check(&[], &[ip(&net4)], &[ip(&host6)]), Ok(()));
}

#[test]
fn a_critical_constraint_of_another_kind_is_not_trusted() {
    let email = tlv(0x81, b"example.com");
    let names = [dns("www.example.com")];
    let mut used = 0;
    assert_eq!(check_with(true, &[dns("example.com"), email.clone()], &[], &names, &mut used), Err(VerifyError::UnsupportedConstraint));
    assert_eq!(check_with(true, &[], &[email.clone()], &names, &mut used), Err(VerifyError::UnsupportedConstraint));
    // Not critical: left out, and the rest applies.
    assert_eq!(check_with(false, &[dns("example.com"), email.clone()], &[], &names, &mut used), Ok(()));
    assert_eq!(check_with(false, &[dns("other.com"), email], &[], &names, &mut used), REFUSED);
}

#[test]
fn the_comparisons_have_a_budget() {
    let side = 500;
    assert_eq!(side * side, MAX_NAME_COMPARISONS);
    // Every name is in the last of the subtrees, so each is compared with all of them.
    let subtrees = |n: usize| -> Vec<Vec<u8>> {
        let mut v: Vec<Vec<u8>> = (0..n - 1).map(|i| dns(&format!("s{i}.example"))).collect();
        v.push(dns("example.com"));
        v
    };
    let names = |n: usize| -> Vec<Vec<u8>> { (0..n).map(|i| dns(&format!("h{i}.example.com"))).collect() };
    let mut used = 0;
    assert_eq!(check_with(true, &subtrees(side), &[], &names(side), &mut used), Ok(()));
    assert_eq!(used, MAX_NAME_COMPARISONS);
    let mut used = 0;
    assert_eq!(check_with(true, &subtrees(side), &[], &names(side + 1), &mut used), Err(VerifyError::TooMuchWork));
    let mut used = 0;
    assert_eq!(check_with(true, &subtrees(side + 1), &[], &names(side), &mut used), Err(VerifyError::TooMuchWork));
    // The most that a certificate can hold, 1,024 names and 1,024 subtrees, and the budget stops it at once.
    let none = subtrees(1024);
    let started = Instant::now();
    let mut used = 0;
    assert_eq!(check_with(true, &none, &[], &names(1024), &mut used), Err(VerifyError::TooMuchWork));
    assert!(started.elapsed().as_secs_f64() < 5.0);
    // The excluded ones count too, and the budget is one for all the calls of a path.
    let mut used = MAX_NAME_COMPARISONS - 1;
    assert_eq!(check_with(true, &[], &[dns("x.nowhere"), dns("y.nowhere")], &names(1), &mut used), Err(VerifyError::TooMuchWork));
}

#[test]
fn a_name_and_a_subtree_of_two_kinds_are_a_comparison() {
    let side = 500;
    let names = |n: usize| -> Vec<Vec<u8>> { (0..n).map(|i| dns(&format!("h{i}.example.com"))).collect() };
    let others = |n: usize, other: &[u8]| -> Vec<Vec<u8>> { vec![other.to_vec(); n] };
    for other in [ip(&[192, 0, 2, 0, 255, 255, 255, 0]), tlv(0x81, b"example.org")] {
        let mut used = 0;
        assert_eq!(check_with(false, &[], &others(side, &other), &names(side), &mut used), Ok(()));
        assert_eq!(used, MAX_NAME_COMPARISONS);
        let mut used = 0;
        assert_eq!(check_with(false, &[], &others(side + 1, &other), &names(side), &mut used), Err(VerifyError::TooMuchWork));
        // Permitted: the one subtree of the names' own kind is the last, so each name is compared with all of them.
        let permitted = |n: usize| -> Vec<Vec<u8>> {
            let mut v = others(n - 1, &other);
            v.push(dns("example.com"));
            v
        };
        let mut used = 0;
        assert_eq!(check_with(false, &permitted(side), &[], &names(side), &mut used), Ok(()));
        assert_eq!(used, MAX_NAME_COMPARISONS);
        let mut used = 0;
        assert_eq!(check_with(false, &permitted(side + 1), &[], &names(side), &mut used), Err(VerifyError::TooMuchWork));
    }
}

/// A Name of one attribute in each RDN, as (type, string tag, text).
fn dn(attributes: &[(&[u8], u8, &[u8])]) -> Vec<u8> {
    let rdns: Vec<Vec<u8>> = attributes.iter().map(|(id, t, text)| set(&[&seq(&[&oid_el(id), &tlv(*t, text)])])).collect();
    let refs: Vec<&[u8]> = rdns.iter().map(|r| r.as_slice()).collect();
    seq(&refs)
}

const ORG: &[u8] = &[0x55, 0x04, 0x0A];

fn org(text: &str) -> Vec<u8> {
    dn(&[(ORG, 0x0C, text.as_bytes())])
}

fn directory(name: &[u8]) -> Vec<u8> {
    tlv(0xA4, name)
}

/// `apply` for a certificate with this subject, and one host name and these names beside it.
fn check_subject(permitted: &[Vec<u8>], excluded: &[Vec<u8>], subject: &[u8], others: &[Vec<u8>]) -> Result<(), VerifyError> {
    let list = |tag: u8, items: &[Vec<u8>]| -> Vec<u8> {
        if items.is_empty() {
            return Vec::new();
        }
        let subtrees: Vec<Vec<u8>> = items.iter().map(|i| subtree(i)).collect();
        let refs: Vec<&[u8]> = subtrees.iter().map(|s| s.as_slice()).collect();
        tlv(tag, &cat(&refs))
    };
    let constraints = ext(oid::NAME_CONSTRAINTS, true, &seq(&[&list(0xA0, permitted), &list(0xA1, excluded)]));
    let ca = with_exts(vec![constraints]).build();
    let host = dns("example.com");
    let mut names: Vec<&[u8]> = vec![&host];
    names.extend(others.iter().map(|n| n.as_slice()));
    let mut server = with_exts(vec![san(&names)]);
    server.subject = subject.to_vec();
    let server = server.build();
    let ca = Certificate::parse(&ca).unwrap();
    let nc = ca.extensions.name_constraints.as_ref().unwrap();
    apply(nc, true, &Certificate::parse(&server).unwrap(), &mut 0)
}

#[test]
fn a_directory_name_has_to_be_in_a_permitted_subtree_and_not_in_an_excluded_one() {
    let base = [directory(&org("Example Corp"))];
    let below = dn(&[(ORG, 0x0C, b"Example Corp"), (oid::COMMON_NAME, 0x0C, b"www")]);
    let folded = dn(&[(ORG, 0x13, b"  EXAMPLE    corp "), (oid::COMMON_NAME, 0x0C, b"www")]);
    let turned = dn(&[(oid::COMMON_NAME, 0x0C, b"www"), (ORG, 0x0C, b"Example Corp")]);
    let joined = org("ExampleCorp");
    for (name, inside) in [(org("Example Corp"), true), (below, true), (folded, true), (turned, false), (joined, false), (org("Other"), false)] {
        let permitted = check_subject(&base, &[], &name, &[]);
        assert_eq!(permitted, if inside { Ok(()) } else { REFUSED }, "{name:?}");
        let excluded = check_subject(&[], &base, &name, &[]);
        assert_eq!(excluded, if inside { REFUSED } else { Ok(()) }, "{name:?}");
    }
    // A directory name in the subject alternative name is held to the same.
    let inside = org("Example Corp");
    assert_eq!(check_subject(&base, &[], &inside, &[directory(&org("Other"))]), REFUSED);
    assert_eq!(check_subject(&[], &base, &org("Other"), &[directory(&inside)]), REFUSED);
}

#[test]
fn a_directory_name_that_cannot_be_compared_is_refused() {
    let base = [directory(&org("Zurich"))];
    let others = [
        dn(&[(ORG, 0x0C, "Z\u{fc}rich".as_bytes())]),
        dn(&[(ORG, 0x1E, b"\0Z\0u\0r\0i\0c\0h")]),
        dn(&[(ORG, 0x14, b"zurich")]),
        dn(&[(ORG, 0x0C, b"Zur\tich")]),
    ];
    for name in others {
        assert_eq!(check_subject(&base, &[], &name, &[]), REFUSED, "{name:?}");
        assert_eq!(check_subject(&[], &base, &name, &[]), REFUSED, "{name:?}");
    }
    // The same bytes are the same name, whatever the text is.
    let umlaut = org("Z\u{fc}rich");
    assert_eq!(check_subject(&[directory(&umlaut)], &[], &umlaut, &[]), Ok(()));
}

#[test]
fn a_constraint_that_is_not_read_refuses_a_name_of_its_kind() {
    let unsupported = Err(VerifyError::UnsupportedConstraint);
    let mut used = 0;
    for (tag, value) in [(0x81, &b"corp.example"[..]), (0x86, b"corp.example"), (0x88, &[0x2A, 0x03])] {
        let constraint = [tlv(tag, value)];
        assert_eq!(check_with(false, &[], &constraint, &[dns("example.com")], &mut used), Ok(()), "{tag:x}");
        let of_the_kind = [dns("example.com"), tlv(tag, value)];
        assert_eq!(check_with(false, &[], &constraint, &of_the_kind, &mut used), unsupported, "{tag:x}");
        assert_eq!(check_with(false, &constraint, &[], &of_the_kind, &mut used), unsupported, "{tag:x}");
    }
}

/// A Name of one RDN with these attributes, as (string tag, text) of the organisation.
fn one_rdn(values: &[(u8, &str)]) -> Vec<u8> {
    let attributes: Vec<Vec<u8>> = values.iter().map(|(t, text)| seq(&[&oid_el(ORG), &tlv(*t, text.as_bytes())])).collect();
    let refs: Vec<&[u8]> = attributes.iter().map(|a| a.as_slice()).collect();
    seq(&[&set(&refs)])
}

fn twice_x() -> Vec<Vec<u8>> {
    vec![directory(&one_rdn(&[(0x0C, "x"), (0x0C, "x")]))]
}

#[test]
fn an_attribute_of_a_directory_name_serves_once_in_a_permitted_subtree() {
    let other = one_rdn(&[(0x0C, "x"), (0x0C, "y")]);
    assert_eq!(check_subject(&twice_x(), &[], &other, &[]), REFUSED);
    assert_eq!(check_subject(&twice_x(), &[], &one_rdn(&[(0x0C, "X"), (0x13, "x")]), &[]), Ok(()));
    // The order does not count.
    let base = [directory(&one_rdn(&[(0x0C, "x"), (0x0C, "y")]))];
    assert_eq!(check_subject(&base, &[], &one_rdn(&[(0x0C, "y"), (0x0C, "x")]), &[]), Ok(()));
}

#[test]
fn an_attribute_of_a_directory_name_serves_once_in_an_excluded_subtree() {
    let other = one_rdn(&[(0x0C, "x"), (0x0C, "y")]);
    assert_eq!(check_subject(&[], &twice_x(), &other, &[]), Ok(()));
    assert_eq!(check_subject(&[], &twice_x(), &one_rdn(&[(0x0C, "X"), (0x13, "x")]), &[]), REFUSED);
    // Text that cannot be compared may answer for a plain one, once.
    assert_eq!(check_subject(&[], &twice_x(), &one_rdn(&[(0x0C, "x"), (0x14, "x")]), &[]), REFUSED);
    assert_eq!(check_subject(&[], &twice_x(), &one_rdn(&[(0x14, "x"), (0x0C, "y")]), &[]), Ok(()));
}
