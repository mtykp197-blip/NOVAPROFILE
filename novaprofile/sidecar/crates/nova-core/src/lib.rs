//! The NOVA core library.
//!
//! This crate holds the parts of NOVA that must be exact and fast: the
//! collision engine, the rendering of a profile into the values a site
//! reads, and the core manager that knows which browser binary is the
//! real core.
//!
//! It is deliberately free of I/O beyond the filesystem, so that it can
//! be tested without a browser and reused from the sidecar and from
//! tooling alike.

pub mod axes;
pub mod collision;
pub mod core;
pub mod error;

pub use axes::{axes_of, read, render};
pub use collision::{
    compute_signatures, hash_parts, Collision, Group, GroupSignature, ProfileAxes,
    SignatureRegistry, SignatureSet,
};
pub use core::{CoreCandidate, CoreManager, CoreStatus};
pub use error::{CoreError, Result};
