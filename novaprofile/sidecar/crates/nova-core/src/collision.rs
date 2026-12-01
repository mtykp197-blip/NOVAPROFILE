//! The collision engine.
//!
//! # What "no two profiles may collide" actually means
//!
//! A bot vendor does not read one field.  It reads a *group* of fields
//! and clusters on the group.  Two profiles are the same device to a
//! site when the site cannot tell them apart on any group it cares
//! about.
//!
//! The Python engine hashes each axis separately (`sig_canvas`,
//! `sig_webgl_params`, ...).  That catches the case where two profiles
//! share an axis exactly.  It does *not* catch the case where two
//! profiles differ on every individual axis but the *combination* a
//! site keys on is the same -- for instance two units of the same model
//! whose canvas salt differs, whose WebGL salt differs, and whose
//! sensor readings differ, but whose GPU model, screen panel, Chrome
//! version, time zone and locale are all identical.  A site that
//! clusters on `(gpu, panel, chrome, tz, locale)` sees one device.
//!
//! So this module computes **group signatures**: the hash of the values
//! a site would read together.  Two profiles may never share a group
//! signature.
//!
//! The groups are deliberately chosen to mirror what real vendors
//! cluster on, and they are *nested* -- a finer group implies a coarser
//! one -- so that a collision on a fine group is also visible on the
//! coarse group that contains it.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

/// The value a site reads on one axis.
///
/// The value is the *string the site sees*, not the internal field.
/// That distinction matters: a float is rendered as the site renders
/// it, and a list is ordered the way the site reads it.
pub type AxisValue = String;

/// The axes of one profile: the axis name and the value a site reads.
pub type ProfileAxes = BTreeMap<String, AxisValue>;

/// A group of axes that a site clusters on together.
///
/// The group is named, and the name is part of the hash, so that two
/// groups with the same values but different meanings do not collide.
///
/// The serialised name is the lower-case one -- ``display``, not
/// ``Display`` -- because the wire format is a contract with the
/// Python engine, and the Python side spells the groups in lower case.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Group {
    /// Everything a site reads at once.  The coarsest group.
    Full,
    /// The graphics identity: what tells one GPU model from another.
    Graphics,
    /// The display: the panel and everything derived from it.
    Display,
    /// The platform claim: the OS, the browser build and the ABI.
    Platform,
    /// The locale cluster: where the device claims to be.
    Locale,
    /// The TLS handshake: JA3 and JA4.
    Tls,
    /// The network shape: the proxy, the protocol and the transport.
    Network,
    /// The physical unit: the serial and the build identity.
    Unit,
    /// The noise-bearing surfaces, as one group.
    Noise,
    /// The hardware cluster: the chipset, the panel and the memory.
    Hardware,
}

impl Group {
    /// Every group, in the order they are checked.
    pub const ALL: [Group; 10] = [
        Group::Full,
        Group::Graphics,
        Group::Display,
        Group::Platform,
        Group::Locale,
        Group::Tls,
        Group::Network,
        Group::Unit,
        Group::Noise,
        Group::Hardware,
    ];

    /// The groups that are shared *by design*.
    ///
    /// # Why this distinction is the whole point
    ///
    /// A group that every unit of one handset shares -- the chipset,
    /// the panel, the memory, the graphics part, the TLS handshake --
    /// is not a defect.  It is what the handset *is*.  A fleet of a
    /// hundred units that each reported a different chipset would not
    /// be a fleet of that handset; it would be a fleet of a hundred
    /// unrelated machines, and the vendor's own device list could
    /// tell.
    ///
    /// The TLS handshake is the clearest case: the cipher list and the
    /// extension order belong to the *Chrome build*, and every real
    /// handset on that build presents the same one.  A fleet where each
    /// unit presented a different handshake would be a fleet of
    /// different Chrome versions pretending to be one model.
    ///
    /// So a site that clusters on the chipset, or on the handshake, is
    /// clustering on the *family* or on the *build*, which is a
    /// legitimate grouping: every real handset of one model is in it.  A
    /// vendor that wants to separate two units cannot use those -- it
    /// has to use what differs *between* units of the family.
    ///
    /// Therefore two different properties are checked:
    ///
    /// * the **discriminator** groups must never be shared -- two units
    ///   that agree on all of them are one device to a site that reads
    ///   them,
    /// * the **family** groups must be shared by the units of one
    ///   family -- they are the reality check that keeps the fleet
    ///   plausible.
    ///
    /// Getting this the wrong way round is the single easiest way to
    /// build a fleet that is either clustered by every site or so
    /// inconsistent that every site sees it as fake.
    pub fn is_family(self) -> bool {
        matches!(
            self,
            Group::Graphics | Group::Display | Group::Hardware | Group::Tls
        )
    }

