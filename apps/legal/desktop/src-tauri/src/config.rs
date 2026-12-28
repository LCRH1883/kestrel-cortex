use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

pub const PRODUCT_DIR_NAME: &str = "Cortex Case";
/// The Windows installer puts the program itself in `%LOCALAPPDATA%/Cortex Case`.
pub const WINDOWS_DIR_NAME: &str = "Cortex Case Data";
pub const LINUX_DIR_NAME: &str = "cortex-case";
pub const SECRETS_FILENAME: &str = "desktop-secrets.json";
pub const RELEASES_URL: &str = "https://github.com/lcrh1883/kestrel-cortex/releases";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct DesktopSecrets {
    pub django_secret_key: String,
    pub postgres_password: String,
}

#[derive(Debug, Clone)]
pub struct DesktopConfig {
    pub data_dir: PathBuf,
    pub dev_url: Option<String>,
    pub python_bin: PathBuf,
    pub backend_dir: PathBuf,
    pub web_dist_dir: Option<PathBuf>,
    pub pg_bin_dir: Option<PathBuf>,
    pub tools_dir: Option<PathBuf>,
    pub postgres_db: String,
    pub postgres_user: String,
    pub postgres_host: String,
    pub postgres_port: u16,
    /// The program that keeps AI provider keys in this computer's password store: this app itself. Set only by the
    /// running app.
    pub key_store_helper: Option<PathBuf>,
}

impl DesktopConfig {
    // The synthetic QA bundle must ignore production database and dev URL overrides.
    pub fn synthetic(resource_dir: Option<&Path>) -> std::io::Result<Self> {
        let base = dirs::data_dir().ok_or_else(|| std::io::Error::other("Missing user data directory"))?;
        let mut cfg = Self::from_env_map(&HashMap::new(), resource_dir);
        cfg.data_dir = base.join("Cortex Case Synthetic 1797839314");
        cfg.postgres_db = "test_cc1797839314".into();
        cfg.postgres_user = "synthetic1797839314".into();
        cfg.postgres_port = 59281;
        Ok(cfg)
    }

    pub fn from_env(resource_dir: Option<&Path>) -> Self {
        let env_map: HashMap<String, String> = std::env::vars().collect();
        Self::from_env_map(&env_map, resource_dir)
    }

    pub fn from_env_map(env: &HashMap<String, String>, resource_dir: Option<&Path>) -> Self {
        let data_dir = resolve_data_dir(env.get("CASEORG_DATA_DIR").map(|s| s.as_str()));
        let dev_url = env
            .get("CASEORG_DESKTOP_DEV_URL")
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty());

        let python_bin = env_path(env, "CASEORG_DESKTOP_PYTHON")
            .or_else(|| bundled_python(resource_dir))
            .unwrap_or_else(|| PathBuf::from(default_python_name()));

        let backend_dir = env_path(env, "CASEORG_DESKTOP_BACKEND")
            .or_else(|| bundled_dir(resource_dir, "backend"))
            .unwrap_or_else(|| PathBuf::from("apps/legal/backend"));

        let web_dist_dir = env_path(env, "CASEORG_WEB_DIST_DIR")
            .or_else(|| bundled_dir(resource_dir, "web-dist"));

        let pg_bin_dir = env_path(env, "CASEORG_DESKTOP_PG_BIN")
            .or_else(|| bundled_dir(resource_dir, "postgres").and_then(|p| bundled_pg_bin(&p)));

        let tools_dir = env_path(env, "CASEORG_TOOLS_DIR")
            .or_else(|| bundled_dir(resource_dir, "tools"));

        let postgres_db = env_nonempty(env, "POSTGRES_DB").unwrap_or_else(|| "caseorg_legal".into());
        let postgres_user = env_nonempty(env, "POSTGRES_USER").unwrap_or_else(|| "caseorg".into());
        let postgres_host = env_nonempty(env, "POSTGRES_HOST").unwrap_or_else(|| "127.0.0.1".into());
        let postgres_port = env_nonempty(env, "POSTGRES_PORT")
            .and_then(|v| v.parse::<u16>().ok())
            .unwrap_or(54329);

