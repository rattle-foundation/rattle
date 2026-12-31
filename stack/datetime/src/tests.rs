//! Dates, zones, RFC 3339 text and HTTP dates against instants worked out by
//! hand.

use crate::calendar::{is_leap, Date, Weekday};
use crate::http;
use crate::zone::{Offset, Zone, ZoneError};
use crate::DateTime;

fn east(seconds: i32) -> Offset {
    Offset::east(seconds).unwrap()
}

#[test]
fn offset_east_accepts_only_less_than_a_day_without_overflow() {
    for seconds in [i32::MIN, -86_401, -86_400, 86_400, 86_401, i32::MAX] {
        assert_eq!(Offset::east(seconds), None, "{seconds}");
    }
    for seconds in [-86_399, -1, 0, 1, 86_399] {
        assert_eq!(Offset::east(seconds).unwrap().seconds(), seconds, "{seconds}");
    }
}

#[test]
fn the_calendar_counts_every_day_from_year_0_to_9999() {
    // Every day, from a count that knows only the length of the months.
    let (mut year, mut month, mut day) = (0i64, 1u32, 1u32);
    let mut weekday = 6; // 0000-01-01 was a Saturday
    for days in -719_528..=2_932_896i64 {
        let date = Date::new(year, month, day).unwrap();
        assert_eq!(Date::from_days(days), date, "day {days}");
        assert_eq!((date.days(), date.weekday().from_sunday()), (days, weekday), "{date:?}");
        let length = match month {
            2 if is_leap(year) => 29,
            2 => 28,
            4 | 6 | 9 | 11 => 30,
            _ => 31,
        };
        assert_eq!(Date::new(year, month, length + 1), None);
        weekday = (weekday + 1) % 7;
        if day < length {
            day += 1;
        } else if month < 12 {
            (month, day) = (month + 1, 1);
        } else {
            (year, month, day) = (year + 1, 1, 1);
        }
    }
    assert_eq!((year, month, day), (10_000, 1, 1));
    assert!(is_leap(2000) && is_leap(2024) && !is_leap(1900) && !is_leap(2100) && !is_leap(2023));
    assert_eq!((Date::new(2024, 0, 1), Date::new(2024, 13, 1), Date::new(2024, 1, 0)), (None, None, None));
    assert_eq!(Date::new(2024, 2, 28).unwrap().add_days(1), Date::new(2024, 2, 29).unwrap());
    assert_eq!(Date::new(2024, 3, 1).unwrap().add_days(-1), Date::new(2024, 2, 29).unwrap());
    // The second Sunday of March 2024, the first of November, the last of October.
    let nth = |y, m, w| Date::nth_weekday(y, m, w, Weekday::Sunday).unwrap();
    assert_eq!(nth(2024, 3, 2), Date::new(2024, 3, 10).unwrap());
    assert_eq!(nth(2024, 11, 1), Date::new(2024, 11, 3).unwrap());
    assert_eq!(nth(2024, 10, 5), Date::new(2024, 10, 27).unwrap());
    assert_eq!(nth(2024, 9, 5), Date::new(2024, 9, 29).unwrap());
    assert_eq!(Date::nth_weekday(2024, 3, 0, Weekday::Sunday), None);
}

