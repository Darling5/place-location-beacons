//! ABI 1. The host gives each call a new, single-threaded import-free Wasm instance.
//! Input f64 words: point pairs, followed by each [mode, count, x1, y1, ...].
//! Output bytes in input order: 0 keep, 1 outside the union, 2 excluded.
use core::cmp::Ordering;
mod curbs;
mod field;
mod junction;
mod levels;
mod rays;
mod spacing;

const MAX_POINTS: usize = 50_000;
const MAX_RINGS: usize = 64;
const MAX_VERTICES: usize = 1024;
const WORDS: usize = 2 * (MAX_POINTS + MAX_VERTICES + 2 * MAX_RINGS);
const GRID: f64 = 1_000_000.;
const LIMIT: f64 = 10_000_000.;
static mut INPUT: [f64; WORDS] = [0.; WORDS];
static mut RESULT: [u8; MAX_POINTS] = [0; MAX_POINTS];

#[no_mangle]
pub extern "C" fn scope_abi() -> u32 {
    1
}

#[no_mangle]
pub extern "C" fn input_addr() -> *mut f64 {
    core::ptr::addr_of_mut!(INPUT).cast()
}

#[no_mangle]
pub extern "C" fn result_addr() -> *mut u8 {
    core::ptr::addr_of_mut!(RESULT).cast()
}

#[derive(Clone, Copy, Default, PartialEq)]
struct Point {
    x: i64,
    y: i64,
}

fn coordinate(v: f64) -> Option<i64> {
    if !v.is_finite() || v.abs() > LIMIT {
        return None;
    }
    // Round once on the common image grid. Products are then at most 4e26.
    Some((v * GRID + if v < 0. { -0.5 } else { 0.5 }) as i64)
}

fn point(xy: &[f64]) -> Option<Point> {
    Some(Point { x: coordinate(xy[0])?, y: coordinate(xy[1])? })
}

fn side(a: Point, b: Point, c: Point) -> Ordering {
    let dx = i128::from(b.x - a.x);
    let dy = i128::from(b.y - a.y);
    (dx * i128::from(c.y - a.y)).cmp(&(dy * i128::from(c.x - a.x)))
}

fn in_box(a: Point, b: Point, p: Point) -> bool {
    a.x.min(b.x) <= p.x && p.x <= a.x.max(b.x)
        && a.y.min(b.y) <= p.y && p.y <= a.y.max(b.y)
}

fn intersects(a: Point, b: Point, c: Point, d: Point) -> bool {
    let (s, t) = (side(a, b, c), side(a, b, d));
    let (u, v) = (side(c, d, a), side(c, d, b));
    (s.is_eq() && in_box(a, b, c)) || (t.is_eq() && in_box(a, b, d))
        || (u.is_eq() && in_box(c, d, a)) || (v.is_eq() && in_box(c, d, b))
        || (s != t && u != v && !s.is_eq() && !t.is_eq() && !u.is_eq() && !v.is_eq())
}

fn simple(poly: &[Point]) -> bool {
    let n = poly.len();
    if !(3..=256).contains(&n) {
        return false;
    }
    for i in 0..n {
        let a = poly[i];
        let b = poly[(i + 1) % n];
        let c = poly[(i + 2) % n];
        // Neighbouring edges may share their endpoint, but not a segment.
        if a == b || (side(a, b, c).is_eq() && !in_box(a, c, b)) {
            return false;
        }
        for j in (i + 2)..n {
            if i == 0 && j == n - 1 {
                continue;
            }
            if intersects(a, b, poly[j], poly[(j + 1) % n]) {
                return false;
            }
        }
    }
    true
}

fn contains(poly: &[Point], p: Point) -> bool {
    let mut inside = false;
    let mut a = poly[poly.len() - 1];
    for &b in poly {
        if (a.y > p.y) != (b.y > p.y) {
            let s = side(a, b, p);
            if s.is_eq() {
                return true;
            }
            if s.is_gt() == (b.y > a.y) {
                inside = !inside;
            }
        } else if a.y == p.y && b.y == p.y && in_box(a, b, p) || p == b {
            return true;
        }
        a = b;
    }
    inside
}

#[derive(Clone, Copy, Default)]
struct Ring {
    start: usize,
    end: usize,
    exclude: bool,
}

