use cortex_case_lib::config::DesktopConfig;
use std::collections::HashMap;
use std::net::TcpListener;
use std::path::Path;
use std::time::Duration;

pub fn get(url: &str) -> (u16, String) {
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .http_status_as_error(false)
        .timeout_global(Some(Duration::from_secs(20)))
        .build()
        .into();
    match agent.get(url).call() {
        Ok(mut r) => {
            let status = r.status().as_u16();
            (status, r.body_mut().read_to_string().unwrap_or_default())
        }
        Err(e) => (0, e.to_string()),
    }
}

pub fn available_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port()
}

pub fn bundle_config(app: &Path, data: &Path, port: u16) -> DesktopConfig {
    let res = app
        .join("Contents/Resources")
        .canonicalize()
        .expect("app bundle resources");
    let env = HashMap::from([
        ("CASEORG_DATA_DIR".into(), data.to_str().unwrap().into()),
        ("POSTGRES_PORT".into(), port.to_string()),
    ]);
    let cfg = DesktopConfig::from_env_map(&env, Some(&res));
    // Reject developer fallbacks before the supervisor can run anything from a checkout or PATH.
    for file in [
        cfg.backend_dir.join("manage.py"),
        cfg.backend_dir.join("core/caseorg_core"),
        cfg.backend_dir.join("modules/legal/caseorg_legal"),
        cfg.python_bin.clone(),
        cfg.pg_bin_dir
            .as_ref()
            .expect("bundled PostgreSQL")
            .join("postgres"),
        cfg.tools_dir.clone().expect("bundled tools"),
        cfg.web_dist_dir
            .as_ref()
            .expect("bundled web app")
            .join("index.html"),
    ] {
        assert!(
            file.canonicalize().is_ok_and(|path| path.starts_with(&res)),
            "missing or external resource: {}",
            file.display()
        );
    }
    cfg
}
