//! The app being deployed and the checks every writer relies on.
//!
//! Owns: `App` and `DeployError`. A writer only formats; it may assume
//! every field passed these checks, so no value holds a quote, a backslash,
//! a space or a line break. That keeps a value in its place, not its type:
//! YAML reads a bare `true`, `no`, `null` or `12345` as a boolean, null or
//! number, and a bare `-`, `@x` or `x:` as syntax. So every writer still
//! puts each name, image, path and region in double quotes, which these
//! characters never need escaped in, in YAML or TOML.

/// Why an app was refused.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DeployError {
    /// Not a DNS label: 1 to 63 of `a-z`, `0-9` and `-`, starting with a
    /// letter and not ending with `-`.
    BadName(String),
    /// An image reference with a character outside `A-Za-z0-9._-/:@`.
    BadImage(String),
    /// Not a path of `A-Za-z0-9._-/` starting with `/`.
    BadPath(String),
    /// A port of 0, instances with `min` above `max` or `max` of 0, or more
    /// memory or instances than a host gives.
    BadNumber(&'static str),
    /// A region outside `a-z`, `0-9` and `-`.
    BadRegion(String),
    /// A CI deployment field (registry, role/provider, environment, branch or
    /// target) that is empty or holds a character that could break out of YAML
    /// or shell quoting.
    BadField(&'static str, String),
}

/// A container app: what every host needs to run it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct App {
    pub(crate) name: String,
    pub(crate) image: String,
    pub(crate) port: u16,
    pub(crate) health: String,
    pub(crate) memory_mb: u32,
    pub(crate) min: u32,
    pub(crate) max: u32,
    pub(crate) region: String,
    pub(crate) data: Option<String>,
}

fn is_label(name: &str) -> bool {
    let b = name.as_bytes();
    !b.is_empty()
        && b.len() <= 63
        && b[0].is_ascii_lowercase()
        && b[b.len() - 1] != b'-'
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

impl App {
    /// An app called `name` running `image`, with the defaults the `cloud`
    /// image uses: port 8080, `/health`, 256 MB, one to three instances,
    /// region `iad`.
    pub fn new(name: &str, image: &str) -> Result<App, DeployError> {
        if !is_label(name) {
            return Err(DeployError::BadName(name.to_string()));
        }
        let fine = |c: char| c.is_ascii_alphanumeric() || "._-/:@".contains(c);
        if image.is_empty() || !image.chars().all(fine) {
            return Err(DeployError::BadImage(image.to_string()));
        }
        Ok(App {
            name: name.to_string(),
            image: image.to_string(),
            port: 8080,
            health: "/health".to_string(),
            memory_mb: 256,
            min: 1,
            max: 3,
            region: "iad".to_string(),
            data: None,
        })
    }

    /// The port the app listens on, given to it as `PORT`.
    pub fn port(mut self, port: u16) -> Result<App, DeployError> {
        if port == 0 {
            return Err(DeployError::BadNumber("port"));
        }
        self.port = port;
        Ok(self)
    }

    /// The path that answers 200 while the app is healthy.
    pub fn health(mut self, path: &str) -> Result<App, DeployError> {
        let fine = |c: char| c.is_ascii_alphanumeric() || "._-/".contains(c);
        if !path.starts_with('/') || !path.chars().all(fine) {
            return Err(DeployError::BadPath(path.to_string()));
        }
        self.health = path.to_string();
        Ok(self)
    }

    /// Memory for each instance, in megabytes.
    pub fn memory_mb(mut self, mb: u32) -> Result<App, DeployError> {
        if mb == 0 {
            return Err(DeployError::BadNumber("memory"));
        }
        self.memory_mb = mb;
        Ok(self)
    }

    /// How many instances run: at least `min` (0 lets the host stop all
    /// of them when idle) and at most `max`.
    pub fn instances(mut self, min: u32, max: u32) -> Result<App, DeployError> {
        if max == 0 || min > max {
            return Err(DeployError::BadNumber("instances"));
        }
        self.min = min;
        self.max = max;
        Ok(self)
    }

    /// A directory that the app writes to, such as `/data` of the `notes` image.
    /// The rest of the filesystem stays read-only. ECS, its OpenTofu file and
    /// Kubernetes mount an empty volume there, which is lost with the instance.
    /// On Fargate the image has to declare the directory as a `VOLUME` and own it
    /// by the user that the program runs as, or the program cannot write there.
    ///
    /// `dir` is an absolute path in its plain form, such as `/data` or
    /// `/var/lib/app`: no empty, `.` or `..` part and no trailing slash, since
    /// Fargate gives the volume its owner only where the path is exactly that of
    /// the `VOLUME`. `/`, `/etc`, `/proc`, `/sys`, `/dev` and what is under them
    /// are refused. A directory that holds the program would hide it, which
    /// nothing here can know.
    pub fn data(mut self, dir: &str) -> Result<App, DeployError> {
        let fine = |c: char| c.is_ascii_alphanumeric() || "._-".contains(c);
        let part = |p: &str| !p.is_empty() && p != "." && p != ".." && p.chars().all(fine);
        let plain = dir.strip_prefix('/').is_some_and(|rest| rest.split('/').all(part));
        let system = matches!(dir.split('/').nth(1), Some("etc" | "proc" | "sys" | "dev"));
        if !plain || system {
            return Err(DeployError::BadPath(dir.to_string()));
        }
        self.data = Some(dir.to_string());
        Ok(self)
    }

    /// The host's region, such as `iad` on Fly or `us-central1` on Cloud Run.
    pub fn region(mut self, region: &str) -> Result<App, DeployError> {
        if region.is_empty() || !region.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-') {
            return Err(DeployError::BadRegion(region.to_string()));
        }
        self.region = region.to_string();
        Ok(self)
    }
}

impl std::fmt::Display for DeployError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            DeployError::BadName(_) => f.write_str("the name is not a DNS label"),
            DeployError::BadImage(_) => f.write_str("the image reference has a character that is not allowed"),
            DeployError::BadPath(_) => f.write_str("the path is not a plain absolute path"),
            DeployError::BadNumber(field) => write!(f, "the number is out of range: {field}"),
            DeployError::BadRegion(_) => f.write_str("the region is not a region name"),
            DeployError::BadField(field, _) => write!(f, "the field {field} is empty or has a character that is not allowed"),
        }
    }
}

impl std::error::Error for DeployError {}