#[test]
fn rfc3339_text_is_written_and_read_strictly() {
    let at = |t, nanos, offset| DateTime::from_unix(t, nanos, east(offset)).unwrap();
    assert_eq!(at(784_111_777, 0, 0).rfc3339(), "1994-11-06T08:49:37Z");
    assert_eq!(at(784_111_777, 500_000_000, -5 * 3600).rfc3339(), "1994-11-06T03:49:37.5-05:00");
    assert_eq!(at(951_782_399, 123_456_789, 0).rfc3339(), "2000-02-28T23:59:59.123456789Z");
    assert_eq!(at(1_720_094_400, 0, 5 * 3600 + 1800).rfc3339(), "2024-07-04T17:30:00+05:30");
    assert_eq!(at(-1, 0, 0).rfc3339(), "1969-12-31T23:59:59Z");
    assert_eq!(at(-62_167_219_200, 0, 0).rfc3339(), "0000-01-01T00:00:00Z");
    assert_eq!(at(253_402_300_799, 0, 0).rfc3339(), "9999-12-31T23:59:59Z");
    assert_eq!(DateTime::from_unix(253_402_300_800, 0, Offset::UTC), None);
    assert_eq!(DateTime::from_unix(253_402_300_799, 0, east(1)), None);
    assert_eq!(DateTime::from_unix(0, 1_000_000_000, Offset::UTC), None);
    let time = at(784_111_777, 0, -5 * 3600);
    assert_eq!((time.unix(), time.time(), time.date()), (784_111_777, (3, 49, 37), Date::new(1994, 11, 6).unwrap()));

    let read = |text: &str| DateTime::parse_rfc3339(text).map(|t| (t.unix(), t.nanos(), t.offset().seconds()));
    assert_eq!(read("1994-11-06T08:49:37Z"), Some((784_111_777, 0, 0)));
    assert_eq!(read("1994-11-06t03:49:37.5-05:00"), Some((784_111_777, 500_000_000, -18_000)));
    assert_eq!(read("1994-11-06T08:49:37.1234567891z"), Some((784_111_777, 123_456_789, 0)));
    assert_eq!(read("1994-11-06T08:49:37-00:00"), Some((784_111_777, 0, 0)));
    assert_eq!(read("2024-02-29T00:00:00+14:00"), Some((1_709_164_800 - 14 * 3600, 0, 50_400)));
    for text in [
        "", "1994-11-06", "1994-11-06T08:49:37", "1994-11-06 08:49:37Z", "1994-11-06T08:49:60Z", "1994-11-06T24:00:00Z",
        "1994-11-31T08:49:37Z", "2023-02-29T00:00:00Z", "1994-1-06T08:49:37Z", "1994-11-06T08:49:37.Z", "1994-11-06T08:49:37+5:00",
        "1994-11-06T08:49:37+24:00", "1994-11-06T08:49:37+05:60", "1994-11-06T08:49:37+0500", "1994-11-06T08:49:37ZZ",
        "+994-11-06T08:49:37Z", "1994-11-06T08:49:37 Z",
    ] {
        assert_eq!(read(text), None, "{text:?}");
    }
    // What is written is read back, across the calendar and the offsets.
    for t in (-62_167_132_800i64..253_402_200_000).step_by(98_765_431) {
        for (nanos, offset) in [(0, 0), (1, -3600), (999_999_999, 45 * 60), (250_000_000, -(9 * 3600 + 30 * 60))] {
            let time = at(t, nanos, offset);
            assert_eq!(DateTime::parse_rfc3339(&time.rfc3339()), Some(time), "{t}");
        }
    }
}

#[test]
fn rfc3339_rejects_non_ascii_without_panicking() {
    // RFC 3339 is ASCII-only. Non-ASCII input must return None, never panic
    // on a mid-char byte slice. Regression: "2024-02-29T23:59:5éZ" panicked
    // with "end byte index 19 is not a char boundary".
    let read = |text: &str| DateTime::parse_rfc3339(text);
    for text in [
        // The exact regression input: é is 2 bytes at offset 18..20, so
        // &text[17..19] used to panic on byte 19.
        "2024-02-29T23:59:5éZ",
        // Multi-byte char at each structural position.
        "2024-02-29T23:59:5é+00:00",       // é in the seconds field
        "2024-02-29T23:59:5é.5Z",          // é then a fraction
        "2024-02-29T23:59:5.5éZ",          // é in the fraction
        "2024-02-29T23:59:5.5+00:0é",      // é in the offset minutes
        "2024-02-29T23:59:5+00:0éZ",       // é in the offset
        "2024-02-29T23:59:5Zé",            // é after Z
        "2024-02-29T23:59:é5Z",            // é in the seconds (different position)
        "2024-02-29T23:5é:59Z",            // é in the minutes
        "2024-02-29T2é:59:59Z",            // é in the hours
        "2024-02-29éT23:59:59Z",           // é after the day
        "2024-02é9T23:59:59Z",             // é in the day
        "2024-0é-29T23:59:59Z",            // é in the month
        "202é-02-29T23:59:59Z",            // é in the year
        // 3-byte and 4-byte UTF-8 characters.
        "2024-02-29T23:59:5€Z",            // € is 3 bytes
        "2024-02-29T23:59:5🦀Z",           // 🦀 is 4 bytes
        // Multi-byte char right at the 19-byte boundary.
        "2024-02-29T23:59:5é",             // truncated, é at the end
        "2024-02-29T23:59:5é+",
        // Non-ASCII whitespace and control chars.
        "2024-02-29T23:59:5\u{00A0}Z",     // non-breaking space
        "2024-02-29T23:59:5\u{2028}Z",     // line separator
    ] {
        assert_eq!(read(text), None, "{text:?}");
    }
    // Valid ASCII input still parses strictly.
    assert!(read("2024-02-29T23:59:59Z").is_some());
    assert!(read("2024-02-29T23:59:59.123Z").is_some());
    assert!(read("2024-02-29T23:59:59+05:30").is_some());
}

