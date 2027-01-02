//! AWS Secrets Manager client.
//!
//! Owns: `AwsConfig` and `AwsClient`, implementing `get_secret_value`
//! (`POST /` with `X-Amz-Target: secretsmanager.GetSecretValue` and
//! `Content-Type: application/x-amz-json-1.1`), signed via
//! `object_store::sigv4::sign`.

use crate::base64;
use crate::error::{DetailedError, Error};
use crate::secret::{
    validate_endpoint, validate_secret_id, validate_segment, validate_token, SecretValue,
};
use crate::send_request;
use client::request::Request;
use client::url::Url;
use client::Options;
use json::Value;
use object_store::sigv4::{self, Credentials, Date, Header};
use std::fmt;

const TARGET_GET_SECRET_VALUE: &str = "secretsmanager.GetSecretValue";
const CONTENT_TYPE: &str = "application/x-amz-json-1.1";
const SERVICE: &str = "secretsmanager";

/// Connection and authentication settings for AWS Secrets Manager.
#[derive(Clone)]
pub struct AwsConfig {
    /// Endpoint URL (`"https://secretsmanager.us-east-1.amazonaws.com"` or loopback `"http://127.0.0.1:8080"`).
    pub endpoint: String,
    /// AWS region (e.g. `"us-east-1"`).
    pub region: String,
    /// AWS access key ID and secret access key. Never printed in `Debug`.
    pub credentials: Credentials,
}

impl AwsConfig {
    pub fn new(endpoint: &str, region: &str, credentials: Credentials) -> AwsConfig {
        AwsConfig {
            endpoint: endpoint.to_string(),
            region: region.to_string(),
            credentials,
        }
    }
}

impl fmt::Debug for AwsConfig {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("AwsConfig")
            .field("endpoint", &self.endpoint)
            .field("region", &self.region)
            .field("credentials", &"[redacted]")
            .finish()
    }
}

/// Client for AWS Secrets Manager.
#[derive(Debug)]
pub struct AwsClient {
    config: AwsConfig,
    options: Options,
}

impl AwsClient {
    pub fn new(config: AwsConfig) -> AwsClient {
        AwsClient { config, options: Options::default() }
    }

    pub fn with_options(config: AwsConfig, options: Options) -> AwsClient {
        AwsClient { config, options }
    }

    /// Reads a secret value via `POST /` with target `secretsmanager.GetSecretValue`.
    pub fn get_secret_value(
        &self,
        secret_id: &str,
        version_id: Option<&str>,
        date: &Date,
    ) -> Result<SecretValue, Error> {
        self.get_secret_value_detailed(secret_id, version_id, date).map_err(DetailedError::into_error)
    }

    /// Like `get_secret_value`, and an error has the name that the service gave it
    /// too: see `DetailedError::name`.
    pub fn get_secret_value_detailed(
        &self,
        secret_id: &str,
        version_id: Option<&str>,
        date: &Date,
    ) -> Result<SecretValue, DetailedError> {
        validate_endpoint(&self.config.endpoint)?;
        validate_segment(&self.config.region, "region")?;
        validate_secret_id(secret_id, "secret_id")?;
        if let Some(vid) = version_id {
            validate_segment(vid, "version_id")?;
        }
        if !date.is_valid() {
            return Err(Error::BadDate("not a valid date and time").into());
        }
        if let Some(token) = &self.config.credentials.session_token {
            validate_token(token)?;
        }

        let mut fields = vec![("SecretId".to_string(), Value::String(secret_id.to_string()))];
        if let Some(vid) = version_id {
            fields.push(("VersionId".to_string(), Value::String(vid.to_string())));
        }
        let body = json::encode(&Value::Object(fields));

        let url_text = format!("{}/", self.config.endpoint);
        let parsed = Url::parse(&url_text)
            .map_err(|_| Error::BadInput("could not parse AWS endpoint URL"))?;
        let authority = parsed.authority();

        let sign_headers = [
            Header::new("content-type", CONTENT_TYPE),
            Header::new("x-amz-target", TARGET_GET_SECRET_VALUE),
        ];
        let signed = sigv4::sign(
            &self.config.credentials,
            "POST",
            "/",
            "",
            &sign_headers,
            body.as_bytes(),
            date,
            &self.config.region,
            SERVICE,
            &authority,
        );

        let mut request = Request::new("POST", &url_text)
            .map_err(|_| Error::BadInput("could not build AWS request"))?
            .header("Content-Type", CONTENT_TYPE)
            .map_err(|_| Error::BadInput("invalid Content-Type header"))?
            .header("X-Amz-Target", TARGET_GET_SECRET_VALUE)
            .map_err(|_| Error::BadInput("invalid X-Amz-Target header"))?
            .header("x-amz-date", &signed.amz_date)
            .map_err(|_| Error::BadInput("invalid x-amz-date header"))?
            .header("x-amz-content-sha256", &signed.content_sha256)
            .map_err(|_| Error::BadInput("invalid x-amz-content-sha256 header"))?;
        if let Some(token) = &self.config.credentials.session_token {
            request = request
                .header("X-Amz-Security-Token", token)
                .map_err(|_| Error::BadInput("invalid X-Amz-Security-Token header"))?;
        }
        let request = request
            .header("Authorization", &signed.authorization)
            .map_err(|_| Error::BadInput("invalid Authorization header"))?
            .body(body.as_bytes());

        let response = send_request(&request, &self.options)?;
        let text = std::str::from_utf8(&response.body)
            .map_err(|_| Error::Json("response body is not valid UTF-8"))?;
        let doc = json::decode(text).map_err(|_| Error::Json("malformed JSON response"))?;

        if let Some(secret_string) = doc.get("SecretString").and_then(|v| v.as_str()) {
            return Ok(SecretValue::from_string(secret_string.to_string())?);
        }
        if let Some(secret_binary) = doc.get("SecretBinary").and_then(|v| v.as_str()) {
            let decoded = base64::decode(secret_binary)?;
            return Ok(SecretValue::new(decoded)?);
        }
        Err(Error::Json("missing SecretString or SecretBinary").into())
    }
}
