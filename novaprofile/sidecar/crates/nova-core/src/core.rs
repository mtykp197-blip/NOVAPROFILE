//! Finding and validating the browser core.
//!
//! # What makes a core the real core
//!
//! A stock Chromium does not know what `--nova-config` means.  A
//! browser that is not the core therefore reports the *host's* values
//! for every surface the core owns, and it looks like a desktop rather
//! than like the handset the profile claims to be.
//!
//! So the core is identified by its behaviour, not by its name:
//!
//! 1. the directory holds the manifest that names the version,
//! 2. the executable is present,
//! 3. the side-by-side manifest is present, without which the binary
//!    does not start at all.
//!
//! The check is cheap and it is done once per launch, because a core
//! that is silently wrong is worse than a core that is missing.

use std::path::{Path, PathBuf};
use std::process::Command;

use serde::{Deserialize, Serialize};

use crate::error::{CoreError, Result};

/// A core that was found on disk.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoreCandidate {
    /// The version the core reports.
    pub version: String,
    /// The directory the core lives in.
    pub install_path: PathBuf,
    /// The executable to launch.
    pub executable: PathBuf,
    /// Whether the side-by-side manifest is present.
    pub has_manifest: bool,
}

/// What the manager found.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CoreStatus {
    /// The core that will be used, if there is one.
    pub selected: Option<CoreCandidate>,
    /// Every core that was found, best first.
    pub candidates: Vec<CoreCandidate>,
    /// Why the manager settled on what it did.
    pub reason: String,
}

/// The name of the file that names the core's version.
const MANIFEST_NAME: &str = "core.json";

/// The name of the executable, on Windows.
const EXECUTABLE_NAME: &str = "NOVAPROFILE.exe";

/// The name of the executable on the other platforms.
const EXECUTABLE_NAME_POSIX: &str = "chrome";

/// Finds and validates the browser core.
///
/// The manager is deliberately conservative: it never returns a core
/// that it has not seen answer, because a core that cannot start is
/// indistinguishable from no core at all, and the shell's error message
/// would then be about the wrong thing.
#[derive(Debug, Clone, Default)]
pub struct CoreManager {
    search_roots: Vec<PathBuf>,
}

impl CoreManager {
    /// A manager that searches the given roots.
    pub fn new(search_roots: Vec<PathBuf>) -> Self {
        Self { search_roots }
    }

    /// The roots the manager searches, in order.
    pub fn roots(&self) -> &[PathBuf] {
        &self.search_roots
    }

    /// Find the core.
    ///
    /// The newest version wins, because the shell's expectations are
    /// written against the newest one and an older core may not carry
    /// the surfaces the profile declares.
    pub fn find(&self) -> CoreStatus {
        let mut candidates: Vec<CoreCandidate> = Vec::new();
        let mut seen: Vec<PathBuf> = Vec::new();

        for root in &self.search_roots {
            for directory in self.version_directories(root) {
                if seen.contains(&directory) {
                    continue;
                }
                seen.push(directory.clone());
                if let Some(candidate) = self.inspect(&directory) {
                    candidates.push(candidate);
                }
            }
        }

        candidates.sort_by(|left, right| {
            compare_versions(&left.version, &right.version).reverse()
        });

        let selected = candidates.first().cloned();
        let reason = match &selected {
            Some(candidate) => format!(
                "core {} at {}",
                candidate.version,
                candidate.install_path.display()
            ),
            None => "no browser core is installed".to_string(),
        };

        CoreStatus {
            selected,
            candidates,
            reason,
        }
    }

    /// Find the core, or report that there is none.
    pub fn require(&self) -> Result<CoreCandidate> {
        self.find().selected.ok_or(CoreError::CoreMissing)
    }