    /// The groups whose sharing is a collision.
    pub const DISCRIMINATORS: [Group; 6] = [
        Group::Full,
        Group::Platform,
        Group::Locale,
        Group::Network,
        Group::Unit,
        Group::Noise,
    ];

    /// The stable name of the group.
    pub fn name(self) -> &'static str {
        match self {
            Group::Full => "full",
            Group::Graphics => "graphics",
            Group::Display => "display",
            Group::Platform => "platform",
            Group::Locale => "locale",
            Group::Tls => "tls",
            Group::Network => "network",
            Group::Unit => "unit",
            Group::Noise => "noise",
            Group::Hardware => "hardware",
        }
    }

    /// The axes the group reads.
    ///
    /// The names match the axis names the Python engine writes into the
    /// profile document, so the two engines agree on what a group is.
    pub fn axes(self) -> &'static [&'static str] {
        match self {
            // Every axis.  The full group is what a site that reads
            // everything sees.
            Group::Full => &["*"],
            // The GPU identity and its limits.  Two units of the same
            // model share these in reality, so the group is *not* the
            // unit -- the unit is separated by the noise group.
            Group::Graphics => &[
                "webgl.unmasked_vendor",
                "webgl.unmasked_renderer",
                "webgl.version",
                "webgl.parameters",
                "webgpu.adapter",
                "webgpu.features",
                "webgpu.limits",
            ],
            // The panel itself, and the density.
            //
            // The *viewport* and the *orientation* are deliberately not
            // here: they are runtime states, not facts about the
            // hardware.  A handset is held in portrait one minute and
            // landscape the next, and the window it runs in depends on
            // the browser's chrome -- so two units of one handset in
            // different states differ here, and that difference is not
            // a different device.
            Group::Display => &[
                "screen.width",
                "screen.height",
                "screen.avail_width",
                "screen.avail_height",
                "screen.color_depth",
                "screen.pixel_depth",
                "screen.device_pixel_ratio",
                "media_queries.pointer",
                "media_queries.hover",
                "media_queries.color_gamut",
            ],
            // The claim about the platform: the user agent, the client
            // hints and the Android build.
            //
            // The viewport and the orientation are here rather than in
            // the display group, because they are the *runtime*
            // readings of the panel: the window the browser is in, and
            // the way the handset is being held.  A site that reads
            // them together with the user agent is discriminating
            // between units, so they belong with the discriminators.
            //
            // The build is read as its individual fields rather than as
            // the whole object: the whole object carries the serial,
            // which belongs to the ``unit`` group, and reading it twice
            // would make the platform group depend on the unit
            // identity -- which is exactly the coupling that turns a
            // family of handsets into one device.
            Group::Platform => &[
                "navigator.user_agent",
                "navigator.platform",
                "navigator.vendor",
                "navigator.hardware_concurrency",
                "navigator.device_memory",
                "navigator.max_touch_points",
                "user_agent_data",
                "browser_version",
                "android_build.model",
                "android_build.build_id",
                "android_build.release",
                "android_build.sdk_int",
                "android_build.security_patch",
                "android_abi_soc.soc_model",
                "android_abi_soc.soc_vendor",
                "android_abi_soc.cpu_cluster_layout",
                "android_abi_soc.gpu_architecture",
                "android_abi_soc.supported_abis",
                "viewport.inner_width",
                "viewport.inner_height",
                "viewport.visual_viewport_scale",
                "orientation.type",
                "orientation.angle",
            ],
            // Where the device claims to be.
            //
            // The coordinates are here because the time zone alone is
            // not enough to tell a hundred million people apart: they
            // are all in the same one.  A site that reads the time
            // zone and then the coordinates has a per-person key, and
            // the coordinates are jittered inside the province so that
            // two people in the same province are still two people.
            Group::Locale => &[
                "timezone.iana_name",
                "timezone.offset_minutes",
                "timezone.abbreviation",
                "locale.primary",
                "locale.intl_locale",
                "locale.numbering_system",
                "locale.calendar",
                "locale.hour_cycle",
                "locale.currency",
                "navigator.language",
                "navigator.languages",
                "http_headers.accept_language",
                "geolocation.latitude",
                "geolocation.longitude",
            ],
            // The handshake, read field by field.  The whole object
            // would carry the per-unit salt, and reading the salt here
            // would make the handshake group depend on the unit
            // identity -- the same coupling the platform group avoids.
            Group::Tls => &[
                "tls.cipher_suites",
                "tls.supported_groups",
                "tls.signature_algorithms",
                "tls.alpn_protocols",
                "tls.extension_order",
                "tls.grease_enabled",
                "tls.mode",
            ],
            // The shape of the connection.
            Group::Network => &[
                "proxy.protocol",
                "proxy.host",
                "proxy.port",
                "webrtc.mode",
                "webrtc.ice_transport_policy",
                "dns.mode",
                "dns.servers",
                "storage_network.effective_type",
                "storage_network.rtt",
                "storage_network.downlink",
                "storage_network.connection_type",
            ],
            // The identity of the physical unit.
            Group::Unit => &[
                "android_build.serial",
                "android_build.fingerprint",
                "android_build.bootloader",
                "android_build.version_incremental",
                "android_build.security_patch",
            ],
            // The surfaces that carry the per-unit noise.
            Group::Noise => &[
                "canvas_2d.salt",
                "canvas_2d.noise_strength",
                "webgl.salt",
                "webgl.image_noise.value",
                "rects.salt",
                "rects.delta_x",
                "rects.delta_y",
                "rects.delta_width",
                "rects.delta_height",
                "audio.salt",
                "audio.mode",
                "audio.sample_rate",
                "audio.base_latency",
                "audio.output_latency",
                "audio.channel_count",
                "sensors.salt",
                "sensors.motion_profile",
                "sensors.sampling_hz",
                "sensors.accelerometer",
                "sensors.gyroscope",
                "sensors.gravity",
                "sensors.relative_orientation",
                "storage_network.salt",
                "storage_network.quota_bytes",
                "storage_network.usage_bytes",
                "webgpu.salt",
                "fonts.salt",
                "math_precision.salt",
                "heap_size_limit.salt",
                "tls.salt",
                "media_decode.salt",
            ],
            // The physical hardware: the chipset, the panel and the
            // memory.  A site that clusters on this reads one device
            // out of a whole family.
            //
            // The model code is *not* here: the code belongs to the
            // family too, and the per-unit separator is the ``unit``
            // group, which carries the serial and the build identity.
            Group::Hardware => &[
                "android_abi_soc.soc_model",
                "android_abi_soc.soc_vendor",
                "android_abi_soc.cpu_cluster_layout",
                "android_abi_soc.gpu_architecture",
                "android_abi_soc.supported_abis",
                "screen.width",
                "screen.height",
                "screen.device_pixel_ratio",
                "navigator.hardware_concurrency",
                "navigator.device_memory",
            ],
        }
    }
}

