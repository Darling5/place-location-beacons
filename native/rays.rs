//! Geometric visibility, in one floor coordinate system. All obstacle boundaries
//! and both ends of a ray are closed. The host independently checks the result.
use super::{input_addr, result_addr};

type P = (f64, f64);

fn grow(expansion: &mut [f64], mut carry: f64) {
    // Add one float without discarding the rounding residues of earlier terms.
    let (last, words) = expansion.split_last_mut().unwrap();
    for x in words {
        let sum = *x + carry;
        let delta = sum - *x;
        *x = (*x - (sum - delta)) + (carry - delta);
        carry = sum;
    }
    *last = carry;
}

fn split(x: f64) -> (f64, f64) {
    let t = 134_217_729. * x;
    let high = t - (t - x);
    (high, x - high)
}

fn orient(a: P, b: P, c: P) -> f64 {
    let u = (b.0 - a.0) * (c.1 - a.1);
    let v = (b.1 - a.1) * (c.0 - a.0);
    if (u - v).abs() > (u.abs() + v.abs()) * 1e-14 || a == c || b == c {
        return u - v;
    }
    // Near collinearity the rounded products can coincide (e.g. 3*(5/3)).
    // Expand the six products of original coordinates, including each tail.
    let mut terms = [0.; 12];
    for (i, (x, y)) in [
        (a.0, b.1),
        (b.0, c.1),
        (c.0, a.1),
        (-a.1, b.0),
        (-b.1, c.0),
        (-c.1, a.0),
    ]
    .into_iter()
    .enumerate()
    {
        let p = x * y;
        let ((xh, xl), (yh, yl)) = (split(x), split(y));
        let tail = xl * yl - (((p - xh * yh) - xl * yh) - xh * yl);
        grow(&mut terms[..2 * i + 1], tail);
        grow(&mut terms[..2 * i + 2], p);
    }
    terms.into_iter().rev().find(|&v| v != 0.).unwrap_or(0.)
}

fn separates(a: P, b: P, c: P, d: P) -> bool {
    let (u, v) = (orient(a, b, c), orient(a, b, d));
    (u > 0. && v > 0.) || (u < 0. && v < 0.)
}

struct Obstacle<'a> {
    base: f64,
    top: f64,
    area: bool,
    points: &'a [f64],
    min: P,
    max: P,
}

struct Projection {
    a: P,
    b: P,
    min: P,
    max: P,
    base: f64,
    top: f64,
}

impl Projection {
    fn clip(p: &[f64], q: &[f64], base: f64, top: f64) -> Self {
        let dz = q[2] - p[2];
        let (lo, hi) = if dz == 0. {
            (0., 1.)
        } else {
            (((base - p[2]) / dz).max(0.), ((top - p[2]) / dz).min(1.))
        };
        // Keep the same interpolation at t = 1 as the independent scalar audit.
        let at = |t: f64| (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]));
        let (a, b) = (at(lo), at(hi));
        Self {
            a,
            b,
            base,
            top,
            min: (a.0.min(b.0), a.1.min(b.1)),
            max: (a.0.max(b.0), a.1.max(b.1)),
        }
    }
}

impl Obstacle<'_> {
    fn blocks(&self, ray: &Projection) -> bool {
        // Closed envelope. Equality must reach the exact orientation predicate.
        if ray.max.0 < self.min.0
            || ray.min.0 > self.max.0
            || ray.max.1 < self.min.1
            || ray.min.1 > self.max.1
        {
            return false;
        }
        let (a, b) = (ray.a, ray.b);
        let mut inside = false;
        let mut c = (self.points[0], self.points[1]);
        if self.points.len() == 4 {
            let d = (self.points[2], self.points[3]);
            return !separates(a, b, c, d) && !separates(c, d, a, b);
        }
        for xy in self.points[2..].chunks_exact(2) {
            let d = (xy[0], xy[1]);
            if ray.max.0 >= c.0.min(d.0)
                && ray.min.0 <= c.0.max(d.0)
                && ray.max.1 >= c.1.min(d.1)
                && ray.min.1 <= c.1.max(d.1)
                && !separates(a, b, c, d)
                && !separates(c, d, a, b)
            {
                return true;
            }
            // A zero-length or entirely enclosed projection may hit no edge.
            if self.area && (c.1 > a.1) != (d.1 > a.1) && (orient(c, d, a) > 0.) == (d.1 > c.1) {
                inside = !inside;
            }
            c = d;
        }
        inside
    }
}

