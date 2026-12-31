//! HTTP dates (RFC 9110 section 5.6.7), as seconds since 1970-01-01 UTC.
//!
//! Owns: `parse` and `format`. No clock: "now" is an argument. Never
//! absorbs: the calendar (`calendar`) or reading the clock (the caller).
//! The properties it keeps, tested in `files/src/tests.rs` and `tests.rs`: `parse` takes all three
//! formats (`Sun, 06 Nov 1994 08:49:37 GMT`, `Sunday, 06-Nov-94 08:49:37
//! GMT`, `Sun Nov  6 08:49:37 1994`) and nothing else: the grammar is case
//! sensitive and has no extra blanks, a day must exist in its month (leap
//! years by the Gregorian rule), hours, minutes and seconds must be in
//! range, so a malformed date is `None` and the field that held it is ignored
//! by the caller; the day name is read but not checked against the date, as
//! RFC 5322 lets a recipient do; a leap second (`:60`) is refused; a two-digit
//! year is the one within 50 years of `now`, as the RFC says (a date that
//! would be more than 50 years ahead is the most recent year before it with
//! the same two digits); `format` writes only the preferred format, and
//! `parse(format(t)) == t`. Moved here from `files`, which uses it.

use crate::calendar::{civil_from_days as civil, days_from_civil as days, days_in_month};
use crate::push_digits;

const DAYS: [&str; 7] = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const LONG_DAYS: [&str; 7] = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/// 9999-12-31 23:59:59, the last second that four digits can write.
const LAST: i64 = 253_402_300_799;

/// `t` seconds since the epoch as `Sun, 06 Nov 1994 08:49:37 GMT`. A time
/// outside the years 1970 to 9999 is moved to the nearest end of that range.
pub fn format(t: i64) -> String {
    let t = t.clamp(0, LAST);
    let (days, secs) = (t.div_euclid(86_400), t.rem_euclid(86_400));
    let (y, m, d) = civil(days);
    let weekday = (days + 4).rem_euclid(7) as usize; // 1970-01-01 was a Thursday
    let secs = secs as u32; // below 86 400
    let mut out = String::with_capacity(29);
    out.push_str(DAYS[weekday]);
    out.push_str(", ");
    push_digits(&mut out, d, 10);
    out.push(' ');
    out.push_str(MONTHS[m as usize - 1]);
    out.push(' ');
    push_digits(&mut out, y as u32, 1000);
    out.push(' ');
    push_digits(&mut out, secs / 3600, 10);
    out.push(':');
    push_digits(&mut out, secs % 3600 / 60, 10);
    out.push(':');
    push_digits(&mut out, secs % 60, 10);
    out.push_str(" GMT");
    out
}

/// The seconds since the epoch that `s` says, in any of the three formats.
/// `now` (seconds since the epoch) settles a two-digit year.
pub fn parse(s: &str, now: i64) -> Option<i64> {
    let parts: Vec<&str> = s.split(' ').collect();
    match parts.as_slice() {
        // IMF-fixdate
        [name, day, month, year, time, "GMT"] if short_day(name.strip_suffix(',')?) => {
            instant(number(year, 4)?, month, number(day, 2)?, time)
        }
        // rfc850-date
        [name, date, time, "GMT"] if LONG_DAYS.contains(&name.strip_suffix(',')?) => {
            let mut fields = date.split('-');
            let (day, month, year) = (fields.next()?, fields.next()?, fields.next()?);
            if fields.next().is_some() {
                return None;
            }
            let (day, year) = (number(day, 2)?, number(year, 2)?);
            let year = whole_century(now) + year;
            // The century is settled before the day is checked, so that a day
            // the base year lacks is read in the year before it: 2100 has no
            // 29 February, and from 2050 that date is 2000, which has one. A
            // day past the end of its month orders as the day after it (29
            // February of 2100 as 1 March), so a late year still steps back.
            let t = days(year, month_number(month)?, day as u32) * 86_400 + seconds_of_day(time)?;
            let year = if t > fifty_years_after(now) { year - 100 } else { year };
            instant(year, month, day, time)
        }
        // asctime-date, whose day is two digits or a blank and one digit
        [name, month, day, time, year] if short_day(name) => instant(number(year, 4)?, month, number(day, 2)?, time),
        [name, month, "", day, time, year] if short_day(name) => instant(number(year, 4)?, month, number(day, 1)?, time),
        _ => None,
    }
}

fn short_day(name: &str) -> bool {
    DAYS.contains(&name)
}

/// `s` if it is exactly `width` ASCII digits.
fn number(s: &str, width: usize) -> Option<i64> {
    if s.len() != width || !s.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    s.parse().ok()
}

/// The first year of the century that holds the year 50 years after `now`.
/// `whole_century(now) + year`, for a two-digit `year`, is then at least 49
/// years before `now` and at most 149 years after it, so the caller's
/// correction for a date more than 50 years ahead brings the late ones back
/// and every year read stays within 50 years of `now`.
fn whole_century(now: i64) -> i64 {
    (civil(now.div_euclid(86_400)).0 + 50).div_euclid(100) * 100
}

/// `now` plus 50 years, by the calendar.
fn fifty_years_after(now: i64) -> i64 {
    let (y, m, d) = civil(now.div_euclid(86_400));
    let (y, d) = (y + 50, d.min(days_in_month(y + 50, m)));
    days(y, m, d) * 86_400 + now.rem_euclid(86_400)
}

/// The instant of a date and a `hh:mm:ss` time, if both exist.
fn instant(year: i64, month: &str, day: i64, time: &str) -> Option<i64> {
    let month = month_number(month)?;
    if day < 1 || day > i64::from(days_in_month(year, month)) {
        return None;
    }
    Some(days(year, month, day as u32) * 86_400 + seconds_of_day(time)?)
}

/// The number of `month`, 1 to 12.
fn month_number(month: &str) -> Option<u32> {
    Some(MONTHS.iter().position(|m| *m == month)? as u32 + 1)
}

/// The seconds after midnight that the `hh:mm:ss` `time` says, if it is a time.
fn seconds_of_day(time: &str) -> Option<i64> {
    let bytes = time.as_bytes();
    if bytes.len() != 8 || bytes[2] != b':' || bytes[5] != b':' {
        return None;
    }
    let (h, m, s) = (number(&time[0..2], 2)?, number(&time[3..5], 2)?, number(&time[6..8], 2)?);
    if h > 23 || m > 59 || s > 59 {
        return None;
    }
    Some(h * 3600 + m * 60 + s)
}