fn classify(input: &[f64], result: &mut [u8], count: usize) -> Option<()> {
    let (points, mut tail) = input.split_at(2 * result.len());
    let mut vertices = [Point::default(); MAX_VERTICES];
    let mut rings = [Ring::default(); MAX_RINGS];
    let mut end = 0;
    let mut include_all = true;
    for ring in &mut rings[..count] {
        let exclude = match *tail.first()? {
            0. => false,
            1. => true,
            _ => return None,
        };
        let size = *tail.get(1)?;
        if !(3.0..=257.0).contains(&size) || size != (size as usize) as f64 {
            return None;
        }
        let after = 2 + 2 * size as usize;
        let pairs = tail.get(2..after)?;
        tail = &tail[after..];
        let start = end;
        for (i, xy) in pairs.chunks_exact(2).enumerate() {
            let p = point(xy)?;
            if i + 1 == size as usize && p == vertices[start] {
                break; // Also accept a single explicit closing vertex.
            }
            *vertices.get_mut(end)? = p;
            end += 1;
        }
        if !simple(&vertices[start..end]) {
            return None;
        }
        *ring = Ring { start, end, exclude };
        include_all &= exclude;
    }
    if !tail.is_empty() || result.len() * end > 4_000_000 {
        return None;
    }
    for (xy, dest) in points.chunks_exact(2).zip(result) {
        let p = point(xy)?;
        *dest = if include_all { 0 } else { 1 };
        for ring in &rings[..count] {
            if contains(&vertices[ring.start..ring.end], p) {
                *dest = if ring.exclude { 2 } else { 0 };
                if ring.exclude {
                    break;
                }
            }
        }
    }
    Some(())
}

#[no_mangle]
pub extern "C" fn scope_run(points: usize, rings: usize, words: usize) -> i32 {
    if points > MAX_POINTS || rings > MAX_RINGS || words > WORDS || words < points * 2 {
        return -1;
    }
    // SAFETY: fixed, disjoint buffers. No imports or shared memory, no reentry.
    let input = unsafe { core::slice::from_raw_parts(input_addr(), words) };
    let output = unsafe { core::slice::from_raw_parts_mut(result_addr(), points) };
    if classify(input, output, rings).is_some() { 0 } else { -1 }
}

// One direction of the metric pair_edges checks. Spatial candidate selection,
// reciprocal nearest-neighbour ranking and source-layer checks stay with the host.
// Publish CAD values on a 1e-7 m grid. Allow half a grid step in threshold
// comparisons so rotating a line cannot flip an exact 10 m road to narrow.
const METRIC_SCALE: f64 = 10_000_000.;
const METRIC_EPS: f64 = 0.5 / METRIC_SCALE;
fn cad(value: f64) -> f64 {
    (value * METRIC_SCALE).round() / METRIC_SCALE
}

fn edge_projection(first: &[f64], second: &[f64]) -> Option<[f64; 5]> {
    let (x, y) = (first[0], first[1]);
    let (dx, dy) = (first[2] - x, first[3] - y);
    let len = (dx * dx + dy * dy).sqrt();
    if len + METRIC_EPS < 8. {
        return None;
    }
    let (ux, uy) = (dx / len, dy / len);
    let project = |a: f64, b: f64| {
        let (rx, ry) = (a - x, b - y);
        (rx * ux + ry * uy, ry * ux - rx * uy)
    };
    let (u, d) = project(second[0], second[1]);
    let (v, e) = project(second[2], second[3]);
    let lo = 0_f64.max(u.min(v));
    let hi = len.min(u.max(v));
    let overlap = hi - lo;
    let offset = (d + e) * 0.25;
    let width = offset.abs() * 2.;
    if !(2.4..=35.).contains(&cad(width))
        || width > len * 0.65 + METRIC_EPS
        || (d - e).abs() > 0.035 * width + 1e-7 + METRIC_EPS
        || overlap + METRIC_EPS < 8.
        || overlap + METRIC_EPS < width * 1.6
        || overlap + METRIC_EPS < 0.60 * len.max((u - v).abs())
    {
        return None;
    }
    Some([
        x + lo * ux - uy * offset, y + lo * uy + ux * offset,
        x + hi * ux - uy * offset, y + hi * uy + ux * offset, width,
    ].map(cad))
}

/// Input: groups of four XY points (8 words). Output: same stride, first
/// five words contain centre endpoints and width. Width 0 means no match.
#[no_mangle]
pub extern "C" fn edges_run(count: usize) -> i32 {
    if count > 10_000 {
        return -1;
    }
    // SAFETY: at most 80000 words, and no imports, shared memory, or reentry.
    let data = unsafe { core::slice::from_raw_parts_mut(input_addr(), 8 * count) };
    for row in data.chunks_exact_mut(8) {
        if row.iter().any(|v| !v.is_finite() || v.abs() > LIMIT) {
            return -1;
        }
        let (a, b) = row.split_at(4);
        let geometry = edge_projection(a, b).filter(|_| edge_projection(b, a).is_some());
        row[..5].copy_from_slice(&geometry.unwrap_or([0.; 5]));
    }
    0
}