        Self {
            data_dir,
            dev_url,
            python_bin,
            backend_dir,
            web_dist_dir,
            pg_bin_dir,
            tools_dir,
            postgres_db,
            postgres_user,
            postgres_host,
            postgres_port,
            key_store_helper: None,
        }
    }

    pub fn logs_dir(&self) -> PathBuf {
        self.data_dir.join("logs")
    }

    pub fn db_dir(&self) -> PathBuf {
        self.data_dir.join("db")
    }

    pub fn is_dev_override(&self) -> bool {
        self.dev_url.is_some()
    }
}

fn env_nonempty(env: &HashMap<String, String>, key: &str) -> Option<String> {
    env.get(key)
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

fn env_path(env: &HashMap<String, String>, key: &str) -> Option<PathBuf> {
    env_nonempty(env, key).map(PathBuf::from)
}

fn default_python_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "python.exe"
    } else {
        "python3"
    }
}

fn bundled_dir(resource_dir: Option<&Path>, name: &str) -> Option<PathBuf> {
    let dir = resource_dir?;
    let direct = dir.join(name);
    if direct.is_dir() {
        return Some(direct);
    }
    let nested = dir.join("resources").join(name);
    nested.is_dir().then_some(nested)
}

fn bundled_python(resource_dir: Option<&Path>) -> Option<PathBuf> {
    let py_dir = bundled_dir(resource_dir, "python")?;
    let candidate = if cfg!(target_os = "windows") {
        py_dir.join("python.exe")
    } else {
        py_dir.join("bin").join("python3")
    };
    candidate.is_file().then_some(candidate)
}

/// The database programs: `bin`, or on Linux the folder layout PostgreSQL was built with. It finds its own data
/// files relative to the program, and only from that layout.
fn bundled_pg_bin(postgres: &Path) -> Option<PathBuf> {
    ["bin", "lib/postgresql/16/bin"].iter().map(|rel| postgres.join(rel)).find(|p| p.is_dir())
}

/// Resolve the OS-native data directory, overridable via `CASEORG_DATA_DIR`.
/// - macOS:   `~/Library/Application Support/Cortex Case`
/// - Windows: `%LOCALAPPDATA%/Cortex Case Data` (company networks copy `%APPDATA%` between computers at sign-out,
///   which would damage a database and fill the network with evidence files)
/// - Linux:   `~/.local/share/cortex-case`
pub fn resolve_data_dir(override_dir: Option<&str>) -> PathBuf {
    if let Some(raw) = override_dir {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }

    // The same folder as data_dir() except on Windows.
    if let Some(base) = dirs::data_local_dir() {
        let leaf = if cfg!(target_os = "linux") {
            LINUX_DIR_NAME
        } else if cfg!(target_os = "windows") {
            WINDOWS_DIR_NAME
        } else {
            PRODUCT_DIR_NAME
        };
        return base.join(leaf);
    }

    PathBuf::from(".").join(LINUX_DIR_NAME)
}

/// Generate a URL-safe random token of `num_bytes` hex-encoded (2 * num_bytes chars).
pub fn random_hex_token(num_bytes: usize) -> Result<String, String> {
    let mut buf = vec![0u8; num_bytes];
    getrandom::fill(&mut buf).map_err(|e| format!("Failed to generate random bytes: {e}"))?;
    let mut out = String::with_capacity(num_bytes * 2);
    for b in buf {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    Ok(out)
}

/// Load existing `desktop-secrets.json`, or create it once with `0600` permissions on Unix.
/// Never overwrites an existing secrets file.
pub fn load_or_create_secrets(data_dir: &Path) -> Result<DesktopSecrets, String> {
    ensure_private_dir(data_dir)?;
    let path = data_dir.join(SECRETS_FILENAME);

    if path.exists() {
        let raw = fs::read_to_string(&path)
            .map_err(|e| format!("Failed to read {}: {e}", path.display()))?;
        let parsed: DesktopSecrets = serde_json::from_str(&raw)
            .map_err(|e| format!("Invalid JSON in {}: {e}", path.display()))?;
        if parsed.django_secret_key.trim().is_empty() || parsed.postgres_password.trim().is_empty() {
            return Err(format!("Incomplete secrets in {}", path.display()));
        }
        return Ok(parsed);
    }

    let secrets = DesktopSecrets {
        django_secret_key: random_hex_token(32)?,
        postgres_password: random_hex_token(24)?,
    };
    let body = serde_json::to_string_pretty(&secrets)
        .map_err(|e| format!("Failed to serialize secrets: {e}"))?;

    write_private_file(&path, body.as_bytes())?;
    Ok(secrets)
}

pub fn ensure_private_dir(dir: &Path) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| format!("Failed to create {}: {e}", dir.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(dir, fs::Permissions::from_mode(0o700))
            .map_err(|e| format!("Failed to set 0700 on {}: {e}", dir.display()))?;
    }
    Ok(())
}