/// A TZif file: a version 1 part with the same data, then the 64-bit part
/// and the footer, as `zic` writes them.
fn tzif(changes: &[(i64, u8)], types: &[(i32, u8, u8)], chars: &[u8], leaps: u32, footer: &str) -> Vec<u8> {
    let mut out = Vec::new();
    for width in [4, 8] {
        out.extend(b"TZif2");
        out.extend([0; 15]);
        for count in [0, 0, leaps, changes.len() as u32, types.len() as u32, chars.len() as u32] {
            out.extend(count.to_be_bytes());
        }
        for &(at, _) in changes {
            match width {
                4 => out.extend((at.clamp(i32::MIN.into(), i32::MAX.into()) as i32).to_be_bytes()),
                _ => out.extend(at.to_be_bytes()),
            }
        }
        out.extend(changes.iter().map(|&(_, index)| index));
        for &(offset, dst, name) in types {
            out.extend(offset.to_be_bytes());
            out.extend([dst, name]);
        }
        out.extend(chars);
        out.extend(std::iter::repeat_n(0, leaps as usize * (width + 4)));
    }
    out.extend(format!("\n{footer}\n").bytes());
    out
}

const YORK_TYPES: [(i32, u8, u8); 3] = [(-17_762, 0, 0), (-14_400, 1, 4), (-18_000, 0, 8)];
const YORK_CHARS: &[u8] = b"LMT\0EDT\0EST\0";

fn york() -> Vec<u8> {
    tzif(&[(-2_717_650_800, 2), (1_710_054_000, 1), (1_730_613_600, 2)], &YORK_TYPES, YORK_CHARS, 0, "EST5EDT,M3.2.0,M11.1.0")
}

#[test]
fn a_zone_file_and_its_rule_give_the_offset_at_each_instant() {
    let zone = Zone::tzif(&york()).unwrap();
    let local = |t| {
        let local = zone.at(t);
        (local.offset.seconds(), local.dst, local.abbreviation)
    };
    // Before the first change: the first type, local mean time.
    assert_eq!(local(-2_717_650_801), (-17_762, false, "LMT".into()));
    assert_eq!(local(-2_717_650_800), (-18_000, false, "EST".into()));
    // The listed changes of 2024, to the second.
    assert_eq!(local(1_710_053_999), (-18_000, false, "EST".into()));
    assert_eq!(local(1_710_054_000), (-14_400, true, "EDT".into()));
    assert_eq!(local(1_730_613_599), (-14_400, true, "EDT".into()));
    // From the last change on, the footer's rule: 2025's changes are not listed.
    assert_eq!(local(1_730_613_600), (-18_000, false, "EST".into()));
    assert_eq!(local(1_741_503_599).0, -18_000);
    assert_eq!(local(1_741_503_600), (-14_400, true, "EDT".into()));
    assert_eq!(local(1_762_063_199).0, -14_400);
    assert_eq!(local(1_762_063_200).0, -18_000);
    let summer = DateTime::in_zone(1_720_094_400, 0, &zone).unwrap();
    assert_eq!(summer.rfc3339(), "2024-07-04T08:00:00-04:00");
    assert_eq!(summer.unix(), 1_720_094_400);

    // South of the equator, daylight time spans the new year.
    let sydney = Zone::posix("AEST-10AEDT,M10.1.0,M4.1.0/3").unwrap();
    for (t, offset) in [(1_743_868_799, 39_600), (1_743_868_800, 36_000), (1_759_593_599, 36_000), (1_759_593_600, 39_600), (1_735_689_600, 39_600)] {
        assert_eq!(sydney.offset(t).seconds(), offset, "{t}");
    }
    // A zone with no daylight time, a quoted name, and a fixed zone.
    let india = Zone::posix("IST-5:30").unwrap();
    assert_eq!((india.offset(0).seconds(), india.at(0).abbreviation), (19_800, "IST".into()));
    assert_eq!(Zone::posix("<+0330>-3:30").unwrap().offset(0).seconds(), 12_600);
    assert_eq!(Zone::fixed("UTC", Offset::UTC).offset(1_720_094_400), Offset::UTC);

    // The system's own file, where there is one, agrees.
    if let Ok(bytes) = std::fs::read("/usr/share/zoneinfo/America/New_York") {
        let system = Zone::tzif(&bytes).unwrap();
        for t in [-2_717_650_801, 0, 1_710_053_999, 1_710_054_000, 1_720_094_400, 1_741_503_600, 1_762_063_200, 4_102_444_800 + 180 * 86_400] {
            assert_eq!(system.offset(t), zone.offset(t), "{t}");
        }
    }
}

