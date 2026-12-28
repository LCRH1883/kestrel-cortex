//! The environment every `manage.py` command of this app runs in.

use super::processes::{background_command, default_utf8_locale};
use super::RuntimeSupervisor;
use crate::config::DesktopSecrets;
use crate::plain_path;
use std::path::PathBuf;
use std::process::Command;

impl RuntimeSupervisor {
    pub(super) fn django_command(&self, secrets: &DesktopSecrets) -> Command {
        let mut cmd = background_command(&self.config.python_bin);
        let mut py_paths = vec![self.config.backend_dir.clone()];
        let bundled_core = self.config.backend_dir.join("core");
        let bundled_legal = self.config.backend_dir.join("modules").join("legal");
        if bundled_core.is_dir() {
            py_paths.push(bundled_core);
        } else if let Some(repo_root) = self.config.backend_dir.ancestors().nth(3) {
            let repo_core = repo_root.join("core");
            if repo_core.is_dir() {
                py_paths.push(repo_core);
            }
        }
        if bundled_legal.is_dir() {
            py_paths.push(bundled_legal);
        } else if let Some(repo_root) = self.config.backend_dir.ancestors().nth(3) {
            let repo_legal = repo_root.join("modules").join("legal");
            if repo_legal.is_dir() {
                py_paths.push(repo_legal);
            }
        }
        if let Ok(joined) = std::env::join_paths(&py_paths) {
            cmd.env("PYTHONPATH", joined);
        }
        let mut path_entries: Vec<PathBuf> = Vec::new();
        if let Some(tools_dir) = &self.config.tools_dir {
            let tools_bin = tools_dir.join("bin");
            if tools_bin.is_dir() {
                path_entries.push(tools_bin);
            } else if tools_dir.is_dir() {
                path_entries.push(tools_dir.clone());
            }
        }
        if let Some(py_bin) = self.config.python_bin.parent() {
            if py_bin.is_dir() {
                path_entries.push(py_bin.to_path_buf());
            }
        }
        if let Some(pg_bin) = &self.config.pg_bin_dir {
            path_entries.push(pg_bin.clone());
        }
        if !path_entries.is_empty() {
            if let Some(existing) = std::env::var_os("PATH") {
                path_entries.extend(std::env::split_paths(&existing));
            }
            if let Ok(joined_path) = std::env::join_paths(&path_entries) {
                cmd.env("PATH", joined_path);
            }
        }
        let locale = default_utf8_locale();
        cmd.current_dir(&self.config.backend_dir)
            .env("LC_ALL", locale)
            .env("LANG", locale)
            .env("DJANGO_SETTINGS_MODULE", "config.settings")
            .env("CASEORG_VERSION", env!("CARGO_PKG_VERSION"))
            .env("GIT_COMMIT", option_env!("GIT_COMMIT").unwrap_or("unknown"))
            .env("CASEORG_MODE", "desktop")
            .env("CASEORG_EDITION", "desktop")
            .env("CASEORG_PARENT_PID", std::process::id().to_string())
            .env_remove("CASEORG_NETWORK_SHARE") // Only `share.rs` sets it.
            .env("DATA_DIR", &self.config.data_dir)
            .env("DJANGO_SECRET_KEY", &secrets.django_secret_key)
            .env("POSTGRES_DB", &self.config.postgres_db)
            .env("POSTGRES_USER", &self.config.postgres_user)
            .env("POSTGRES_PASSWORD", &secrets.postgres_password)
            .env("POSTGRES_HOST", &self.config.postgres_host)
            .env("POSTGRES_PORT", self.config.postgres_port.to_string())
            // Python and the backend live inside the sealed application bundle.
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .env("PYTHONUNBUFFERED", "1");
        if cfg!(windows) {
            // Windows would otherwise read and write text in the computer's older local encoding.
            cmd.env("PYTHONUTF8", "1");
            // The text-reading programs are handed files in here, and this is in the user's folder too.
            let temporary = plain_path::plain(&std::env::temp_dir());
            cmd.env("TEMP", &temporary).env("TMP", temporary);
        }
        match &self.config.key_store_helper {
            Some(helper) => cmd.env("CASEORG_KEY_STORE_HELPER", helper),
            None => cmd.env_remove("CASEORG_KEY_STORE_HELPER"),
        };
        if let Some(web_dist) = &self.config.web_dist_dir {
            cmd.env("CASEORG_WEB_DIST_DIR", web_dist);
        }
        if let Some(tools_dir) = &self.config.tools_dir {
            cmd.env("CASEORG_TOOLS_DIR", tools_dir);
            let tessdata = tools_dir.join("share").join("tessdata");
            if tessdata.is_dir() {
                cmd.env("TESSDATA_PREFIX", tessdata);
            }
            let gs_share = tools_dir.join("share").join("ghostscript");
            if gs_share.is_dir() {
                let gs_paths = [
                    gs_share.join("Resource").join("Init"),
                    gs_share.join("lib"),
                    gs_share.join("fonts"),
                ];
                if let Ok(joined_gs) = std::env::join_paths(gs_paths.iter().filter(|p| p.is_dir())) {
                    cmd.env("GS_LIB", joined_gs);
                }
            }
        }
        cmd
    }
}