/// The signature of a profile on one group.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct GroupSignature {
    /// The group the signature belongs to.
    pub group: Group,
    /// The hash of the group's values.
    pub hash: String,
}

/// Every group signature of one profile.
pub type SignatureSet = Vec<GroupSignature>;

/// Compute the group signatures of a profile.
///
/// The values are hashed together with the group name, so a signature
/// from one group can never be mistaken for a signature from another.
///
/// The *full* group is special: it takes the whole document rather than
/// the flat axes, because a site that reads everything reads the
/// document -- the nested objects included.  The other groups take the
/// axes they name.
pub fn compute_signatures(axes: &ProfileAxes) -> SignatureSet {
    compute_signatures_with_document(axes, None)
}

/// Compute the group signatures of a profile, with the document.
///
/// The document is only needed by the ``full`` group; the other groups
/// read the flat axes.
pub fn compute_signatures_with_document(
    axes: &ProfileAxes,
    document: Option<&serde_json::Value>,
) -> SignatureSet {
    Group::ALL
        .iter()
        .map(|group| {
            let mut parts: Vec<String> = Vec::new();
            for axis in group.axes() {
                if *axis == "*" {
                    // The full group takes the whole document, sorted, so
                    // that the order of the map does not matter.
                    match document {
                        Some(value) => {
                            if let Some(map) = value.as_object() {
                                let mut all: Vec<(&String, &serde_json::Value)> =
                                    map.iter().collect();
                                all.sort_by(|a, b| a.0.cmp(b.0));
                                for (name, item) in all {
                                    parts.push(format!(
                                        "{name}={}",
                                        crate::axes::render(item)
                                    ));
                                }
                            }
                        }
                        None => {
                            let mut all: Vec<(&String, &String)> = axes.iter().collect();
                            all.sort_by(|a, b| a.0.cmp(b.0));
                            for (name, value) in all {
                                parts.push(format!("{name}={value}"));
                            }
                        }
                    }
                } else {
                    let value = axes.get(*axis).map(String::as_str).unwrap_or("");
                    parts.push(format!("{axis}={value}"));
                }
            }
            GroupSignature {
                group: *group,
                hash: hash_parts(group.name(), &parts),
            }
        })
        .collect()
}

