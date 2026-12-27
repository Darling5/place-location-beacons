//! Metric CAD road edges. The host restricts comparisons to one layer and
//! elevation. A taper or a circular arc is evidence for review only.
use super::{cad, edge_projection, input_addr, LIMIT, METRIC_EPS};

const NO_MATCH: [f64; 8] = [0.; 8];

// Returns the projected centre at the two ends of their common interval.
// A positive score alone is never evidence of a street or a mounting surface.
fn strip(a: &[f64], b: &[f64]) -> Option<[f64; 8]> {
    let (dx, dy) = (a[2] - a[0], a[3] - a[1]);
    let length = (dx * dx + dy * dy).sqrt();
    if length + METRIC_EPS < 8. {
        return None;
    }
    let (ux, uy) = (dx / length, dy / length);
    let project = |x: f64, y: f64| {
        let (x, y) = (x - a[0], y - a[1]);
        (ux * x + uy * y, ux * y - uy * x)
    };
    let (u, d) = project(b[0], b[1]);
    let (v, e) = project(b[2], b[3]);
    let lo = 0f64.max(u.min(v));
    let hi = length.min(u.max(v));
    let overlap = hi - lo;
    if overlap + METRIC_EPS < 8.
        || overlap + METRIC_EPS < 0.6 * length.max((v - u).abs())
        || (d - e).abs() > 0.18 * (v - u).abs()
    {
        return None;
    }
    let offset = |s: f64| d + (e - d) * ((s - u) / (v - u));
    let (l, h) = (offset(lo), offset(hi));
    let (min, max) = (cad(l.abs().min(h.abs())), cad(l.abs().max(h.abs())));
    let mean = (min + max) / 2.;
    if l * h <= 0.
        || min < 2.4
        || max > 35.
        || max > min * 2. + METRIC_EPS
        || overlap + METRIC_EPS < 1.6 * mean
    {
        return None;
    }
    // Do not average away a change of installation rule at 10 m.
    if max - min <= 0.01 + METRIC_EPS && !(min < 10. && max >= 10.) {
        if let Some([x1, y1, x2, y2, w]) = edge_projection(a, b) {
            return Some([1., x1, y1, x2, y2, w, min, max]);
        }
    }
    Some(
        [
            2.,
            a[0] + lo * ux - l * uy / 2.,
            a[1] + lo * uy + l * ux / 2.,
            a[0] + hi * ux - h * uy / 2.,
            a[1] + hi * uy + h * ux / 2.,
            mean,
            min,
            max,
        ]
        .map(cad),
    )
}

fn straight(row: &[f64]) -> Option<[f64; 8]> {
    let (a, b) = row.split_at(4);
    let mut direct = strip(a, b)?;
    let reverse = strip(b, a)?;
    if reverse[0] != 1. {
        direct[0] = 2.;
    }
    Some(direct)
}

// Input arc rows: [cx,cy,radius,start_deg,sweep_deg] twice. Angles are
// positive CCW, start normalized into [0,360). No chords stand in for curves.
fn concentric(row: &[f64]) -> Option<[f64; 8]> {
    let (a, b) = row.split_at(5);
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let width = cad((a[2] - b[2]).abs());
    let radius = (a[2] + b[2]) / 2.;
    let delta = (a[3] - b[3]).abs();
    if dx * dx + dy * dy > 1e-10
        || !(2.4..=35.).contains(&width)
        || a[2].min(b[2]) <= 0.
        || !(0.0..360.).contains(&a[3])
        || !(0.0..360.).contains(&b[3])
        || delta.min(360. - delta) > 1e-6
        || (a[4] - b[4]).abs() > 1e-6
        || a[4] <= 0.
        || a[4] > 180.
        || b[4] <= 0.
        || b[4] > 180.
        || radius * a[4].to_radians() + METRIC_EPS < (1.6 * width).max(8.)
    {
        return None;
    }
    Some([3., a[0], a[1], radius, a[3], a[4], width, width])
}

/// Ten f64 words per pair. The first eight are overwritten with the result.
/// Codes: 0 no match, 1 straight, 2 taper review, 3 circular arc review.
#[no_mangle]
pub extern "C" fn curbs_run(count: usize, arcs: usize) -> i32 {
    if count > 10_000 || arcs > 1 {
        return -1;
    }
    // SAFETY: 100000 words fit the input buffer, no re-entry or shared memory.
    let rows = unsafe { core::slice::from_raw_parts_mut(input_addr(), count * 10) };
    for row in rows.chunks_exact_mut(10) {
        if row.iter().any(|x| !x.is_finite() || x.abs() > LIMIT) {
            return -1;
        }
        let result = if arcs == 1 {
            concentric(row)
        } else {
            straight(row)
        };
        row[..8].copy_from_slice(&result.unwrap_or(NO_MATCH));
    }
    0
}
