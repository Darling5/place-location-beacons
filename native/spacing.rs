//! PB33: candidate pairs are adjacent in a saved deployment run. A missing
//! point breaks that run. Only visible, in-scope pairs receive a distance.
use super::{contains, input_addr, intersects, point, simple, Point, WORDS};

#[derive(Clone, Copy)]
struct Bounds {
    min: Point,
    max: Point,
}

impl Bounds {
    fn new(points: &[Point]) -> Self {
        let mut min = points[0];
        let mut max = min;
        for p in &points[1..] {
            min.x = min.x.min(p.x);
            min.y = min.y.min(p.y);
            max.x = max.x.max(p.x);
            max.y = max.y.max(p.y);
        }
        Self { min, max }
    }
    fn overlaps(self, other: Self) -> bool {
        self.min.x <= other.max.x
            && other.min.x <= self.max.x
            && self.min.y <= other.max.y
            && other.min.y <= self.max.y
    }
}

struct Shape {
    path: Vec<Point>,
    closed: bool,
    bbox: Bounds,
}

impl Shape {
    fn edges(&self) -> impl Iterator<Item = (Point, Point)> + '_ {
        self.path
            .iter()
            .copied()
            .zip(self.path.iter().copied().cycle().skip(1))
            .take(self.path.len() - usize::from(!self.closed))
    }
    fn obstructs(&self, a: Point, b: Point) -> bool {
        (self.closed && contains(&self.path, a))
            || self.edges().any(|(p, q)| intersects(a, b, p, q))
    }
}

fn cross(a: Point, b: Point, c: Point, d: Point) -> i128 {
    i128::from(b.x - a.x) * i128::from(d.y - c.y) - i128::from(b.y - a.y) * i128::from(d.x - c.x)
}

// Do not round a midpoint to the pixel grid. Rounding can hide a one-grid gap
// between two include regions or move a point off a diagonal boundary.
fn contains_at(shape: &Shape, a: Point, b: Point, t: f64) -> bool {
    let x = (b.x - a.x) as f64 * t;
    let y = (b.y - a.y) as f64 * t;
    let mut inside = false;
    for (p, q) in shape.edges() {
        let d0 = cross(p, q, p, a);
        let d1 = cross(p, q, p, b);
        if d0 == 0
            && d1 == 0
            && ((p.x.min(q.x) - a.x) as f64..=(p.x.max(q.x) - a.x) as f64).contains(&x)
            && ((p.y.min(q.y) - a.y) as f64..=(p.y.max(q.y) - a.y) as f64).contains(&y)
        {
            return true;
        }
        if ((p.y - a.y) as f64 > y) != ((q.y - a.y) as f64 > y) {
            let side = d0 as f64 * (1. - t) + d1 as f64 * t;
            if (side > 0.) == (q.y > p.y) {
                inside = !inside;
            }
        }
    }
    inside
}

fn covered(a: Point, b: Point, bbox: Bounds, includes: &[Shape]) -> bool {
    if includes.is_empty() {
        return true;
    }
    let nearby: Vec<_> = includes.iter().filter(|r| r.bbox.overlaps(bbox)).collect();
    let inside = |p: Point| nearby.iter().any(|s| contains(&s.path, p));
    if !inside(a) || !inside(b) {
        return false;
    }
    // Split at all boundary crossings. Include coincident edges and tangencies.
    // Checking each open interval handles concavity and overlapping inclusions.
    let mut cuts = vec![0., 1.];
    for shape in &nearby {
        for (p, q) in shape.edges() {
            if !intersects(a, b, p, q) {
                continue;
            }
            let det = cross(a, b, p, q);
            if det != 0 {
                cuts.push((cross(a, p, p, q) as f64 / det as f64).clamp(0., 1.));
            } else {
                for v in [p, q] {
                    let t = if (b.x - a.x).abs() >= (b.y - a.y).abs() {
                        (v.x - a.x) as f64 / (b.x - a.x) as f64
                    } else {
                        (v.y - a.y) as f64 / (b.y - a.y) as f64
                    };
                    cuts.push(t.clamp(0., 1.));
                }
            }
        }
    }
    cuts.sort_unstable_by(f64::total_cmp);
    cuts.dedup();
    cuts.windows(2).all(|v| {
        let t = (v[0] + v[1]) / 2.;
        nearby.iter().any(|s| contains_at(s, a, b, t))
    })
}

