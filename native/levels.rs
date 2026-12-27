//! PB16. Explicit stair links only. Never pair nearby stair text, crossing flights,
//! or equal XY coordinates on different storeys. All outputs are draft records.
use super::input_addr;

const NF: usize = 128;
const NS: usize = 2_000;
const NL: usize = 512;
// Record strides in f64 words. Input IDs are local to this request.
const FLOOR: usize = 4;
const SITE: usize = 10;
const LINK: usize = 3;
const NO_LAYER: u32 = 1;
const DUPLICATE: u32 = 2;
const FORBIDDEN: u32 = 4;
const BAD_ROLE: u32 = 8;
const NO_PAIR: u32 = 16;
const MULTIPLE: u32 = 32;
const BAD_STOREY: u32 = 64;
const OTHER_BUILDING: u32 = 128;
const OTHER_STAIR: u32 = 256;
const UNKNOWN_POINT: u32 = 512;
const FACE: u32 = 1024;
const WALK: u32 = 2048;
const RECOVERY: u32 = 4096;
const INFERRED: u32 = 8192;
const WALK_FAILED: u32 = 16384;
const NO_FACE: u32 = 32768;
const RECOVERY_FAILED: u32 = 65536;
// Floor-level gaps use a separate namespace.
const NO_FIRST: u32 = 1;
const NO_MIDDLE: u32 = 2;
const NO_LOWER: u32 = 4;
const NO_UPPER: u32 = 8;
const NO_ORDER: u32 = 16;

#[derive(Default, Copy, Clone)]
struct Site {
    floor: usize, kind: u8, x: f64, y: f64, declared: u8, tests: u8, flight: usize,
    usage: u16, role: u8, flags: u32,
}

#[derive(Copy, Clone, Default)]
struct Layer {
    asset: usize, level: i32, count: usize, min: [f64; 2], max: [f64; 2],
    lower: bool, upper: bool, middle: bool, exits: usize,
}

impl Layer {
    fn add(&mut self, s: &Site) {
        let p = [s.x, s.y];
        if self.count == 0 {
            self.min = p;
            self.max = p;
        }
        self.count += 1;
        for i in 0..2 {
            self.min[i] = self.min[i].min(p[i]);
            self.max[i] = self.max[i].max(p[i]);
        }
        self.exits += usize::from(s.kind == 3);
    }

    fn middle_score(&self, s: &Site) -> Option<f64> {
        // A point must lie strictly inside the sampled site extents. No new
        // coordinates are invented if only perimeter or stair points exist.
        if self.count < 3 || s.kind != 1 || s.flags != 0 || s.declared != 0 {
            return None;
        }
        let mut d2 = 0.;
        for (i, p) in [s.x, s.y].into_iter().enumerate() {
            if p <= self.min[i] || p >= self.max[i] {
                return None;
            }
            d2 += (p - (self.min[i] + self.max[i]) * 0.5).powi(2);
        }
        Some(d2)
    }
}

fn integer(x: f64, max: usize) -> Option<usize> {
    let v = x as usize;
    (x == v as f64 && v <= max).then_some(v)
}