#[test]
fn a_rule_reads_julian_and_counted_days() {
    // The rule, then the instants of 2023 and 2024 at which daylight time starts and ends.
    let cases: [(&str, [(i64, i64); 2]); 3] = [
        ("EST5EDT,J60,J300", [(1_677_654_000, 1_698_386_400), (1_709_276_400, 1_730_008_800)]),
        ("EST5EDT,59,299", [(1_677_654_000, 1_698_386_400), (1_709_190_000, 1_729_922_400)]),
        // The start and the end may use different forms.
        ("EST5EDT,M3.2.0,J300/2", [(1_678_604_400, 1_698_386_400), (1_710_054_000, 1_730_008_800)]),
    ];
    for (rule, years) in cases {
        let zone = Zone::posix(rule).unwrap();
        for (starts, ends) in years {
            for (t, offset) in [(starts - 1, -18_000), (starts, -14_400), (ends - 1, -14_400), (ends, -18_000)] {
                assert_eq!(zone.offset(t).seconds(), offset, "{rule} at {t}");
            }
        }
    }
    // Day 0 to day 365 with 25 hours is daylight time all year (RFC 8536, section 3.3.1).
    let always = Zone::posix("EST5EDT,0/0,J365/25").unwrap();
    for t in [1_672_549_199, 1_672_549_200, 1_704_085_199, 1_704_085_200, 1_720_094_400] {
        assert_eq!(always.offset(t).seconds(), -14_400, "{t}");
    }
    for day in ["J0", "J366", "366", "J", ""] {
        for rule in [format!("EST5EDT,{day},J300"), format!("EST5EDT,J60,{day}")] {
            assert_eq!(Zone::posix(&rule), Err(ZoneError::BadRule), "{rule}");
        }
    }
}

#[test]
fn a_zone_file_has_no_more_types_and_no_longer_names_than_one_can_use() {
    let types = |n: usize| vec![(0, 0, 0); n];
    assert!(Zone::tzif(&tzif(&[(0, 255)], &types(256), b"UTC\0", 0, "")).is_ok());
    assert_eq!(Zone::tzif(&tzif(&[], &types(257), b"UTC\0", 0, "")), Err(ZoneError::Malformed));
    let name = |n: usize| [vec![b'A'; n], vec![0]].concat();
    assert!(Zone::tzif(&tzif(&[], &types(1), &name(255), 0, "")).is_ok());
    assert_eq!(Zone::tzif(&tzif(&[], &types(1), &name(256), 0, "")), Err(ZoneError::Malformed));
    // Counts that a 32-bit `usize` cannot hold as bytes are an error, not an overflow.
    let mut huge = tzif(&[], &types(1), b"UTC\0", 0, "");
    huge[32..36].copy_from_slice(&u32::MAX.to_be_bytes());
    assert_eq!(Zone::tzif(&huge), Err(ZoneError::Truncated));
}