fn coordinate(x: f64) -> bool {
    x.is_finite() && x.abs() <= 1e7
}

// Input: limit, n * [p.xyz, q.xyz], then [area, base, top, count, XY...]
// for each barrier. Polygon rings include the repeated closing vertex.
#[no_mangle]
pub extern "C" fn rays_run(n: usize, words: usize) -> i32 {
    if n == 0 || n > 4096 || !(1 + 6 * n..=65536).contains(&words) {
        return -1;
    }
    // SAFETY: separate 102,176-word input and 50,000-byte output per Wasm store.
    let data = unsafe { core::slice::from_raw_parts(input_addr(), words) };
    let result = unsafe { core::slice::from_raw_parts_mut(result_addr(), n) };
    let limit = data[0];
    if limit <= 0. || !data[..1 + 6 * n].iter().copied().all(coordinate) {
        return -1;
    }
    let mut objects = Vec::new();
    let mut tail = &data[1 + 6 * n..];
    let mut edges = 0;
    while !tail.is_empty() {
        if tail.len() < 4
            || !matches!(tail[0], 0. | 1.)
            || !coordinate(tail[1])
            || !(coordinate(tail[2]) || tail[2] == f64::INFINITY)
            || tail[1] >= tail[2]
        {
            return -1;
        }
        let area = tail[0] == 1.;
        let count = tail[3] as usize;
        if !(2..=4097).contains(&count) || count as f64 != tail[3] || 4 + 2 * count > tail.len() {
            return -1;
        }
        let points = &tail[4..4 + 2 * count];
        edges += count - 1;
        if edges > 4096
            || edges * n > 1_048_576
            || !points.iter().copied().all(coordinate)
            || (area && (count < 4 || points[..2] != points[2 * count - 2..]))
        {
            return -1;
        }
        let mut min = (points[0], points[1]);
        let mut max = min;
        for pt in points[2..].chunks_exact(2) {
            min = (min.0.min(pt[0]), min.1.min(pt[1]));
            max = (max.0.max(pt[0]), max.1.max(pt[1]));
        }
        objects.push(Obstacle {
            area,
            base: tail[1],
            top: tail[2],
            points,
            min,
            max,
        });
        tail = &tail[4 + 2 * count..];
    }
    for (byte, ray) in result.iter_mut().zip(data[1..1 + 6 * n].chunks_exact(6)) {
        let (mut p, mut q) = ray.split_at(3);
        if p[2] > q[2] {
            core::mem::swap(&mut p, &mut q);
        }
        let (x, y, z) = (q[0] - p[0], q[1] - p[1], q[2] - p[2]);
        *byte = u8::from((x * x + y * y + z * z).sqrt() <= limit + 1e-9);
        if *byte == 0 {
            continue;
        }
        let mut projection: Option<Projection> = None;
        for object in &objects {
            if p[2] > object.top || q[2] < object.base {
                continue;
            }
            // Packets group equal heights. Reuse the exact clipped endpoints
            // for consecutive obstacles without changing the ray or wall order.
            let ray = match &projection {
                Some(prev) if prev.base == object.base && prev.top == object.top => prev,
                _ => projection.insert(Projection::clip(p, q, object.base, object.top)),
            };
            if object.blocks(ray) {
                *byte = 0;
                break;
            }
        }
    }
    0
}