// Floor index 0 denotes panorama, real layers are one-based. Unknown IDs
// use nf+1 or ns+1 and are reported, never assigned to a neighbouring layer.
fn evaluate(buf: &mut [f64], nf: usize, ns: usize) -> Option<()> {
    let (layers, rest) = buf.split_at_mut(nf * FLOOR);
    let (sites, links) = rest.split_at_mut(ns * SITE);
    let mut floors = [Layer::default(); NF + 1];
    let mut points = [Site::default(); NS + 1];
    for (i, row) in layers.chunks_exact(FLOOR).enumerate() {
        let asset = integer(row[0], NF)?;
        let level = row[1] as i32;
        if asset == 0 || row[1] != level as f64 || !(-999..=999).contains(&level) {
            return None;
        }
        floors[i+1].asset = asset;
        floors[i+1].level = level;
    }

    let mut addresses = [(0_usize, 0_i64, 0_i64, 0_usize); NS];
    for (i, row) in sites.chunks_exact(SITE).enumerate() {
        let p = &mut points[i];
        p.floor = integer(row[0], nf + 1)?;
        p.kind = integer(row[1], 4)? as u8;
        p.x = row[2];
        p.y = row[3];
        if [p.x, p.y].iter().any(|x| !x.is_finite() || x.abs() > 1e7) {
            return None;
        }
        p.declared = integer(row[4], 3)? as u8;
        if integer(row[5], 1)? != 0 {
            p.flags |= FORBIDDEN;
        }
        p.tests = integer(row[6], 255)? as u8;
        // A failed check is stronger evidence than an unmeasured field.
        if matches!(p.kind, 1 | 2) {
            if p.tests & 32 != 0 { p.flags |= WALK_FAILED; }
            if p.tests & 64 != 0 { p.flags |= NO_FACE; }
            if p.kind == 1 && p.tests & 128 != 0 { p.flags |= RECOVERY_FAILED; }
        }
        p.flight = integer(row[7], NS)?;
        if (p.floor == 0) != (p.kind == 0) || p.floor > nf
            || (p.floor > 0 && floors[p.floor].level == 0) {
            p.flags |= NO_LAYER;
        }
        if !matches!((p.declared, p.kind), (0, _) | (1 | 2, 2) | (3, 1)) {
            p.flags |= BAD_ROLE;
        }
        addresses[i] = (p.floor, (p.x * 1e6).round() as i64, (p.y * 1e6).round() as i64, i);
    }
    addresses[..ns].sort_unstable();
    for pair in addresses[..ns].windows(2) {
        let [(f, x, y, i), (g, u, v, j)] = pair else { return None };
        if (f, x, y) == (g, u, v) {
            points[*i].flags |= DUPLICATE;
            points[*j].flags |= DUPLICATE;
        }
    }
    for row in links.chunks_exact(LINK) {
        for &word in &row[..2] {
            let idx = integer(word, ns)?;
            points[idx].usage += 1;
        }
    }
    for row in links.chunks_exact_mut(LINK) {
        let (i, j) = (row[0] as usize, row[1] as usize);
        let a = points[i];
        let b = points[j];
        let mut issues = 0;
        if i == ns || j == ns {
            issues |= UNKNOWN_POINT;
        }
        if a.usage > 1 || b.usage > 1 {
            issues |= MULTIPLE;
        }
        if a.kind != 2 || b.kind != 2 || !matches!(a.declared, 0|1) || !matches!(b.declared, 0|2) {
            issues |= BAD_ROLE;
        }
        if a.flight != b.flight {
            issues |= OTHER_STAIR;
        }
        if a.floor == 0 || b.floor == 0 || a.floor > nf || b.floor > nf {
            issues |= NO_LAYER;
        } else {
            let (lo, hi) = (floors[a.floor], floors[b.floor]);
            if lo.asset != hi.asset {
                issues |= OTHER_BUILDING;
            }
            let adjacent = if lo.level == -1 { 1 } else { lo.level + 1 };
            if lo.level == 0 || hi.level == 0 || hi.level != adjacent {
                issues |= BAD_STOREY;
            }
        }
        issues |= (a.flags | b.flags) & (NO_LAYER | DUPLICATE | FORBIDDEN | BAD_ROLE | WALK_FAILED | NO_FACE);
        row[2] = issues as f64;
        if issues == 0 {
            points[i].role = 1;
            points[j].role = 2;
        } else {
            points[i].flags |= issues;
            points[j].flags |= issues;
        }
    }

    for p in &mut points[..ns] {
        if p.kind == 2 && p.role == 0 { p.flags |= NO_PAIR; }
        if p.floor == 0 || p.floor > nf || p.flags != 0 { continue; }
        let layer = &mut floors[p.floor];
        layer.add(p);
        if p.declared == 3 { p.role = 3; }
        match p.role {
            1 => layer.lower = true,
            2 => layer.upper = true,
            3 => layer.middle = true,
            _ => {}
        }
    }
    for (i, row) in layers.chunks_exact_mut(FLOOR).enumerate() {
        let layer = &mut floors[i+1];
        if !layer.middle && layer.level != 0 {
            let best = points[..ns].iter().enumerate()
                .filter(|(_, p)| p.floor == i+1)
                .filter_map(|(n, p)| layer.middle_score(p).map(|d| (n, d)))
                .min_by(|a, b| a.1.total_cmp(&b.1));
            if let Some((n, _)) = best {
                points[n].role = 3;
                layer.middle = true;
            }
        }
        let current = *layer;
        let same = |f: &&Layer| f.asset == current.asset;
        let group = floors[1..=nf].iter().filter(same);
        let mut flags = 0;
        if !group.clone().any(|f| f.level == 1) { flags |= NO_FIRST; }
        if !current.middle { flags |= NO_MIDDLE; }
        if !current.lower && group.clone().any(|f| f.level > current.level) { flags |= NO_LOWER; }
        if !current.upper && group.clone().any(|f| f.level < current.level) { flags |= NO_UPPER; }
        if current.level == 0 { flags |= NO_ORDER; }
        row[2] = flags as f64;
        row[3] = current.exits as f64;
    }
    for (row, p) in sites.chunks_exact_mut(SITE).zip(&mut points[..ns]) {
        if p.role != 0 {
            if p.tests & 16 == 0 { p.flags |= FACE; }
            if p.tests & 7 != 7 { p.flags |= WALK; }
            if p.role == 3 && p.tests & 8 == 0 { p.flags |= RECOVERY; }
            if p.role != p.declared { p.flags |= INFERRED; }
        }
        row[8] = p.role as f64;
        row[9] = p.flags as f64;
    }
    Some(())
}

#[no_mangle]
pub extern "C" fn levels_run(nf: usize, ns: usize, nl: usize) -> i32 {
    if nf > NF || ns > NS || nl > NL { return -1; }
    // SAFETY: 22048 words at most, no imports or shared linear memory.
    let n = nf * FLOOR + ns * SITE + nl * LINK;
    let buf = unsafe { core::slice::from_raw_parts_mut(input_addr(), n) };
    if evaluate(buf, nf, ns).is_some() { 0 } else { -1 }
}