fn write_private_file(path: &Path, bytes: &[u8]) -> Result<(), String> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        let mut f = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(path)
            .map_err(|e| format!("Failed to create {}: {e}", path.display()))?;
        f.write_all(bytes)
            .map_err(|e| format!("Failed to write {}: {e}", path.display()))?;
        f.sync_all()
            .map_err(|e| format!("Failed to sync {}: {e}", path.display()))?;
    }
    #[cfg(not(unix))]
    {
        let mut f = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)
            .map_err(|e| format!("Failed to create {}: {e}", path.display()))?;
        f.write_all(bytes)
            .map_err(|e| format!("Failed to write {}: {e}", path.display()))?;
        f.sync_all()
            .map_err(|e| format!("Failed to sync {}: {e}", path.display()))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn synthetic_bundle_has_an_independent_database_and_profile() {
        let cfg = DesktopConfig::synthetic(None).unwrap();
        let normal = DesktopConfig::from_env_map(&HashMap::new(), None);
        assert_ne!(cfg.data_dir, normal.data_dir);
        assert_ne!(cfg.postgres_port, normal.postgres_port);
        assert_ne!(cfg.postgres_db, normal.postgres_db);
        assert_ne!(cfg.postgres_user, normal.postgres_user);
        assert!(cfg.dev_url.is_none());
    }

    #[test]
    fn resolve_data_dir_honors_override() {
        let p = resolve_data_dir(Some("/tmp/custom-cortex-data"));
        assert_eq!(p, PathBuf::from("/tmp/custom-cortex-data"));
    }

    #[test]
    fn resolve_data_dir_uses_os_default_when_blank() {
        let p = resolve_data_dir(Some("   "));
        let leaf = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
        if cfg!(target_os = "linux") {
            assert_eq!(leaf, LINUX_DIR_NAME);
        } else if cfg!(target_os = "windows") {
            assert_eq!(leaf, WINDOWS_DIR_NAME);
        } else {
            assert_eq!(leaf, PRODUCT_DIR_NAME);
        }
    }

    #[test]
    fn load_or_create_secrets_persists_once_with_0600() {
        let tmp = tempdir().unwrap();
        let first = load_or_create_secrets(tmp.path()).unwrap();
        assert_eq!(first.django_secret_key.len(), 64);
        assert_eq!(first.postgres_password.len(), 48);

        // Must never overwrite existing secrets
        let second = load_or_create_secrets(tmp.path()).unwrap();
        assert_eq!(first, second);

        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let meta = fs::metadata(tmp.path().join(SECRETS_FILENAME)).unwrap();
            assert_eq!(meta.permissions().mode() & 0o777, 0o600);
        }
    }

    #[test]
    fn config_reads_dev_url_and_overrides() {
        let mut env = HashMap::new();
        env.insert("CASEORG_DATA_DIR".into(), "/tmp/caseorg-test".into());
        env.insert("CASEORG_DESKTOP_DEV_URL".into(), "http://127.0.0.1:5173".into());
        env.insert("CASEORG_DESKTOP_PYTHON".into(), "/usr/local/bin/python3".into());
        env.insert("CASEORG_WEB_DIST_DIR".into(), "/tmp/web-dist".into());
        env.insert("CASEORG_DESKTOP_PG_BIN".into(), "/opt/pg/bin".into());
        env.insert("CASEORG_TOOLS_DIR".into(), "/tmp/tools".into());

        let cfg = DesktopConfig::from_env_map(&env, None);
        assert_eq!(cfg.data_dir, PathBuf::from("/tmp/caseorg-test"));
        assert_eq!(cfg.dev_url.as_deref(), Some("http://127.0.0.1:5173"));
        assert!(cfg.is_dev_override());
        assert_eq!(cfg.python_bin, PathBuf::from("/usr/local/bin/python3"));
        assert_eq!(cfg.web_dist_dir, Some(PathBuf::from("/tmp/web-dist")));
        assert_eq!(cfg.pg_bin_dir, Some(PathBuf::from("/opt/pg/bin")));
        assert_eq!(cfg.tools_dir, Some(PathBuf::from("/tmp/tools")));
    }
}