/// Every zone file that the system has is read; `right/` counts leap seconds and is refused for that.
#[test]
fn every_zone_file_of_the_system_is_still_read() {
    let mut folders = vec![std::path::PathBuf::from("/usr/share/zoneinfo")];
    let mut read = 0;
    while let Some(folder) = folders.pop() {
        let Ok(entries) = std::fs::read_dir(folder) else { continue };
        for path in entries.flatten().map(|entry| entry.path()) {
            if path.is_dir() {
                if !path.is_symlink() {
                    folders.push(path);
                }
                continue;
            }
            let Ok(bytes) = std::fs::read(&path) else { continue };
            if bytes.starts_with(b"TZif") {
                let zone = Zone::tzif(&bytes);
                assert!(matches!(zone, Ok(_) | Err(ZoneError::LeapSeconds)), "{}: {zone:?}", path.display());
                read += 1;
            }
        }
    }
    println!("{read} zone files of the system");
}

#[test]
fn a_zone_file_that_is_wrong_anywhere_is_refused() {
    let good = york();
    for cut in [0, 3, 20, 44, 60, good.len() - 30, good.len() - 1] {
        assert!(Zone::tzif(&good[..cut]).is_err(), "cut at {cut}");
    }
    let mut magic = good.clone();
    magic[0] = b'X';
    assert_eq!(Zone::tzif(&magic), Err(ZoneError::NotTzif));
    let bad_index = tzif(&[(0, 3)], &YORK_TYPES, YORK_CHARS, 0, "EST5");
    assert_eq!(Zone::tzif(&bad_index), Err(ZoneError::Malformed));
    let unordered = tzif(&[(10, 1), (10, 2)], &YORK_TYPES, YORK_CHARS, 0, "EST5");
    assert_eq!(Zone::tzif(&unordered), Err(ZoneError::Malformed));
    let bad_name = tzif(&[], &[(0, 0, 12)], YORK_CHARS, 0, "");
    assert_eq!(Zone::tzif(&bad_name), Err(ZoneError::Malformed));
    let day_long = tzif(&[], &[(86_400, 0, 0)], YORK_CHARS, 0, "");
    assert_eq!(Zone::tzif(&day_long), Err(ZoneError::Malformed));
    let leaps = tzif(&[], &YORK_TYPES, YORK_CHARS, 1, "EST5");
    assert_eq!(Zone::tzif(&leaps), Err(ZoneError::LeapSeconds));
    let rule = tzif(&[], &YORK_TYPES, YORK_CHARS, 0, "EST5EDT,M3.2.0");
    assert_eq!(Zone::tzif(&rule), Err(ZoneError::BadRule));
    for text in ["", "E5", "EST", "EST5EDT,M13.2.0,M11.1.0", "EST5EDT,M3.0.0,M11.1.0", "EST5EDT,M3.2.7,M11.1.0", "EST5EDT,J0,M11.1.0", "EST5x"] {
        assert_eq!(Zone::posix(text), Err(ZoneError::BadRule), "{text:?}");
    }
    // An empty footer leaves the last listed type in force.
    let fixed = tzif(&[(0, 1)], &YORK_TYPES, YORK_CHARS, 0, "");
    assert_eq!(Zone::tzif(&fixed).unwrap().offset(4_000_000_000).seconds(), -14_400);
}

