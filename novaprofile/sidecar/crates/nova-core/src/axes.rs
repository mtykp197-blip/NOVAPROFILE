//! Turning a profile document into the values a site can read.
//!
//! # Why this is not just "read the JSON"
//!
//! A site never sees the profile document.  It sees a *rendering* of it:
//! the user agent as a header and as `navigator.userAgent`, the panel as
//! `screen.width`, the GPU as `WEBGL_debug_renderer_info`, the locale as
//! `Intl` output and as `Accept-Language`.
//!
//! Two profiles whose documents differ can still render to the same
//! values -- `navigator.platform` is a constant per platform, so it is
//! not a per-unit discriminator at all -- and two profiles whose
//! documents agree can still render differently, because the site reads
//! a *subset*.
//!
//! So the collision engine must work on the rendered values.  This
//! module is the renderer: it takes the document and produces the
//! surface a site would measure.
//!
//! The rendering rules are the ones the browser applies, so that the
//! engine and the browser cannot disagree:
//!
//! * a float is rendered the way the browser renders it in JavaScript,
//! * a list is rendered in the order the site reads it,
//! * an absent field is the empty string, which is what an unpatched
//!   accessor returns.

use std::collections::BTreeMap;

use serde_json::Value;

use crate::collision::ProfileAxes;

/// Render a value the way a site reads it.
pub fn render(value: &Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::Bool(flag) => flag.to_string(),
        Value::Number(number) => render_number(number),
        Value::String(text) => text.clone(),
        Value::Array(items) => {
            let rendered: Vec<String> = items.iter().map(render).collect();
            rendered.join(",")
        }
        Value::Object(map) => {
            // An object is rendered key by key, sorted, so that two
            // documents that carry the same pairs in a different order
            // render the same.  A site that reads an object reads its
            // pairs, not their order.
            let mut pairs: Vec<String> = map
                .iter()
                .map(|(key, item)| format!("{key}={}", render(item)))
                .collect();
            pairs.sort();
            pairs.join(",")
        }
    }
}

/// Render a number the way JavaScript renders it.
///
/// A float that is a whole number is rendered without a decimal point,
/// because that is what `String(3.0)` gives, and what
/// `screen.width` gives on a browser that reports an integer.
///
/// The *original text* of the number is used when the JSON parser
/// kept it, because a number that round-trips through an `f64` can
/// lose its last digit: ``1.0471975511965985`` comes back as
/// ``1.0471975511965983`` after the round trip, and the fingerprint
/// would then be computed over a number the browser never reported.
/// The parser is therefore asked for the original text, and the text is
/// normalised the way JavaScript normalises it.
///
/// Very small and very large magnitudes are rendered in the
/// exponential form, because that is what JavaScript does: `3.55e-15`
/// and not `0.00000000000000355`.  A fingerprinting script reads the
/// exponent, so the rendering has to agree with the browser's -- and
/// the browser is JavaScript.
fn render_number(number: &serde_json::Number) -> String {
    // The original text, when the parser kept it.
    //
    // With the ``arbitrary_precision`` feature the parser keeps the
    // number exactly as the document wrote it, which is the only way to
    // avoid the last digit of a float being changed by a round trip.
    #[cfg(feature = "arbitrary_precision")]
    {
        return normalise_number_text(number.as_str());
    }

    #[cfg(not(feature = "arbitrary_precision"))]
    {
        if let Some(integer) = number.as_i64() {
            return integer.to_string();
        }
        if let Some(unsigned) = number.as_u64() {
            return unsigned.to_string();
        }
        let float = number.as_f64().unwrap_or(0.0);
        if !float.is_finite() {
            // JSON has no infinity or NaN, so this cannot happen; the
            // fallback keeps the function total.
            return format!("{float}");
        }
        if float.fract() == 0.0 && float.abs() < 1e21 {
            return format!("{}", float as i64);
        }

        // JavaScript switches to the exponential form when the exponent
        // is below -6 or at least 21.  Rust's `{}` never does, so the
        // form is chosen here and the mantissa is rendered the way
        // JavaScript renders it: the shortest representation that
        // round-trips, with the exponent written without a leading zero
        // and without a `+`.
        let exponential = float.abs() < 1e-6 || float.abs() >= 1e21;
        if !exponential {
            return format!("{float}");
        }

        let text = format!("{float:e}");
        // Rust writes ``1e-15``; JavaScript writes ``1e-15`` as well, but
        // Rust writes ``1e15`` where JavaScript writes ``1e+15``.
        match text.split_once('e') {
            Some((mantissa, exponent)) if !exponent.starts_with('-') => {
                format!("{mantissa}e+{exponent}")
            }
            _ => text,
        }
    }
}

