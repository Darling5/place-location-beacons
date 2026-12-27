//! A single isolated orthogonal crossing. Global coordinates in metres.
//! The caller supplies two centre lines and widths. Width alone never proves
//! the installation faces exist. Outputs are preliminary site candidates.
use super::{cad, input_addr, LIMIT};

const EPS: f64 = 0.000_001;
const ARM_WORDS: usize = 8;

#[derive(Clone, Copy)]
struct XY(f64, f64);

impl XY {
    fn add(self, u: XY, distance: f64) -> Self {
        XY(self.0 + distance * u.0, self.1 + distance * u.1)
    }

    fn dot(self, u: XY) -> f64 {
        self.0 * u.0 + self.1 * u.1
    }

    fn left(self) -> Self {
        XY(-self.1, self.0)
    }

    fn opposite(self) -> Self {
        XY(-self.0, -self.1)
    }
}

fn direction(a: XY, b: XY) -> Option<XY> {
    let delta = b.add(a, -1.);
    let len = delta.dot(delta).sqrt();
    if !(0.1..=10_000.).contains(&len) {
        return None;
    }
    let unit = XY(delta.0 / len, delta.1 / len);
    Some(if delta.0 < 0. || (delta.0 == 0. && delta.1 < 0.) {
        unit.opposite()
    } else {
        unit
    })
}

fn split(data: &mut [f64]) -> Option<i32> {
    if data[..10].iter().any(|x| !x.is_finite() || x.abs() > LIMIT) {
        return None;
    }
    let mut a = XY(data[0], data[1]);
    let mut b = XY(data[2], data[3]);
    // Use the same origin even when a CAD exporter reverses the first entity.
    if (a.0, a.1) > (b.0, b.1) {
        core::mem::swap(&mut a, &mut b);
    }
    let c = XY(data[5], data[6]);
    let d = XY(data[7], data[8]);
    let widths = [data[4], data[9]];
    if widths.iter().any(|w| !(2.4..=35.).contains(w)) {
        return None;
    }
    let u = direction(a, b)?;
    direction(c, d)?;
    let v = u.left();
    // Reject skewed crossings rather than projecting a skewed road into a
    // false rectangle. Use both endpoints to keep the result order invariant.
    if d.add(c, -1.).dot(u).abs() > EPS {
        return None;
    }
    let midpoint = XY((c.0 + d.0) * 0.5, (c.1 + d.1) * 0.5);
    let center = a.add(u, midpoint.add(a, -1.).dot(u));
    let x0 = a.add(center, -1.).dot(u);
    let x1 = b.add(center, -1.).dot(u);
    let y0 = c.add(center, -1.).dot(v);
    let y1 = d.add(center, -1.).dot(v);
    let extents = [x0.max(x1), y0.max(y1), -x0.min(x1), -y0.min(y1)];
    let axes = [u, v, u.opposite(), v.opposite()];
    let mut arms = 0;
    // Four projected intersections in counter-clockwise order. For arm i,
    // the left corner has index i and the right corner has index (i+3)%4.
    for i in 0..4 {
        let axis = axes[i];
        let opening = widths[1 - i % 2] * 0.5;
        let start = center.add(axis, opening);
        let corner = start.add(axis.left(), widths[i % 2] * 0.5);
        data[i * 2] = cad(corner.0);
        data[i * 2 + 1] = cad(corner.1);
        let extent = extents[i];
        // A terminal branch can stop at the through-road axis or exactly at
        // its near curb. A gap, a stub past that curb or a corner alone does
        // not prove a through connection.
        if extent.abs() <= EPS || (extent + opening).abs() <= EPS {
            continue;
        }
        if extent <= opening + EPS {
            return None;
        }
        let end = center.add(axis, extent);
        let k = 8 + arms * ARM_WORDS;
        data[k..k + ARM_WORDS].copy_from_slice(&[
            i as f64, cad(extent - opening), start.0, start.1, axis.0, axis.1,
            end.0, end.1,
        ]);
        arms += 1;
    }
    if arms < 3 { None } else { Some(arms as i32) }
}

#[no_mangle]
pub extern "C" fn junction_split() -> i32 {
    // SAFETY: the 40-word window is within the per-instance exchange buffer.
    let values = unsafe { core::slice::from_raw_parts_mut(input_addr(), 40) };
    split(values).unwrap_or(0)
}

#[no_mangle]
pub extern "C" fn junction_place(count: usize, mirror: i32) -> i32 {
    if count > 10_000 || !(0..=1).contains(&mirror) {
        return -1;
    }
    // SAFETY: 20004 words at most. Instances cannot re-enter or share memory.
    let values = unsafe { core::slice::from_raw_parts_mut(input_addr(), 4 + 2 * count) };
    if values.iter().any(|v| !v.is_finite() || v.abs() > LIMIT) {
        return -1;
    }
    let start = XY(values[0], values[1]);
    let u = XY(values[2], values[3]);
    if (u.dot(u) - 1.).abs() > 1e-10 {
        return -1;
    }
    for row in values[4..].chunks_exact_mut(2) {
        let offset = if mirror == 1 { -row[1] } else { row[1] };
        let pos = start.add(u, row[0]).add(u.left(), offset);
        row[0] = cad(pos.0);
        row[1] = cad(pos.1);
    }
    0
}
