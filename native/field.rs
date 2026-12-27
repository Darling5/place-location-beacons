//! Local reflow on one surveyed run. The host supplies longitudinal distances in metres.
//! Reachable positions are unions of closed intervals on the survey micrometre grid.
use super::input_addr;

const SCALE: f64 = 1_000_000.;
const EPS: f64 = 3e-6;
const MAX_SPAN: usize = 64;
type Span = (i64, i64);

fn grid(s: f64) -> i64 {
    (s * SCALE).round() as i64
}

fn add(list: &mut Vec<Span>, lo: i64, hi: i64) {
    if lo > hi {
        return;
    }
    if let Some(last) = list.last_mut() {
        if lo <= last.1 + 1 {
            last.1 = last.1.max(hi);
            return;
        }
    }
    list.push((lo, hi));
}

struct Road {
    wide: bool,
    cross: f64,
    pitch: Span,
    banned: [Vec<Span>; 2],
}

impl Road {
    fn side(&self, i: usize) -> usize {
        if self.wide {
            0
        } else {
            i % 2
        }
    }

    fn valid_spacing(&self, s: &[f64]) -> bool {
        s.windows(2).all(|w| {
            let d = w[1] - w[0];
            let length = (d * d + self.cross * self.cross).sqrt();
            d > 0. && (8. - EPS..=10. + EPS).contains(&length)
        }) && (self.wide || s.windows(3).all(|w| w[2] - w[0] >= 8. - EPS))
    }

    fn fits(&self, s: &[f64], i: usize) -> bool {
        let p = grid(s[i]);
        !self.banned[self.side(i)]
            .iter()
            .any(|&(l, h)| l <= p && p <= h)
    }

    fn fill(&self, s: &[f64], i: usize, j: usize, count: usize) -> Option<Vec<f64>> {
        let (a, b) = (grid(s[i]), grid(s[j]));
        let (lo, hi) = self.pitch;
        let m = count as i64;
        if b - a < m * lo || b - a > m * hi {
            return None;
        }

        // Move the reachable set one pitch forward, prune by distance to the
        // far anchor, then subtract the forbidden ranges on this side.
        let mut layers = vec![vec![(a, a)]];
        for k in 1..count {
            let remaining = m - k as i64;
            let mut next = Vec::new();
            for &(l, h) in &layers[k - 1] {
                let mut start = (l + lo).max(b - remaining * hi);
                let end = (h + hi).min(b - remaining * lo);
                let bands = &self.banned[self.side(i + k)];
                let start_index = bands.partition_point(|&(_, high)| high < start);
                for &(u, v) in &bands[start_index..] {
                    if start > end || u > end {
                        break;
                    }
                    add(&mut next, start, u - 1);
                    start = start.max(v + 1);
                }
                add(&mut next, start, end);
            }
            if next.is_empty() || next.len() > 256 {
                return None;
            }
            layers.push(next);
        }

        // Backtrack from the fixed end. Prefer uniform spacing. When the
        // nominal site is blocked, leave slack on both sides if possible.
        let mut out = vec![0.; count + 1];
        out[0] = s[i];
        out[count] = s[j];
        let mut cursor = b;
        for k in (1..count).rev() {
            let target = a + ((b - a) * k as i64 + m / 2) / m;
            cursor = layers[k]
                .iter()
                .filter_map(|&(l, h)| {
                    let (u, v) = (l.max(cursor - hi), h.min(cursor - lo));
                    if u > v {
                        None
                    } else if u <= target && target <= v {
                        Some(target)
                    } else {
                        Some(u + (v - u) / 2)
                    }
                })
                .min_by_key(|p| (p - target).abs())?;
            out[k] = cursor as f64 / SCALE;
        }
        if !self.valid_spacing(&out)
            || (!self.wide
                && ((i > 0 && out[1] - s[i - 1] < 8. - EPS)
                    || (j + 1 < s.len() && s[j + 1] - out[count - 1] < 8. - EPS)))
        {
            return None;
        }
        Some(out)
    }

