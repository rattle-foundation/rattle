//! Azure Key Vault secrets client.
//!
//! Owns: `AzureConfig` and `AzureClient`, implementing `get_secret`
//! (`GET /secrets/{name}/{version}?api-version=7.4` or without version)
//! with Bearer authentication.

use crate::error::{DetailedError, Error};
use crate::secret::{validate_endpoint, validate_segment, validate_token, SecretValue};
use crate::send_request;
use client::request::Request;
use client::Options;
use std::fmt;

/// Azure Key Vault REST API version used for secret reads.
pub const API_VERSION: &str = "7.4";

/// Connection and authentication settings for Azure Key Vault.
#[derive(Clone)]
pub struct AzureConfig {
    /// Vault endpoint URL (`"https://myvault.vault.azure.net"` or loopback `"http://127.0.0.1:8080"`).
    pub endpoint: String,
    /// Microsoft Entra ID Bearer access token. Never printed in `Debug`.
    bearer_token: String,
}

impl AzureConfig {
    pub fn new(endpoint: &str, bearer_token: &str) -> AzureConfig {
        AzureConfig {
            endpoint: endpoint.to_string(),
            bearer_token: bearer_token.to_string(),
        }
    }
}

impl fmt::Debug for AzureConfig {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("AzureConfig")
            .field("endpoint", &self.endpoint)
            .field("bearer_token", &"[redacted]")
            .finish()
    }
}

/// Client for Azure Key Vault secrets.
#[derive(Debug)]
pub struct AzureClient {
    config: AzureConfig,
    options: Options,
}

impl AzureClient {
    pub fn new(config: AzureConfig) -> AzureClient {
        AzureClient { config, options: Options::default() }
    }

    pub fn with_options(config: AzureConfig, options: Options) -> AzureClient {
        AzureClient { config, options }
    }

    /// Reads a secret via `GET /secrets/{name}/{version}?api-version=7.4`
    /// (or `/secrets/{name}?api-version=7.4` when `version` is `None`).
    pub fn get_secret(&self, name: &str, version: Option<&str>) -> Result<SecretValue, Error> {
        self.get_secret_detailed(name, version).map_err(DetailedError::into_error)
    }

    /// Like `get_secret`, and an error has the name that the service gave it
    /// too: see `DetailedError::name`.
    pub fn get_secret_detailed(&self, name: &str, version: Option<&str>) -> Result<SecretValue, DetailedError> {
        validate_endpoint(&self.config.endpoint)?;
        validate_segment(name, "secret name")?;
        if let Some(v) = version {
            validate_segment(v, "secret version")?;
        }
        validate_token(&self.config.bearer_token)?;

        let url = match version {
            Some(v) => format!(
                "{}/secrets/{}/{}?api-version={}",
                self.config.endpoint, name, v, API_VERSION
            ),
            None => format!(
                "{}/secrets/{}?api-version={}",
                self.config.endpoint, name, API_VERSION
            ),
        };
        let auth = format!("Bearer {}", self.config.bearer_token);
        let request = Request::new("GET", &url)
            .map_err(|_| Error::BadInput("could not build Azure request URL"))?
            .header("Authorization", &auth)
            .map_err(|_| Error::BadInput("invalid Authorization header"))?;

        let response = send_request(&request, &self.options)?;
        let text = std::str::from_utf8(&response.body)
            .map_err(|_| Error::Json("response body is not valid UTF-8"))?;
        let doc = json::decode(text).map_err(|_| Error::Json("malformed JSON response"))?;
        let value = doc
            .get("value")
            .and_then(|v| v.as_str())
            .ok_or(Error::Json("missing value string"))?;
        Ok(SecretValue::from_string(value.to_string())?)
    }
}
