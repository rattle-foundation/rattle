//! Each test sends requests through `server::answer`: no socket, and a database of its own.
use super::*;
use http::response::Response;

fn start(name: &str) -> Router<Handler> {
    let path = std::env::temp_dir().join(format!("accounts-{}-{name}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    // `file!` names this file from the folder that was built in, so this is `static/` of the app.
    let assets = Path::new(file!())
        .parent()
        .and_then(Path::parent)
        .unwrap()
        .join("static");
    router(app(&path, password::MIN_ITERATIONS).unwrap(), &assets).unwrap()
}

fn ask(
    router: &Router<Handler>,
    method: &str,
    path: &str,
    headers: &[(&str, &str)],
    body: &str,
) -> Response {
    let mut sent = vec![("Host", "127.0.0.1")];
    sent.extend_from_slice(headers);
    server::answer(router, method, path, &sent, body.as_bytes())
}

fn said(answer: &Response) -> String {
    String::from_utf8_lossy(&answer.body).into_owned()
}

fn header<'a>(answer: &'a Response, name: &str) -> &'a str {
    answer
        .headers()
        .iter()
        .find(|(key, _)| key == name)
        .map(|(_, value)| value.as_str())
        .unwrap()
}

/// Signs NAME up and in, and returns the cookie that a browser would send back.
fn signed_in(router: &Router<Handler>, name: &str) -> String {
    let form = format!("name={name}&password=correct+horse");
    assert_eq!(ask(router, "POST", "/signup", &[], &form).status, 201);
    let answer = ask(router, "POST", "/login", &[], &form);
    assert_eq!(answer.status, 303, "{}", said(&answer));
    header(&answer, "Set-Cookie")
        .split(';')
        .next()
        .unwrap()
        .to_string()
}

#[test]
fn a_note_is_read_by_its_owner_only() {
    let router = start("owner");
    let (ann, bob) = (signed_in(&router, "ann"), signed_in(&router, "bob"));
    let (ann, bob) = ([("Cookie", ann.as_str())], [("Cookie", bob.as_str())]);
    assert_eq!(ask(&router, "POST", "/notes", &ann, "text=my+secret").status, 303);
    assert!(said(&ask(&router, "GET", "/notes/1", &ann, "")).contains("my secret"));
    let other = ask(&router, "GET", "/notes/1", &bob, "");
    assert_eq!(other.status, 404);
    assert!(!said(&other).contains("secret"));
    assert!(!said(&ask(&router, "GET", "/", &bob, "")).contains("secret"));
    assert_eq!(ask(&router, "GET", "/notes/1", &[], "").status, 401);
}

#[test]
fn a_wrong_password_and_an_unknown_name_are_answered_alike() {
    let router = start("password");
    signed_in(&router, "ann");
    let wrong = ask(
        &router,
        "POST",
        "/login",
        &[],
        "name=ann&password=wrong+horse",
    );
    let unknown = ask(
        &router,
        "POST",
        "/login",
        &[],
        "name=eve&password=wrong+horse",
    );
    assert_eq!(wrong.status, 401);
    assert_eq!(wrong, unknown);
}

#[test]
fn a_form_posted_from_another_site_is_refused() {
    let router = start("csrf");
    let ann = signed_in(&router, "ann");
    for from in [
        ("Sec-Fetch-Site", "cross-site"),
        ("Origin", "https://elsewhere.example"),
    ] {
        let answer = ask(
            &router,
            "POST",
            "/notes",
            &[("Cookie", ann.as_str()), from],
            "text=planted",
        );
        assert_eq!(answer.status, 403, "{}", said(&answer));
    }
    assert!(!said(&ask(&router, "GET", "/", &[("Cookie", ann.as_str())], "")).contains("planted"));
}

#[test]
fn a_name_is_taken_once() {
    let router = start("twice");
    signed_in(&router, "ann");
    assert_eq!(ask(&router, "POST", "/signup", &[], "name=ann&password=another+horse").status, 409);
}

#[test]
fn signing_out_ends_the_session() {
    let router = start("logout");
    let ann = signed_in(&router, "ann");
    let ann = [("Cookie", ann.as_str())];
    assert!(said(&ask(&router, "GET", "/", &ann, "")).contains("Sign out"));
    assert_eq!(ask(&router, "POST", "/logout", &ann, "").status, 303);
    // the old cookie, kept by someone, is worth nothing
    assert!(said(&ask(&router, "GET", "/", &ann, "")).contains("Sign in"));
}

#[test]
fn what_was_typed_stays_text_and_the_style_is_served() {
    let router = start("page");
    let ann = signed_in(&router, "ann");
    let ann = [("Cookie", ann.as_str())];
    ask(
        &router,
        "POST",
        "/notes",
        &ann,
        "text=%3Cscript%3Ealert(1)%3C%2Fscript%3E",
    );
    let page = said(&ask(&router, "GET", "/", &ann, ""));
    assert!(page.contains("&lt;script&gt;") && !page.contains("<script>"), "{page}");
    assert_eq!(header(&ask(&router, "GET", "/static/style.css", &[], ""), "Content-Type"), "text/css; charset=utf-8");
}