/// Normalise the text of a number the way JavaScript normalises it.
///
/// The text is what the document carried, so the digits are exact; what
/// has to be adjusted is the *form*:
///
/// * a whole number has no decimal point -- ``3.0`` becomes ``3``,
/// * a magnitude below ``1e-6`` or at least ``1e21`` is written in the
///   exponential form, with the exponent written without a leading zero
///   and with a ``+`` on a positive one,
/// * the mantissa keeps the digits it has; the trailing zeros of a
///   value like ``1.500`` are dropped, because JavaScript drops them.
fn normalise_number_text(text: &str) -> String {
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return String::new();
    }

    let (sign, body) = match trimmed.strip_prefix('-') {
        Some(rest) => ("-", rest),
        None => ("", trimmed),
    };

    // Split the mantissa from the exponent.
    let (mantissa, exponent_text) = match body.split_once(['e', 'E']) {
        Some((mantissa, exponent)) => (mantissa, Some(exponent)),
        None => (body, None),
    };

    // The exponent the text carries, as it was written.
    let exponent_value: i32 = exponent_text
        .and_then(|text| text.parse::<i32>().ok())
        .unwrap_or(0);

    let (integer_part, fraction_part) = match mantissa.split_once('.') {
        Some((integer, fraction)) => (integer, fraction),
        None => (mantissa, ""),
    };

    // Drop the trailing zeros of the fraction.
    let fraction = fraction_part.trim_end_matches('0');
    let mut plain = String::with_capacity(mantissa.len() + 1);
    plain.push_str(integer_part);
    if !fraction.is_empty() {
        plain.push('.');
        plain.push_str(fraction);
    }

    // The digits of the value, without the leading zeros.
    let mut digits = String::new();
    digits.push_str(integer_part.trim_start_matches('0'));
    digits.push_str(&fraction);
    let significant = digits.trim_start_matches('0');

    // The place of the first significant digit.
    //
    // When the text carries an exponent, that exponent *is* the place
    // of the first significant digit: ``3.552713678800501e-15`` is the
    // value ``3.552713678800501 * 10^-15``, whose first significant
    // digit is the ``3`` at the ``10^-15`` place.
    //
    // When the text carries no exponent, the place is worked out from
    // the digits: the leading zeros of the fraction are not
    // significant, and the first significant digit sits one place
    // further left than the exponent of the value.
    let first_place: i32 = if exponent_text.is_some() {
        exponent_value
    } else {
        let leading_zeros = fraction.len() - fraction.trim_start_matches('0').len();
        // The integer part contributes its digits, the fraction its
        // leading zeros, and the point itself sits between them.
        integer_part.trim_start_matches('0').len() as i32
            + exponent_value
            - leading_zeros as i32
    };

    // JavaScript writes a value in the exponential form when the first
    // significant digit sits more than six places to the right of the
    // point, or when the value is at least ``1e21``.
    if !(-6..21).contains(&first_place) {
        let significant = if significant.is_empty() { "0" } else { significant };
        let mut mantissa_text = String::new();
        mantissa_text.push_str(&significant[..1]);
        if significant.len() > 1 {
            mantissa_text.push('.');
            mantissa_text.push_str(&significant[1..]);
        }
        if first_place >= 0 {
            return format!("{sign}{mantissa_text}e+{first_place}");
        }
        return format!("{sign}{mantissa_text}e{first_place}");
    }

    // The plain form: the value as it was written, without the
    // trailing zeros of the fraction and without a decimal point when
    // there is nothing after it.
    if plain.contains('.') {
        return format!("{sign}{plain}");
    }
    format!("{sign}{plain}")
}

