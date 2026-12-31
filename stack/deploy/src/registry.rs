//! Container image registry URIs and repository configs for Google Artifact
//! Registry, AWS ECR, Azure Container Registry (ACR) and Oracle Cloud
//! Infrastructure Registry (OCIR).
//!
//! Owns: `Registry`, `RegistryError`, and the four URI + JSON writers. Every
//! field is validated before any output is formatted.

/// Why a container registry reference or provider-specific argument was refused.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RegistryError {
    /// Not a valid project, account, registry name or namespace
    /// (1 to 63 of `a-z`, `0-9`, `-`, `_`, starting with alphanumeric).
    BadAccount(String),
    /// Not a valid Azure Container Registry name (5 to 50 ASCII letters and digits only).
    BadAcrName(String),
    /// A region outside `a-z`, `0-9` and `-`.
    BadRegion(String),
    /// Not a valid repository path (1 to 128 of `a-z`, `0-9`, `.`, `_`, `-`, `/`,
    /// no leading/trailing `/`, no `//` or `..`).
    BadRepository(String),
    /// Not a valid image tag (1 to 128 of `A-Za-z0-9._-`, not starting with `.` or `-`).
    BadTag(String),
    /// Not a valid OCI compartment or tenancy OCID.
    BadCompartmentId(String),
}

/// A container image location in a cloud container registry.
///
/// Every field (`project_or_account`, `region`, `repository`, `tag`) is used
/// uniformly across all four cloud providers.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Registry {
    pub(crate) project_or_account: String,
    pub(crate) region: String,
    pub(crate) repository: String,
    pub(crate) tag: String,
}

fn is_valid_account(val: &str) -> bool {
    let b = val.as_bytes();
    if b.is_empty() || b.len() > 63 {
        return false;
    }
    let is_alnum = |c: u8| c.is_ascii_lowercase() || c.is_ascii_digit();
    is_alnum(b[0])
        && b[b.len() - 1] != b'-'
        && b.iter().all(|c| is_alnum(*c) || *c == b'-' || *c == b'_')
}

/// Azure Container Registry names must be 5 to 50 ASCII alphanumeric characters
/// only (no hyphens or underscores).
fn is_valid_acr_name(name: &str) -> bool {
    let b = name.as_bytes();
    (5..=50).contains(&b.len()) && b.iter().all(u8::is_ascii_alphanumeric)
}

fn is_valid_region(region: &str) -> bool {
    !region.is_empty()
        && region.len() <= 63
        && region.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

fn is_valid_repository(repo: &str) -> bool {
    if repo.is_empty()
        || repo.len() > 128
        || repo.starts_with('/')
        || repo.ends_with('/')
        || repo.contains("//")
        || repo.contains("..")
    {
        return false;
    }
    repo.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || "._-/".contains(c))
}

fn is_valid_tag(tag: &str) -> bool {
    let b = tag.as_bytes();
    if b.is_empty() || b.len() > 128 || b[0] == b'.' || b[0] == b'-' {
        return false;
    }
    tag.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))
}

fn is_valid_compartment_id(id: &str) -> bool {
    let rest = id
        .strip_prefix("ocid1.compartment.")
        .or_else(|| id.strip_prefix("ocid1.tenancy."));
    match rest {
        Some(tail) if !tail.is_empty() && id.len() <= 255 => {
            tail.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_'))
        }
        _ => false,
    }
}

impl Registry {
    /// A container registry target validated for all four cloud providers.
    pub fn new(
        project_or_account: &str,
        region: &str,
        repository: &str,
        tag: &str,
    ) -> Result<Registry, RegistryError> {
        if !is_valid_account(project_or_account) {
            return Err(RegistryError::BadAccount(project_or_account.to_string()));
        }
        if !is_valid_region(region) {
            return Err(RegistryError::BadRegion(region.to_string()));
        }
        if !is_valid_repository(repository) {
            return Err(RegistryError::BadRepository(repository.to_string()));
        }
        if !is_valid_tag(tag) {
            return Err(RegistryError::BadTag(tag.to_string()));
        }
        Ok(Registry {
            project_or_account: project_or_account.to_string(),
            region: region.to_string(),
            repository: repository.to_string(),
            tag: tag.to_string(),
        })
    }
}

/// Google Artifact Registry image URI:
/// `REGION-docker.pkg.dev/PROJECT/REPOSITORY:TAG`.
pub fn artifact_registry_uri(r: &Registry) -> String {
    format!(
        "{region}-docker.pkg.dev/{project}/{repo}:{tag}",
        region = r.region,
        project = r.project_or_account,
        repo = r.repository,
        tag = r.tag,
    )
}

/// Google Artifact Registry repository and cleanup policy JSON.
///
/// If `repository` includes an image path segment (e.g. `apps/notes`), the
/// top-level repository name (`apps`) is used for the resource name.
pub fn artifact_registry_json(r: &Registry) -> String {
    let repo_name = r.repository.split('/').next().unwrap_or(&r.repository);
    format!(
        "{{\n\
         \x20 \"name\": \"projects/{project}/locations/{region}/repositories/{repo}\",\n\
         \x20 \"format\": \"DOCKER\",\n\
         \x20 \"cleanupPolicies\": {{\n\
         \x20   \"keep-recent\": {{\n\
         \x20     \"id\": \"keep-recent\",\n\
         \x20     \"action\": \"KEEP\",\n\
         \x20     \"mostRecentVersions\": {{\n\
         \x20       \"keepCount\": 10\n\
         \x20     }}\n\
         \x20   }},\n\
         \x20   \"delete-untagged\": {{\n\
         \x20     \"id\": \"delete-untagged\",\n\
         \x20     \"action\": \"DELETE\",\n\
         \x20     \"condition\": {{\n\
         \x20       \"tagState\": \"UNTAGGED\",\n\
         \x20       \"olderThan\": \"604800s\"\n\
         \x20     }}\n\
         \x20   }}\n\
         \x20 }}\n\
         }}\n",
        project = r.project_or_account,
        region = r.region,
        repo = repo_name,
    )
}

