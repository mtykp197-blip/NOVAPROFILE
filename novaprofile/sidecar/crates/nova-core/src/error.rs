//! Errors the core library can raise.

use std::path::PathBuf;

/// The result of a core operation.
pub type Result<T> = std::result::Result<T, CoreError>;

/// Everything that can go wrong in the core library.
#[derive(Debug, thiserror::Error)]
pub enum CoreError {
    /// No browser core could be found.
    #[error("no browser core is installed")]
    CoreMissing,

    /// The core was found but it does not answer.
    #[error("the core at {path} did not report a version")]
    CoreUnusable {
        /// Where the core was found.
        path: PathBuf,
    },

    /// A profile document could not be read.
    #[error("the profile document could not be parsed: {reason}")]
    BadDocument {
        /// What went wrong.
        reason: String,
    },

    /// The profile could not be made unique.
    #[error("the profile collides on the {group} group with profile {other}")]
    Collision {
        /// The group the collision is on.
        group: String,
        /// The profile that already holds the signature.
        other: String,
    },
}