    fn solve(&self, s: &[f64], fixed: &[bool]) -> Option<(usize, usize, Vec<f64>)> {
        if !self.valid_spacing(s) {
            return None;
        }
        let first = (0..s.len()).find(|&i| !self.fits(s, i))?;
        let last = (first..s.len()).rfind(|&i| !self.fits(s, i))?;
        if fixed[first..=last].contains(&true) {
            return None;
        }
        let left = (0..first).rfind(|&i| fixed[i])?;
        let right = (last + 1..s.len()).find(|&i| fixed[i])?;
        for span in last - first + 2..=MAX_SPAN.min(right - left) {
            let mut starts: Vec<_> = (left.max((last + 1).saturating_sub(span))
                ..=(first - 1).min(right - span))
                .collect();
            starts.sort_unstable_by_key(|&i| ((2 * i + span).abs_diff(first + last), i));
            for count in [span, span + if self.wide { 1 } else { 2 }] {
                for &i in &starts {
                    if let Some(out) = self.fill(s, i, i + span, count) {
                        return Some((i, i + span, out));
                    }
                }
            }
        }
        None
    }
}

// Input f64: width, surveyed edge distance, n * [s, fixed, blocked], q * [side,lo,hi].
// Result: -1 invalid, 0 no proposal, otherwise length of [s..] after [i,j].
#[no_mangle]
pub extern "C" fn field_run(n: usize, q: usize) -> i32 {
    if !(3..=5000).contains(&n) || q > 128 {
        return -1;
    }
    // SAFETY: capped at 15,386 words in the shared 102,176-word ABI buffer.
    // The host gives each call its own non-reentrant Wasm instance.
    let data = unsafe { core::slice::from_raw_parts_mut(input_addr(), 2 + 3 * (n + q)) };
    if data.iter().any(|v| !v.is_finite() || v.abs() > 1e7) || data[0] <= 0. || data[1] <= 0. {
        return -1;
    }
    let wide = data[0] >= 10.;
    let cross = if wide { 0. } else { data[1] };
    if cross >= 10. {
        return 0;
    }
    let lo = ((64. - cross * cross).max(0.).sqrt().max(4.) * SCALE).ceil() as i64;
    let hi = (((10. - cross) * (10. + cross)).sqrt() * SCALE).floor() as i64;
    let mut road = Road {
        wide,
        cross,
        pitch: (lo, hi),
        banned: [Vec::new(), Vec::new()],
    };
    let mut s = Vec::new();
    let mut fixed = Vec::new();
    for (i, row) in data[2..2 + 3 * n].chunks_exact(3).enumerate() {
        if !matches!(row[1], 0. | 1.) || !matches!(row[2], 0. | 1.) || (i > 0 && row[0] <= s[i - 1])
        {
            return -1;
        }
        s.push(row[0]);
        fixed.push(i == 0 || i + 1 == n || row[1] == 1.);
        if row[2] == 1. {
            let p = grid(row[0]);
            let side = road.side(i);
            road.banned[side].push((p - 10_000, p + 10_000));
        }
    }
    if road.banned.iter().map(Vec::len).sum::<usize>() >= MAX_SPAN {
        return 0;
    }
    for row in data[2 + 3 * n..].chunks_exact(3) {
        if !matches!(row[0], 0. | 1.) || row[1] > row[2] {
            return -1;
        }
        road.banned[row[0] as usize].push((grid(row[1]), grid(row[2])));
    }
    for bands in &mut road.banned {
        bands.sort_unstable();
        for (lo, hi) in core::mem::take(bands) {
            add(bands, lo, hi);
        }
    }
    if let Some((i, j, out)) = road.solve(&s, &fixed) {
        data[0] = i as f64;
        data[1] = j as f64;
        data[2..2 + out.len()].copy_from_slice(&out);
        out.len() as i32
    } else {
        0
    }
}