fn color(meters: f64) -> [f64; 3] {
    const NORMAL: [f64; 3] = [22., 163., 74.];
    let (end, delta) = if meters < 8. {
        ([220., 38., 38.], 8. - meters)
    } else if meters > 10. {
        ([37., 99., 235.], meters - 10.)
    } else {
        return NORMAL;
    };
    let ratio = (delta / 2.).min(1.);
    // Round outward one byte so even a tiny out-of-band deviation is distinguishable.
    core::array::from_fn(|i| {
        let change: f64 = end[i] - NORMAL[i];
        NORMAL[i] + change.signum() * (ratio * change.abs()).ceil()
    })
}

// Input: pixels per metre, N pairs (Ax,Ay,Bx,By), then [(kind,count,XY...), ...].
// Kind 0 open wall, 1 exclusion, 2 inclusion, 3 closed building outline.
// Replace each pair by [metres,R,G,B] or [-1,0,0,0] when the link is hidden.
fn evaluate(data: &mut [f64], count: usize) -> Option<()> {
    let scale = data[0];
    if !scale.is_finite() || scale <= 0. {
        return None;
    }
    let (pairs, mut tail) = data[1..].split_at_mut(4 * count);
    let (mut barriers, mut includes) = (Vec::new(), Vec::new());
    let mut vertices = 0;
    while !tail.is_empty() {
        let mode = *tail.first()?;
        let n = *tail.get(1)?;
        if !matches!(mode, 0. | 1. | 2. | 3.)
            || !(2.0..=4097.).contains(&n)
            || n != n as usize as f64
        {
            return None;
        }
        let end = 2 + 2 * n as usize;
        let mut path = tail
            .get(2..end)?
            .chunks_exact(2)
            .map(point)
            .collect::<Option<Vec<_>>>()?;
        tail = tail.get_mut(end..)?;
        let closed = mode != 0.;
        if closed && path.first() == path.last() {
            path.pop();
        }
        vertices += path.len();
        if vertices > 16_384
            || vertices * count > 8_000_000
            || barriers.len() + includes.len() >= 4096
            || (closed && path.len() < 3)
            || (matches!(mode, 1. | 2.) && !simple(&path))
        {
            return None;
        }
        let shape = Shape {
            bbox: Bounds::new(&path),
            path,
            closed,
        };
        if mode == 2. {
            includes.push(shape);
        } else {
            barriers.push(shape);
        }
    }
    for pair in pairs.chunks_exact_mut(4) {
        let (a, b) = (point(pair)?, point(&pair[2..])?);
        let bbox = Bounds::new(&[a, b]);
        if a == b
            || barriers
                .iter()
                .any(|s| s.bbox.overlaps(bbox) && s.obstructs(a, b))
            || !covered(a, b, bbox, &includes)
        {
            pair.copy_from_slice(&[-1., 0., 0., 0.]);
            continue;
        }
        let (dx, dy) = (pair[2] - pair[0], pair[3] - pair[1]);
        let meters = (((dx * dx + dy * dy).sqrt() / scale) * 1e7).round() / 1e7;
        if !meters.is_finite() || meters <= 0. {
            return None;
        }
        pair[0] = meters;
        pair[1..].copy_from_slice(&color(meters));
    }
    Some(())
}

#[no_mangle]
pub extern "C" fn spacing_run(count: usize, words: usize) -> i32 {
    if !(1..=8192).contains(&count) || !(1 + 4 * count..=WORDS).contains(&words) {
        return -1;
    }
    // SAFETY: in-place reply inside the input allocation of an isolated Wasm store.
    let data = unsafe { core::slice::from_raw_parts_mut(input_addr(), words) };
    if evaluate(data, count).is_some() {
        0
    } else {
        -1
    }
}
