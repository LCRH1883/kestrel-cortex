use crate::config::ensure_private_dir;
use serde::Serialize;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};
use zip::write::SimpleFileOptions;
use zip::ZipWriter;

const MAX_LOG_BYTES: usize = 5 * 1024 * 1024;

#[derive(Debug, Clone, Serialize)]
pub struct SupportBundleResult {
    pub path: String,
    pub files: Vec<String>,
}

#[derive(Debug, Serialize)]
struct SystemSnapshot<'a> {
    product: &'a str,
    version: &'a str,
    os: &'a str,
    arch: &'a str,
    created_at_utc: String,
}

/// Strictly allowlist plain log files under `DATA_DIR/logs/`.
/// Never includes evidence, vault files, database dumps, `.env`, or `desktop-secrets.json`.
pub fn is_safe_log_entry(path: &Path) -> bool {
    let meta = match fs::symlink_metadata(path) {
        Ok(m) => m,
        Err(_) => return false,
    };
    if !meta.is_file() || meta.file_type().is_symlink() {
        return false;
    }
    let name = match path.file_name().and_then(|n| n.to_str()) {
        Some(n) => n.to_ascii_lowercase(),
        None => return false,
    };
    if name.starts_with('.')
        || name.contains("secret")
        || name.contains("env")
        || name.ends_with(".dump")
        || name.ends_with(".zip")
        || name.ends_with(".tar")
        || name.ends_with(".gz")
        || name.ends_with(".pdf")
        || name.ends_with(".docx")
    {
        return false;
    }
    name.ends_with(".log") || name.ends_with(".txt")
}

/// Create `DATA_DIR/logs/support-bundle-<stamp>.zip` containing only:
/// - OS/app version metadata (`system.json`),
/// - `/api/meta` snapshot if the local server is reachable (`api-meta.json`),
/// - safe `.log`/`.txt` files from `DATA_DIR/logs/`.
pub fn build_support_bundle(
    data_dir: &Path,
    app_version: &str,
    server_url: Option<&str>,
) -> Result<SupportBundleResult, String> {
    let logs_dir = data_dir.join("logs");
    ensure_private_dir(&logs_dir)?;

    let stamp = chrono::Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
    let zip_path: PathBuf = logs_dir.join(format!("support-bundle-{stamp}.zip"));
    let file = File::create(&zip_path)
        .map_err(|e| format!("Failed to create support bundle {}: {e}", zip_path.display()))?;

    let mut zip = ZipWriter::new(file);
    let options = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    let mut included = Vec::new();

    // 1. OS & app version snapshot
    let sys = SystemSnapshot {
        product: "Cortex Case",
        version: app_version,
        os: std::env::consts::OS,
        arch: std::env::consts::ARCH,
        created_at_utc: chrono::Utc::now().to_rfc3339(),
    };
    let sys_json = serde_json::to_string_pretty(&sys)
        .map_err(|e| format!("Failed to serialize system snapshot: {e}"))?;
    zip.start_file("system.json", options)
        .map_err(|e| format!("Zip error: {e}"))?;
    zip.write_all(sys_json.as_bytes())
        .map_err(|e| format!("Zip write error: {e}"))?;
    included.push("system.json".into());

    // 2. /api/meta snapshot (if reachable on loopback)
    if let Some(base) = server_url {
        let meta_url = format!("{}/api/meta", base.trim_end_matches('/'));
        if let Ok(mut resp) = ureq::get(&meta_url).call() {
            if let Ok(body) = resp.body_mut().read_to_string() {
                zip.start_file("api-meta.json", options)
                    .map_err(|e| format!("Zip error: {e}"))?;
                zip.write_all(body.as_bytes())
                    .map_err(|e| format!("Zip write error: {e}"))?;
                included.push("api-meta.json".into());
            }
        }
    }

    // 3. Safe log files from DATA_DIR/logs/ only (never vault, db, backups, or secrets)
    if let Ok(entries) = fs::read_dir(&logs_dir) {
        let mut paths: Vec<PathBuf> = entries
            .filter_map(|e| e.ok().map(|ent| ent.path()))
            .filter(|p| is_safe_log_entry(p))
            .collect();
        paths.sort();

        for log_path in paths {
            let name = match log_path.file_name().and_then(|n| n.to_str()) {
                Some(n) => n,
                None => continue,
            };
            let raw = match fs::read(&log_path) {
                Ok(b) => b,
                Err(_) => continue,
            };
            let slice = if raw.len() > MAX_LOG_BYTES {
                &raw[raw.len() - MAX_LOG_BYTES..]
            } else {
                &raw[..]
            };
            let entry_name = format!("logs/{name}");
            zip.start_file(&entry_name, options)
                .map_err(|e| format!("Zip error: {e}"))?;
            zip.write_all(slice)
                .map_err(|e| format!("Zip write error: {e}"))?;
            included.push(entry_name);
        }
    }

    zip.finish().map_err(|e| format!("Failed to finalize zip: {e}"))?;

    Ok(SupportBundleResult {
        path: zip_path.to_string_lossy().to_string(),
        files: included,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;
    use tempfile::tempdir;
    use zip::ZipArchive;

    #[test]
    fn support_bundle_includes_only_logs_and_excludes_secrets_vault_and_dumps() {
        let tmp = tempdir().unwrap();
        let logs = tmp.path().join("logs");
        let vault = tmp.path().join("vault");
        let db = tmp.path().join("db");
        fs::create_dir_all(&logs).unwrap();
        fs::create_dir_all(&vault).unwrap();
        fs::create_dir_all(&db).unwrap();

        // Safe log files
        fs::write(logs.join("desktop.log"), b"startup ok\n").unwrap();
        fs::write(logs.join("django.log"), b"ready\n").unwrap();

        // Sensitive files that MUST NEVER be bundled
        fs::write(tmp.path().join("desktop-secrets.json"), b"{\"django_secret_key\":\"topsecret\"}").unwrap();
        fs::write(tmp.path().join(".env"), b"POSTGRES_PASSWORD=secret").unwrap();
        fs::write(logs.join(".env"), b"LEAK=1").unwrap();
        fs::write(logs.join("desktop-secrets.log"), b"SECRET=1").unwrap();
        fs::write(logs.join("backup.dump"), b"PGDMP").unwrap();
        fs::write(logs.join("evidence.pdf"), b"%PDF-1.7").unwrap();
        fs::write(vault.join("blob-1234"), b"privileged evidence").unwrap();
        fs::write(db.join("PG_VERSION"), b"17").unwrap();

        let res = build_support_bundle(tmp.path(), "0.9.0", None).unwrap();
        assert!(Path::new(&res.path).is_file());

        let archive_file = File::open(&res.path).unwrap();
        let mut archive = ZipArchive::new(archive_file).unwrap();
        let mut names = Vec::new();
        for i in 0..archive.len() {
            names.push(archive.by_index(i).unwrap().name().unwrap().into_owned());
        }
        let mut log = archive.by_name("logs/desktop.log").unwrap();
        assert_eq!(log.compression(), zip::CompressionMethod::Deflated);
        let mut text = String::new();
        log.read_to_string(&mut text).unwrap();
        assert_eq!(text, "startup ok\n");
        names.sort();

        assert_eq!(names, vec!["logs/desktop.log", "logs/django.log", "system.json"]);
    }
}