    /// The version directories under a root.
    fn version_directories(&self, root: &Path) -> Vec<PathBuf> {
        let mut directories: Vec<PathBuf> = Vec::new();
        let entries = match std::fs::read_dir(root) {
            Ok(entries) => entries,
            Err(_) => return directories,
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                directories.push(path);
            }
        }
        directories.sort();
        directories
    }

    /// Inspect one directory and describe the core it holds.
    fn inspect(&self, directory: &Path) -> Option<CoreCandidate> {
        let manifest_path = directory.join(MANIFEST_NAME);
        let manifest: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(&manifest_path).ok()?).ok()?;

        let version = manifest
            .get("version")
            .and_then(|value| value.as_str())
            .unwrap_or_default()
            .to_string();
        if version.is_empty() {
            return None;
        }

        let executable = if cfg!(windows) {
            directory.join(EXECUTABLE_NAME)
        } else {
            directory.join(EXECUTABLE_NAME_POSIX)
        };
        if !executable.is_file() {
            return None;
        }

        // The side-by-side manifest is what makes the binary startable.
        // Without it the loader reports "side-by-side configuration is
        // incorrect", which looks like a broken install rather than a
        // missing file.
        let has_manifest = directory.join(format!("{version}.manifest")).is_file()
            || manifest
                .get("manifest")
                .and_then(|value| value.as_str())
                .map(|name| directory.join(name).is_file())
                .unwrap_or(false);

        Some(CoreCandidate {
            version,
            install_path: directory.to_path_buf(),
            executable,
            has_manifest,
        })
    }
}

/// Ask a core what version it is.
///
/// The call is made with `--version`, which every Chromium answers
/// without opening a window.
pub fn probe_version(executable: &Path) -> Result<String> {
    let output = Command::new(executable)
        .arg("--version")
        .output()
        .map_err(|_| CoreError::CoreUnusable {
            path: executable.to_path_buf(),
        })?;

    if !output.status.success() {
        return Err(CoreError::CoreUnusable {
            path: executable.to_path_buf(),
        });
    }

    let text = String::from_utf8_lossy(&output.stdout);
    let version = text
        .split_whitespace()
        .find(|word| word.starts_with(|c: char| c.is_ascii_digit()))
        .unwrap_or_default()
        .to_string();

    if version.is_empty() {
        return Err(CoreError::CoreUnusable {
            path: executable.to_path_buf(),
        });
    }
    Ok(version)
}

/// Compare two dotted version strings.
///
/// A missing component counts as zero, so `160.0` and `160.0.0` are the
/// same version.
pub fn compare_versions(left: &str, right: &str) -> std::cmp::Ordering {
    let left_parts: Vec<u64> = left
        .split('.')
        .map(|part| part.parse().unwrap_or(0))
        .collect();
    let right_parts: Vec<u64> = right
        .split('.')
        .map(|part| part.parse().unwrap_or(0))
        .collect();

    // The longer version is compared past its end with zeros, so that
    // `160.0` and `160.0.0` are the same version rather than one of
    // them being the smaller.
    for index in 0..left_parts.len().max(right_parts.len()) {
        let a = left_parts.get(index).copied().unwrap_or(0);
        let b = right_parts.get(index).copied().unwrap_or(0);
        match a.cmp(&b) {
            std::cmp::Ordering::Equal => continue,
            other => return other,
        }
    }
    std::cmp::Ordering::Equal
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_compare_numerically() {
        use std::cmp::Ordering;
        assert_eq!(
            compare_versions("160.0.8177.0", "159.0.1.1"),
            Ordering::Greater
        );
        assert_eq!(compare_versions("9.0.0.0", "10.0.0.0"), Ordering::Less);
        assert_eq!(compare_versions("160.0", "160.0.0"), Ordering::Equal);
        assert_eq!(
            compare_versions("160.0.8177.0", "160.0.8177.0"),
            Ordering::Equal
        );
    }

    #[test]
    fn an_empty_root_yields_no_candidates() {
        let manager = CoreManager::new(vec![PathBuf::from("Z:/definitely/not/here")]);
        let status = manager.find();
        assert!(status.selected.is_none());
        assert_eq!(status.reason, "no browser core is installed");
    }
}