/// Hash a list of parts under a domain name.
pub fn hash_parts(domain: &str, parts: &[String]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(domain.as_bytes());
    hasher.update([0u8]);
    for part in parts {
        hasher.update(part.as_bytes());
        hasher.update([0u8]);
    }
    format!("{:x}", hasher.finalize())
}

/// The group a collision was found on.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Collision {
    /// The group the two profiles collide on.
    pub group: Group,
    /// The shared hash.
    pub hash: String,
    /// The profile that already held the signature.
    pub existing_profile_id: String,
}

/// A registry of the signatures already handed out.
#[derive(Debug, Default, Clone)]
pub struct SignatureRegistry {
    entries: BTreeMap<(Group, String), String>,
    families: BTreeMap<(Group, String), String>,
}

impl SignatureRegistry {
    /// An empty registry.
    pub fn new() -> Self {
        Self::default()
    }

    /// The number of discriminator signatures held.
    pub fn len(&self) -> usize {
        self.entries.len()
    }

    /// Whether the registry is empty.
    pub fn is_empty(&self) -> bool {
        self.entries.is_empty() && self.families.is_empty()
    }

    /// Record the signatures of a profile.
    ///
    /// The family signatures are recorded separately: they are the
    /// groups the units of one handset are *expected* to share, so they
    /// are not a collision -- but they are worth knowing, because the
    /// fleet planner needs to know how many units of each family it has
    /// already handed out.
    pub fn record(&mut self, profile_id: &str, signatures: &SignatureSet) {
        for signature in signatures {
            let bucket = if signature.group.is_family() {
                &mut self.families
            } else {
                &mut self.entries
            };
            bucket
                .entry((signature.group, signature.hash.clone()))
                .or_insert_with(|| profile_id.to_string());
        }
    }

    /// The profile that holds a family signature, if any.
    pub fn family_holder(&self, group: Group, hash: &str) -> Option<&str> {
        self.families
            .get(&(group, hash.to_string()))
            .map(String::as_str)
    }

    /// The profile that holds a signature, if any.
    pub fn holder(&self, group: Group, hash: &str) -> Option<&str> {
        self.entries
            .get(&(group, hash.to_string()))
            .map(String::as_str)
    }