#[test]
fn a_rule_whose_daylight_time_spans_new_year_uses_the_right_year() {
    // Daylight time ends on 2022-12-31T23:00Z: the first Sunday of January
    // 2023 at 00:00 local daylight (+01:00), not January 2022.
    let ends_at_new_year = Zone::posix("STD0DST,M3.2.0,M1.1.0/0").unwrap();
    let local = |zone: &Zone, t| {
        let local = zone.at(t);
        (local.offset.seconds(), local.dst, local.abbreviation)
    };
    assert_eq!(local(&ends_at_new_year, 167_252_7599), (3600, true, "DST".into()));
    assert_eq!(local(&ends_at_new_year, 167_252_7600), (0, false, "STD".into()));
    assert_eq!(local(&ends_at_new_year, 167_252_9400), (0, false, "STD".into()));
    // The other way round: daylight time begins on 2023-01-01T00:00Z.
    let starts_at_new_year = Zone::posix("STD0DST,M1.1.0/0,M3.2.0").unwrap();
    assert_eq!(local(&starts_at_new_year, 167_253_1199), (0, false, "STD".into()));
    assert_eq!(local(&starts_at_new_year, 167_253_1200), (3600, true, "DST".into()));
    assert_eq!(local(&starts_at_new_year, 167_858_2799), (3600, true, "DST".into()));
    assert_eq!(local(&starts_at_new_year, 167_858_2800), (0, false, "STD".into()));

    // Write out the changes of 1990 to 2038 in a zone file, and compare each
    // rule with it at every transition (one second either side) and between.
    let day = |year, month, week| Date::nth_weekday(year, month, week, Weekday::Sunday).unwrap().days() * 86_400;
    let mut ends = Vec::new();
    let mut starts = Vec::new();
    for year in 1988..=2039 {
        ends.push((day(year, 1, 1) - 3600, 0));   // M1.1.0/0 in +01:00
        ends.push((day(year, 3, 2) + 7200, 1));   // M3.2.0/2 in +00:00
        starts.push((day(year, 1, 1), 1));        // M1.1.0/0 in +00:00
        starts.push((day(year, 3, 2) + 3600, 0)); // M3.2.0/2 in +01:00
    }
    // Before the first January end, daylight time was already in force
    // from the March start of the previous year.
    ends.push((day(1987, 3, 2) + 7200, 1));
    ends.sort_by_key(|&(t, _)| t);
    starts.sort_by_key(|&(t, _)| t);
    let types = [(0, 0, 0), (3600, 1, 4)];
    let explicit_ends = Zone::tzif(&tzif(&ends, &types, b"STD\0DST\0", 0, "")).unwrap();
    let explicit_starts = Zone::tzif(&tzif(&starts, &types, b"STD\0DST\0", 0, "")).unwrap();
    for (rule, explicit, changes) in [
        (&ends_at_new_year, &explicit_ends, &ends),
        (&starts_at_new_year, &explicit_starts, &starts),
    ] {
        for &(t, _) in changes {
            for t in [t - 1, t] {
                assert_eq!(rule.offset(t), explicit.offset(t), "{t}");
                assert_eq!(rule.at(t), explicit.at(t), "{t}");
            }
        }
        for year in 1990..=2038 {
            for month in 1..=12 {
                let t = Date::new(year, month, 15).unwrap().days() * 86_400;
                assert_eq!(rule.offset(t), explicit.offset(t), "{year}-{month}");
            }
        }
    }
}

#[test]
fn rules_whose_daylight_overlaps_or_repeats_a_change_stay_in_daylight_all_year() {
    let local = |zone: &Zone, t| {
        let local = zone.at(t);
        (local.offset.seconds(), local.dst, local.abbreviation)
    };
    // Rule::parse accepts a rule whose daylight time runs past the next start,
    // and one whose start and end are the same instant. Pairing each start with
    // its own end keeps both in daylight time all year.
    for (text, daylight) in [
        ("STD0DST,M1.1.0/-3,M12.5.0/167", (3600, true, "DST".into())),
        ("EST5EDT,M1.1.0/0,M1.1.0/1", (-14_400, true, "EDT".into())),
    ] {
        let zone = Zone::posix(text).unwrap();
        let from = Date::new(1990, 1, 1).unwrap().days() * 86_400;
        let to = Date::new(2039, 1, 1).unwrap().days() * 86_400;
        for t in (from..to).step_by(3600) {
            assert_eq!(local(&zone, t), daylight, "{text} at {t}");
        }
    }
}

#[test]
fn new_rejects_out_of_range_time_without_overflow() {
    let day = Date::new(2024, 2, 29).unwrap();
    assert_eq!(DateTime::new(day, 24, 0, 0, 0, Offset::UTC), None);
    for (hour, minute, second, nanos) in [
        (u32::MAX, 0, 0, 0),
        (0, u32::MAX, 0, 0),
        (0, 0, u32::MAX, 0),
        (0, 0, 0, u32::MAX),
        (24, u32::MAX, u32::MAX, u32::MAX),
        (u32::MAX, u32::MAX, u32::MAX, u32::MAX),
    ] {
        assert_eq!(DateTime::new(day, hour, minute, second, nanos, Offset::UTC), None, "{hour} {minute} {second} {nanos}");
    }
    assert_eq!(DateTime::new(day, 23, 59, 59, 999_999_999, Offset::UTC).unwrap().rfc3339(), "2024-02-29T23:59:59.999999999Z");
}

