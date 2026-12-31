// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! A static site on Amazon CloudFront: a CloudFormation template
//! (`aws cloudformation deploy --template-file site.json --stack-name NAME`).
//!
//! Owns: `cloudfront_template`. The bucket is private; only this distribution
//! reads it, through an origin access control that signs its requests.
//!
//! A bucket holds files and no folders, and the `DefaultRootObject` of a
//! distribution answers `/` alone. So a function at the edge asks the bucket
//! for `about/index.html` when a visitor asks for `/about` or `/about/`: that
//! is where `ui_server::site` and most site builders write the page.

/// The id of CloudFront's managed cache policy `CachingOptimized`, the same in
/// every account.
const CACHING_OPTIMIZED: &str = "658327ea-f89d-4fab-a63d-7e88639e58f6";

/// The CloudFront function that turns the address of a page into its file.
/// An address in `/.well-known/` stays as it is: `apple-app-site-association`
/// there has no dot, and is a file. Elsewhere a last part with a dot (`/app.js`)
/// is a file.
/// It stands in a JSON string: no quote, backslash or line end.
pub(crate) const PAGE_FILE: &str = "function handler(event) { \
    var request = event.request; \
    if (request.uri.startsWith('/.well-known/')) { return request; } \
    var last = request.uri.split('/').pop(); \
    if (last === '') { request.uri += 'index.html'; } \
    else if (!last.includes('.')) { request.uri += '/index.html'; } \
    return request; }";

/// The template for the site `name`, or `None` if the name is not 1 to 60 of
/// `a-z`, `0-9` and `-`. The names of the bucket and the domain are chosen by
/// AWS and are outputs of the stack. A page `about/index.html` answers at
/// `/about` and `/about/`. Outside `/.well-known/`, a last part with a dot is
/// taken for a file, and one without for a page: a file `LICENSE` or the page
/// `/v1.2` does not answer.
pub fn cloudfront_template(name: &str) -> Option<String> {
    let plain = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-';
    if name.is_empty() || name.len() > 60 || !name.bytes().all(plain) {
        return None;
    }
    Some(format!(
        r#"{{
  "AWSTemplateFormatVersion": "2010-09-09",
  "Description": "Static site {name}: a private S3 bucket behind CloudFront",
  "Resources": {{
    "Bucket": {{
      "Type": "AWS::S3::Bucket",
      "Properties": {{
        "PublicAccessBlockConfiguration": {{
          "BlockPublicAcls": true,
          "BlockPublicPolicy": true,
          "IgnorePublicAcls": true,
          "RestrictPublicBuckets": true
        }},
        "OwnershipControls": {{ "Rules": [{{ "ObjectOwnership": "BucketOwnerEnforced" }}] }}
      }}
    }},
    "Access": {{
      "Type": "AWS::CloudFront::OriginAccessControl",
      "Properties": {{
        "OriginAccessControlConfig": {{
          "Name": "{name}-oac",
          "OriginAccessControlOriginType": "s3",
          "SigningBehavior": "always",
          "SigningProtocol": "sigv4"
        }}
      }}
    }},
    "PageFile": {{
      "Type": "AWS::CloudFront::Function",
      "Properties": {{
        "Name": "{name}-url",
        "AutoPublish": true,
        "FunctionConfig": {{ "Comment": "The file of a page: /a is /a/index.html", "Runtime": "cloudfront-js-2.0" }},
        "FunctionCode": "{PAGE_FILE}"
      }}
    }},
    "Distribution": {{
      "Type": "AWS::CloudFront::Distribution",
      "Properties": {{
        "DistributionConfig": {{
          "Enabled": true,
          "Comment": "{name}",
          "DefaultRootObject": "index.html",
          "HttpVersion": "http2and3",
          "PriceClass": "PriceClass_100",
          "Origins": [
            {{
              "Id": "site",
              "DomainName": {{ "Fn::GetAtt": ["Bucket", "RegionalDomainName"] }},
              "OriginAccessControlId": {{ "Fn::GetAtt": ["Access", "Id"] }},
              "S3OriginConfig": {{ "OriginAccessIdentity": "" }}
            }}
          ],
          "DefaultCacheBehavior": {{
            "TargetOriginId": "site",
            "ViewerProtocolPolicy": "redirect-to-https",
            "CachePolicyId": "{CACHING_OPTIMIZED}",
            "Compress": true,
            "FunctionAssociations": [
              {{ "EventType": "viewer-request", "FunctionARN": {{ "Fn::GetAtt": ["PageFile", "FunctionARN"] }} }}
            ]
          }}
        }}
      }}
    }},
    "Policy": {{
      "Type": "AWS::S3::BucketPolicy",
      "Properties": {{
        "Bucket": {{ "Ref": "Bucket" }},
        "PolicyDocument": {{
          "Version": "2012-10-17",
          "Statement": [
            {{
              "Effect": "Allow",
              "Principal": {{ "Service": "cloudfront.amazonaws.com" }},
              "Action": "s3:GetObject",
              "Resource": {{ "Fn::Sub": "${{Bucket.Arn}}/*" }},
              "Condition": {{
                "StringEquals": {{
                  "AWS:SourceArn": {{
                    "Fn::Sub": "arn:aws:cloudfront::${{AWS::AccountId}}:distribution/${{Distribution}}"
                  }}
                }}
              }}
            }}
          ]
        }}
      }}
    }}
  }},
  "Outputs": {{
    "BucketName": {{ "Value": {{ "Ref": "Bucket" }} }},
    "DomainName": {{ "Value": {{ "Fn::GetAtt": ["Distribution", "DomainName"] }} }},
    "DistributionId": {{ "Value": {{ "Ref": "Distribution" }} }}
  }}
}}
"#
    ))
}