/// AWS Elastic Container Registry image URI:
/// `ACCOUNT.dkr.ecr.REGION.amazonaws.com/REPOSITORY:TAG`.
pub fn ecr_uri(r: &Registry) -> String {
    format!(
        "{account}.dkr.ecr.{region}.amazonaws.com/{repo}:{tag}",
        account = r.project_or_account,
        region = r.region,
        repo = r.repository,
        tag = r.tag,
    )
}

/// AWS ECR lifecycle policy JSON.
pub fn ecr_lifecycle_json(r: &Registry) -> String {
    format!(
        "{{\n\
         \x20 \"repositoryName\": \"{repo}\",\n\
         \x20 \"rules\": [\n\
         \x20   {{\n\
         \x20     \"rulePriority\": 1,\n\
         \x20     \"description\": \"Expire untagged images after 7 days\",\n\
         \x20     \"selection\": {{\n\
         \x20       \"tagStatus\": \"untagged\",\n\
         \x20       \"countType\": \"sinceImagePushed\",\n\
         \x20       \"countUnit\": \"days\",\n\
         \x20       \"countNumber\": 7\n\
         \x20     }},\n\
         \x20     \"action\": {{\n\
         \x20       \"type\": \"expire\"\n\
         \x20     }}\n\
         \x20   }}\n\
         \x20 ]\n\
         }}\n",
        repo = r.repository,
    )
}

/// Azure Container Registry image URI:
/// `ACCOUNT.azurecr.io/REPOSITORY:TAG`.
///
/// Enforces Azure's ACR naming rule (5 to 50 ASCII alphanumeric characters only).
pub fn acr_uri(r: &Registry) -> Result<String, RegistryError> {
    if !is_valid_acr_name(&r.project_or_account) {
        return Err(RegistryError::BadAcrName(r.project_or_account.clone()));
    }
    Ok(format!(
        "{account}.azurecr.io/{repo}:{tag}",
        account = r.project_or_account,
        repo = r.repository,
        tag = r.tag,
    ))
}

/// Azure Container Registry ARM JSON with `adminUserEnabled: false`.
///
/// Enforces Azure's ACR naming rule (5 to 50 ASCII alphanumeric characters only).
pub fn acr_json(r: &Registry) -> Result<String, RegistryError> {
    if !is_valid_acr_name(&r.project_or_account) {
        return Err(RegistryError::BadAcrName(r.project_or_account.clone()));
    }
    Ok(format!(
        "{{\n\
         \x20 \"$schema\": \"https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#\",\n\
         \x20 \"contentVersion\": \"1.0.0.0\",\n\
         \x20 \"resources\": [\n\
         \x20   {{\n\
         \x20     \"type\": \"Microsoft.ContainerRegistry/registries\",\n\
         \x20     \"apiVersion\": \"2023-07-01\",\n\
         \x20     \"name\": \"{account}\",\n\
         \x20     \"location\": \"{region}\",\n\
         \x20     \"sku\": {{\n\
         \x20       \"name\": \"Standard\"\n\
         \x20     }},\n\
         \x20     \"properties\": {{\n\
         \x20       \"adminUserEnabled\": false,\n\
         \x20       \"publicNetworkAccess\": \"Enabled\"\n\
         \x20     }}\n\
         \x20   }}\n\
         \x20 ]\n\
         }}\n",
        account = r.project_or_account,
        region = r.region,
    ))
}

/// Oracle Cloud Infrastructure Registry image URI:
/// `REGION.ocir.io/NAMESPACE/REPOSITORY:TAG`.
pub fn ocir_uri(r: &Registry) -> String {
    format!(
        "{region}.ocir.io/{ns}/{repo}:{tag}",
        region = r.region,
        ns = r.project_or_account,
        repo = r.repository,
        tag = r.tag,
    )
}

/// OCI Artifacts `CreateContainerRepositoryDetails` JSON (private by default).
///
/// Emits only the documented API fields (`compartmentId`, `displayName`,
/// `isPublic`) and requires a validated OCI compartment or tenancy OCID.
pub fn ocir_json(r: &Registry, compartment_id: &str) -> Result<String, RegistryError> {
    if !is_valid_compartment_id(compartment_id) {
        return Err(RegistryError::BadCompartmentId(compartment_id.to_string()));
    }
    Ok(format!(
        "{{\n\
         \x20 \"compartmentId\": \"{compartment_id}\",\n\
         \x20 \"displayName\": \"{repo}\",\n\
         \x20 \"isPublic\": false\n\
         }}\n",
        compartment_id = compartment_id,
        repo = r.repository,
    ))
}

impl std::fmt::Display for RegistryError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            RegistryError::BadAccount(_) => f.write_str("the account or registry name is not valid"),
            RegistryError::BadAcrName(_) => f.write_str("the Azure registry name is not valid"),
            RegistryError::BadRegion(_) => f.write_str("the region is not a region name"),
            RegistryError::BadRepository(_) => f.write_str("the repository path is not valid"),
            RegistryError::BadTag(_) => f.write_str("the image tag is not valid"),
            RegistryError::BadCompartmentId(_) => f.write_str("the OCI compartment id is not valid"),
        }
    }
}

impl std::error::Error for RegistryError {}