#[test]
fn extreme_instants_in_a_zone_return_none_without_panicking() {
    // Both east and west rules, and a fixed zone either way, at the ends of i64.
    let cet = Zone::posix("CET-1CEST,M3.5.0,M10.5.0/3").unwrap();
    let est = Zone::posix("EST5EDT,M3.2.0,M11.1.0").unwrap();
    let east_zone = Zone::fixed("EAST", east(39_600));
    let west_zone = Zone::fixed("WEST", east(-43_200));
    let york = Zone::tzif(&york()).unwrap();
    for zone in [&cet, &est, &east_zone, &west_zone, &york] {
        for t in [i64::MIN, i64::MAX] {
            assert_eq!(DateTime::in_zone(t, 0, zone), None, "{t}");
            assert_eq!(DateTime::in_zone(t, 999_999_999, zone), None, "{t}");
            // Zone::at and Zone::offset are public too: neither may panic.
            assert_eq!(zone.offset(t), zone.at(t).offset, "{t}");
        }
    }
    assert_eq!(DateTime::from_unix(i64::MIN, 0, Offset::UTC), None);
    assert_eq!(DateTime::from_unix(i64::MAX, 0, Offset::UTC), None);
}

#[test]
fn an_offset_with_seconds_is_written_in_whole_minutes_and_utc_keeps_the_instant() {
    // The seconds of the offset (+01:01:01) are dropped, with no change to the local time.
    let time = DateTime::from_unix(784_111_777, 0, east(3661)).unwrap();
    assert_eq!(time.rfc3339(), "1994-11-06T09:50:38+01:01");
    assert_eq!(DateTime::parse_rfc3339(&time.rfc3339()).map(|t| t.unix()), Some(time.unix() + 1));
    // Writing it in UTC first keeps the instant.
    let utc = DateTime::from_unix(time.unix(), time.nanos(), Offset::UTC).unwrap();
    assert_eq!(DateTime::parse_rfc3339(&utc.rfc3339()).map(|t| t.unix()), Some(time.unix()));
}

#[test]
fn a_two_digit_year_is_the_one_within_50_years_of_now() {
    // 2085-01-01: "20" is 2120, 35 years ahead, not 2020, 65 years behind,
    // which is what its day name (Wednesday, where 2020-11-06 was a Friday)
    // says it is not.
    assert_eq!(http::parse("Wednesday, 06-Nov-20 08:49:37 GMT", 3_629_145_600), Some(4_760_326_177));
    // 1994-11-06: "00" is 2000, whose 29 February exists, six years ahead;
    // 1900, the year in the century of `now` with those digits, had none.
    assert_eq!(http::parse("Tuesday, 29-Feb-00 00:00:00 GMT", 784_111_777), Some(951_782_400));
    // 2050-01-01: "00" is 2100, whose 29 February does not exist, so the
    // century is settled first and the day read in 2000, 50 years behind.
    assert_eq!(http::parse("Tuesday, 29-Feb-00 00:00:00 GMT", 2_524_608_000), Some(951_782_400));
    // A date more than 50 years ahead is still the year before: from 2085
    // "99" would be 2199, past 2135, so it reads 2099.
    assert_eq!(http::parse("Thursday, 01-Jan-99 00:00:00 GMT", 3_629_145_600), Some(4_070_908_800));
}

/// Every type may point at the same bytes of the abbreviations, so their number and length are bounded: a small
/// file makes no large zone.
#[test]
fn a_zone_file_with_too_many_types_or_too_long_an_abbreviation_is_refused() {
    let chars = |length: usize| [vec![b'A'; length], vec![0]].concat();
    let zone = |types: usize, length: usize| Zone::tzif(&tzif(&[], &vec![(0, 0, 0); types], &chars(length), 0, ""));
    assert!(zone(256, 255).is_ok());
    assert_eq!(zone(257, 3).unwrap_err(), ZoneError::Malformed);
    assert_eq!(zone(1, 256).unwrap_err(), ZoneError::Malformed);
    assert_eq!(zone(100_000, 100_000).unwrap_err(), ZoneError::Malformed);
}

#[test]
fn an_error_goes_through_question_mark() {
    fn through<E: std::error::Error + 'static>(error: E) -> Result<(), Box<dyn std::error::Error>> {
        Err::<(), E>(error)?;
        Ok(())
    }
    fn text<E: std::error::Error + 'static>(error: E) -> String {
        through(error).unwrap_err().to_string()
    }
    assert_eq!(text(crate::zone::ZoneError::NotTzif), "not a TZif file");
}