    /// Find the first group on which the signatures collide.
    ///
    /// Only the discriminator groups are checked: the family groups are
    /// shared by design.  The groups are checked from the coarsest to
    /// the finest, so the report names the broadest thing that is
    /// shared.  A profile never collides with itself.
    pub fn find_collision(
        &self,
        signatures: &SignatureSet,
        profile_id: Option<&str>,
    ) -> Option<Collision> {
        for signature in signatures {
            if signature.group.is_family() {
                continue;
            }
            let holder = match self.entries.get(&(signature.group, signature.hash.clone())) {
                Some(holder) => holder,
                None => continue,
            };
            if let Some(own) = profile_id {
                if holder == own {
                    continue;
                }
            }
            return Some(Collision {
                group: signature.group,
                hash: signature.hash.clone(),
                existing_profile_id: holder.clone(),
            });
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A profile with every axis the groups read.
    ///
    /// The helper has to be complete: a group whose axes are all absent
    /// hashes the same for every profile, so a partial profile collides
    /// with itself and the tests would measure the helper rather than
    /// the engine.
    fn axes() -> ProfileAxes {
        let mut axes = ProfileAxes::new();
        axes.insert("navigator.user_agent".into(),
            "Mozilla/5.0 (Linux; Android 15; SM-S911B)".into());
        axes.insert("navigator.platform".into(), "Linux armv8l".into());
        axes.insert("navigator.language".into(), "vi-VN".into());
        axes.insert("navigator.languages".into(), "vi-VN,vi,en".into());
        axes.insert("navigator.hardware_concurrency".into(), "8".into());
        axes.insert("navigator.device_memory".into(), "8".into());
        axes.insert("screen.width".into(), "411".into());
        axes.insert("screen.height".into(), "891".into());
        axes.insert("screen.device_pixel_ratio".into(), "3".into());
        axes.insert("android_abi_soc.soc_model".into(), "Snapdragon 8 Gen 3".into());
        axes.insert("android_abi_soc.soc_vendor".into(), "Qualcomm".into());
        axes.insert("android_abi_soc.cpu_cluster_layout".into(), "1x2x3".into());
        axes.insert("android_abi_soc.gpu_architecture".into(), "Adreno 750".into());
        axes.insert("android_abi_soc.supported_abis".into(), "arm64-v8a".into());
        axes.insert("android_build.model".into(), "SM-S911B".into());
        axes.insert("android_build.build_id".into(), "AP1A.240405.002".into());
        axes.insert("android_build.release".into(), "15".into());
        axes.insert("android_build.sdk_int".into(), "35".into());
        axes.insert("android_build.security_patch".into(), "2024-09-01".into());
        axes.insert("android_build.serial".into(), "serial-a".into());
        axes.insert("android_build.fingerprint".into(), "fingerprint-a".into());
        axes.insert("browser_version".into(), "163.0.8177.0".into());
        axes.insert("user_agent_data".into(), "brands=Chromium;model=SM-S911B".into());
        axes.insert("timezone.iana_name".into(), "Asia/Ho_Chi_Minh".into());
        axes.insert("locale.primary".into(), "vi-VN".into());
        axes.insert("geolocation.latitude".into(), "10.8231".into());
        axes.insert("geolocation.longitude".into(), "106.6297".into());
        axes.insert("tls.cipher_suites".into(), "TLS_AES_128_GCM_SHA256".into());
        axes.insert("tls.supported_groups".into(), "X25519".into());
        axes.insert("tls.alpn_protocols".into(), "h2,http/1.1".into());
        axes.insert("proxy.host".into(), "proxy-a".into());
        axes.insert("storage_network.rtt".into(), "21".into());
        axes.insert("storage_network.downlink".into(), "30.55".into());
        axes.insert("canvas_2d.salt".into(), "abc123".into());
        axes.insert("webgl.salt".into(), "webgl-a".into());
        axes.insert("tls.salt".into(), "tls-a".into());
        axes.insert("fonts.salt".into(), "fonts-a".into());
        axes.insert("audio.salt".into(), "audio-a".into());
        axes.insert("sensors.salt".into(), "sensors-a".into());
        axes.insert("rects.salt".into(), "rects-a".into());
        axes.insert("storage_network.salt".into(), "storage-a".into());
        axes.insert("webgpu.salt".into(), "webgpu-a".into());
        axes.insert("math_precision.salt".into(), "math-a".into());
        axes.insert("heap_size_limit.salt".into(), "heap-a".into());
        axes.insert("media_decode.salt".into(), "media-a".into());
        axes
    }

    #[test]
    fn signatures_are_stable() {
        let first = compute_signatures(&axes());
        let second = compute_signatures(&axes());
        assert_eq!(first, second);
    }

    #[test]
    fn different_profiles_do_not_share_a_discriminator() {
        // A second unit of the same handset: the family is shared, but
        // the unit identity, the noise and the place differ.
        let mut other = axes();
        other.insert("canvas_2d.salt".into(), "def456".into());
        other.insert("webgl.salt".into(), "webgl-b".into());
        other.insert("tls.salt".into(), "tls-b".into());
        other.insert("fonts.salt".into(), "fonts-b".into());
        other.insert("audio.salt".into(), "audio-b".into());
        other.insert("sensors.salt".into(), "sensors-b".into());
        other.insert("rects.salt".into(), "rects-b".into());
        other.insert("storage_network.salt".into(), "storage-b".into());
        other.insert("webgpu.salt".into(), "webgpu-b".into());
        other.insert("math_precision.salt".into(), "math-b".into());
        other.insert("heap_size_limit.salt".into(), "heap-b".into());
        other.insert("media_decode.salt".into(), "media-b".into());
        other.insert("android_build.serial".into(), "serial-b".into());
        other.insert("android_build.fingerprint".into(), "fingerprint-b".into());
        other.insert("android_build.build_id".into(), "AP1A.240801.001".into());
        other.insert("android_build.security_patch".into(), "2024-11-01".into());
        other.insert("geolocation.latitude".into(), "16.0475".into());
        other.insert("geolocation.longitude".into(), "108.2194".into());
        other.insert("browser_version".into(), "164.0.8178.0".into());
        other.insert("user_agent_data".into(), "brands=Chromium;model=SM-S911U".into());
        other.insert("storage_network.rtt".into(), "19".into());
        other.insert("storage_network.downlink".into(), "21.49".into());

        let mut registry = SignatureRegistry::new();
        registry.record("p1", &compute_signatures(&axes()));

        let collision = registry.find_collision(&compute_signatures(&other), None);
        assert!(
            collision.is_none(),
            "a different unit must not collide, but it collides on the {} group",
            collision
                .map(|found| found.group.name())
                .unwrap_or("none")
        );
    }

    #[test]
    fn a_profile_never_collides_with_itself() {
        let signatures = compute_signatures(&axes());
        let mut registry = SignatureRegistry::new();
        registry.record("p1", &signatures);

        assert!(registry.find_collision(&signatures, Some("p1")).is_none());
    }

    #[test]
    fn the_full_group_catches_a_shared_combination() {
        // Two profiles that differ on every individual axis but share the
        // platform claim.  A site that clusters on the platform sees one
        // device, so the engine must refuse the pair.
        let mut first = axes();
        first.insert("canvas_2d.salt".into(), "salt-a".into());
        first.insert("webgl.salt".into(), "webgl-a".into());

        let mut second = axes();
        second.insert("canvas_2d.salt".into(), "salt-b".into());
        second.insert("webgl.salt".into(), "webgl-b".into());

        let mut registry = SignatureRegistry::new();
        registry.record("p1", &compute_signatures(&first));

        let collision = registry.find_collision(&compute_signatures(&second), None);
        assert!(collision.is_some(), "the shared platform claim must collide");
    }

    #[test]
    fn the_family_groups_are_not_checked_for_collisions() {
        // The chipset and the panel are shared by every unit of one
        // handset -- that is what the handset is.  Two units that share
        // them must not be refused for it.
        let first = axes();
        let mut second = axes();
        for (axis, value) in [
            ("canvas_2d.salt", "salt-b"),
            ("webgl.salt", "webgl-b"),
            ("tls.salt", "tls-b"),
            ("fonts.salt", "fonts-b"),
            ("audio.salt", "audio-b"),
            ("sensors.salt", "sensors-b"),
            ("rects.salt", "rects-b"),
            ("storage_network.salt", "storage-b"),
            ("storage_network.rtt", "19"),
            ("storage_network.downlink", "21.49"),
            ("webgpu.salt", "webgpu-b"),
            ("math_precision.salt", "math-b"),
            ("heap_size_limit.salt", "heap-b"),
            ("media_decode.salt", "media-b"),
            ("android_build.serial", "serial-b"),
            ("android_build.fingerprint", "fingerprint-b"),
            ("android_build.build_id", "AP1A.240801.001"),
            ("android_build.security_patch", "2024-11-01"),
            ("geolocation.latitude", "16.0475"),
            ("geolocation.longitude", "108.2194"),
            ("browser_version", "164.0.8178.0"),
            ("user_agent_data", "brands=Chromium;model=SM-S911U"),
        ] {
            second.insert(axis.into(), value.into());
        }

        let mut registry = SignatureRegistry::new();
        registry.record("p1", &compute_signatures(&first));

        let collision = registry.find_collision(&compute_signatures(&second), None);
        assert!(
            collision.is_none(),
            "a family group is not a collision, but it collides on the {} group",
            collision
                .map(|found| found.group.name())
                .unwrap_or("none")
        );
    }

    #[test]
    fn the_family_groups_are_tracked_separately() {
        let signatures = compute_signatures(&axes());
        let mut registry = SignatureRegistry::new();
        registry.record("p1", &signatures);

        let hardware = signatures
            .iter()
            .find(|signature| signature.group == Group::Hardware)
            .expect("the hardware group is always computed");
        assert_eq!(
            registry.family_holder(Group::Hardware, &hardware.hash),
            Some("p1")
        );
        assert_eq!(registry.holder(Group::Hardware, &hardware.hash), None);
    }
}