/// Read a dotted path out of a document.
///
/// A path that runs into a non-object yields an empty string, which is
/// what an accessor that has nothing to return gives.
pub fn at<'a>(document: &'a Value, path: &str) -> Option<&'a Value> {
    let mut current = document;
    for part in path.split('.') {
        current = current.as_object()?.get(part)?;
    }
    Some(current)
}

/// Read a dotted path and render it.
pub fn read(document: &Value, path: &str) -> String {
    at(document, path).map(render).unwrap_or_default()
}

/// The axes of a profile document, as a site would read them.
///
/// The names of the axes are the paths used by
/// [`crate::collision::Group::axes`].  A path that is not present in the
/// document is still emitted, with an empty value, so that a missing
/// field and an explicitly empty field are the same thing -- which is
/// what a browser does.
pub fn axes_of(document: &Value) -> ProfileAxes {
    let mut axes = ProfileAxes::new();
    for group in crate::collision::Group::ALL {
        for path in group.axes() {
            if *path == "*" {
                continue;
            }
            axes.insert((*path).to_string(), read(document, path));
        }
    }
    axes
}

/// The axes of a profile document, keyed by the dotted path, as a plain
/// map for reporting.
pub fn axes_flat(document: &Value) -> BTreeMap<String, String> {
    axes_of(document)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn whole_floats_render_as_integers() {
        assert_eq!(render(&json!(3.0)), "3");
        assert_eq!(render(&json!(3.5)), "3.5");
        assert_eq!(render(&json!(411)), "411");
    }

    #[test]
    fn objects_render_sorted() {
        let first = render(&json!({"b": 2, "a": 1}));
        let second = render(&json!({"a": 1, "b": 2}));
        assert_eq!(first, second);
        assert_eq!(first, "a=1,b=2");
    }

    #[test]
    fn missing_paths_are_empty() {
        let document = json!({"screen": {"width": 411}});
        assert_eq!(read(&document, "screen.width"), "411");
        assert_eq!(read(&document, "screen.height"), "");
        assert_eq!(read(&document, "nothing.at.all"), "");
    }

    #[test]
    fn a_missing_field_and_an_empty_field_agree() {
        let missing = json!({"canvas_2d": {"mode": "noise"}});
        let empty = json!({"canvas_2d": {"mode": "noise", "salt": ""}});
        assert_eq!(
            read(&missing, "canvas_2d.salt"),
            read(&empty, "canvas_2d.salt")
        );
    }

    #[test]
    fn a_float_keeps_the_digit_the_document_wrote() {
        // The epsilon of a profile is ``2^-52``, and it is written in
        // the document as ``3.552713678800501e-15``.  A round trip
        // through a float changes the last digit, and the engine that
        // read the changed digit would compute a signature the other
        // engine does not.
        assert_eq!(
            render(&json!({"epsilon": 3.552713678800501e-15})),
            "epsilon=3.552713678800501e-15"
        );
    }

    #[test]
    fn small_magnitudes_are_written_in_the_exponential_form() {
        assert_eq!(
            render(&json!({"v": 1.5e-7})),
            "v=1.5e-7"
        );
        assert_eq!(
            render(&json!({"v": 1e21})),
            "v=1e+21"
        );
    }

    #[test]
    fn ordinary_magnitudes_are_written_in_the_plain_form() {
        assert_eq!(render(&json!({"v": 0.00015})), "v=0.00015");
        assert_eq!(render(&json!({"v": 1234.5})), "v=1234.5");
    }
}
