// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `deploy HOST NAME IMAGE`: writes the deploy file for HOST (`fly`,
//! `cloud-run`, `container-apps`, `kubernetes`, `ecs`, `oci-container`,
//! `iac-gcp`, `iac-aws`, `iac-azure` or `iac-oci`) to standard output.
//! `deploy cloud-scheduler NAME PROJECT CRON URL [SERVICE_ACCOUNT]`: writes a
//! Google Cloud Scheduler v1 Job JSON to standard output; with a service
//! account the job calls with its identity token.
//! `deploy eventbridge NAME CRON TARGET_ARN ROLE_ARN` and `deploy cloudfront
//! NAME`: the input of EventBridge Scheduler and the CloudFormation template of
//! a static site.
//! `ecs`, `iac-aws` and `kubernetes` take a fourth argument, a directory that
//! the app writes to: an empty volume is mounted there.

use std::io::Write;
use deploy::{cloud_run, container_apps, ecs, eventbridge, fly, iac, kubernetes, oci_container, schedule, static_site};
use deploy::{App, EventBridgeSchedule, Schedule};

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = deploy::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "deploy: {error}");
        std::process::exit(1);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let [host, name, project, cron, url, account @ ..] = args.as_slice()
        && host == "cloud-scheduler"
        && account.len() <= 1
    {
        let job = Schedule::new(name, project, cron, url).and_then(|job| match account.first() {
            Some(account) => job.oidc(account),
            None => Ok(job),
        });
        let job = match job {
            Ok(job) => job,
            Err(e) => {
                let _ = writeln!(std::io::stderr(), "deploy: {e:?}");
                std::process::exit(2);
            }
        };
        answer(schedule::cloud_scheduler_json(&job));
        return;
    }
    if let [host, name, cron, target, role] = args.as_slice()
        && host == "eventbridge"
    {
        match EventBridgeSchedule::new(name, cron, target, role) {
            Ok(s) => answer(eventbridge::schedule_json(&s)),
            Err(e) => {
                let _ = writeln!(std::io::stderr(), "deploy: {e:?}");
                std::process::exit(2);
            }
        }
        return;
    }
    if let [host, name] = args.as_slice()
        && host == "cloudfront"
    {
        let Some(template) = static_site::cloudfront_template(name) else {
            let _ = writeln!(std::io::stderr(), "deploy: the name of a site is 1 to 60 of a-z, 0-9 and -");
            std::process::exit(2);
        };
        answer(template.to_string());
        return;
    }
    let (host, name, image, data) = match args.as_slice() {
        [host, name, image] => (host, name, image, None),
        [host, name, image, data] if matches!(host.as_str(), "ecs" | "iac-aws" | "kubernetes") => {
            (host, name, image, Some(data))
        }
        _ => {
            let _ = writeln!(std::io::stderr(), "usage: deploy fly|cloud-run|container-apps|kubernetes|ecs|oci-container|iac-gcp|iac-aws|iac-azure|iac-oci NAME IMAGE");
            let _ = writeln!(std::io::stderr(), "       deploy cloud-scheduler NAME PROJECT CRON URL [SERVICE_ACCOUNT]");
            let _ = writeln!(std::io::stderr(), "       deploy eventbridge NAME CRON TARGET_ARN ROLE_ARN");
            let _ = writeln!(std::io::stderr(), "       deploy cloudfront NAME");
            let _ = writeln!(std::io::stderr(), "       deploy ecs|iac-aws|kubernetes NAME IMAGE DATA_DIR");
            std::process::exit(2);
        }
    };
    let app = match App::new(name, image) {
        Ok(app) => app,
        Err(e) => {
            let _ = writeln!(std::io::stderr(), "deploy: {e:?}");
            std::process::exit(2);
        }
    };
    let app = match data.map(|dir| app.clone().data(dir)) {
        None => app,
        Some(Ok(app)) => app,
        Some(Err(e)) => {
            let _ = writeln!(std::io::stderr(), "deploy: {e:?}");
            std::process::exit(2);
        }
    };
    let text = match host.as_str() {
        // The defaults are within what Azure and Fargate give.
        "container-apps" => container_apps::app_yaml(&app).expect("the default app fits"),
        "ecs" => ecs::task_definition_json(&app).expect("the default app fits"),
        "oci-container" => oci_container::instance_json(&app),
        "iac-gcp" => iac::gcp_hcl(&app),
        "iac-aws" => iac::aws_hcl(&app).expect("the default app fits"),
        "iac-azure" => iac::azure_hcl(&app).expect("the default app fits"),
        "iac-oci" => iac::oci_hcl(&app),
        "fly" => fly::fly_toml(&app),
        "cloud-run" => cloud_run::service_yaml(&app),
        "kubernetes" => kubernetes::manifest_yaml(&app),
        _ => {
            let _ = writeln!(std::io::stderr(), "deploy: unknown host {host}");
            std::process::exit(2);
        }
    };
    answer(text.to_string());
}
