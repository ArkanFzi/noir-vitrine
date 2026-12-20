// Homography helpers — port 1:1 from lounge-app/src/render/surfaceGeometry.js.

pub type Quad = [[f64; 2]; 4];

#[derive(Clone, Copy, Debug)]
pub struct Coeffs {
    pub a: f64,
    pub b: f64,
    pub c: f64,
    pub d: f64,
    pub e: f64,
    pub f: f64,
    pub g: f64,
    pub h: f64,
}

pub fn quad_coefficients(quad: &Quad) -> Coeffs {
    let [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = *quad;
    let dx1 = x1 - x2;
    let dx2 = x3 - x2;
    let dx3 = x0 - x1 + x2 - x3;
    let dy1 = y1 - y2;
    let dy2 = y3 - y2;
    let dy3 = y0 - y1 + y2 - y3;
    let (a, b, c, d, e, f, g, h);
    if dx3.abs() < 1e-9 && dy3.abs() < 1e-9 {
        a = x1 - x0;
        b = x3 - x0;
        c = x0;
        d = y1 - y0;
        e = y3 - y0;
        f = y0;
        g = 0.0;
        h = 0.0;
    } else {
        let den = dx1 * dy2 - dx2 * dy1;
        g = (dx3 * dy2 - dx2 * dy3) / den;
        h = (dx1 * dy3 - dx3 * dy1) / den;
        a = x1 - x0 + g * x1;
        b = x3 - x0 + h * x3;
        c = x0;
        d = y1 - y0 + g * y1;
        e = y3 - y0 + h * y3;
        f = y0;
    }
    Coeffs { a, b, c, d, e, f, g, h }
}

/// Inverse homography: normalized screen point -> texture/element UV (0..1).
pub fn quad_to_uv(quad: &Quad, x: f64, y: f64) -> Option<(f64, f64)> {
    let Coeffs { a, b, c, d, e, f, g, h } = quad_coefficients(quad);
    let m00 = a - x * g;
    let m01 = b - x * h;
    let m10 = d - y * g;
    let m11 = e - y * h;
    let det = m00 * m11 - m01 * m10;
    if det.abs() < 1e-12 {
        return None;
    }
    let r0 = x - c;
    let r1 = y - f;
    let u = (r0 * m11 - m01 * r1) / det;
    let v = (m00 * r1 - r0 * m10) / det;
    Some((u, v))
}

/// Forward projection: UV -> normalized screen coordinate.
pub fn uv_to_quad(quad: &Quad, u: f64, v: f64) -> Option<(f64, f64)> {
    let Coeffs { a, b, c, d, e, f, g, h } = quad_coefficients(quad);
    let den = g * u + h * v + 1.0;
    if den.abs() < 1e-12 {
        return None;
    }
    Some(((a * u + b * v + c) / den, (d * u + e * v + f) / den))
}

/// Inverse 3x3 matrix (row-major) for GPU use: screen normalized -> UV.
/// Forward homogeneous matrix maps (u,v,1) -> (x,y,1):
///   [a b c; d e f; g h 1]
pub fn inverse_homography_rows(quad: &Quad) -> [[f32; 4]; 3] {
    let Coeffs { a, b, c, d, e, f: ff, g, h } = quad_coefficients(quad);
    let m = [[a, b, c], [d, e, ff], [g, h, 1.0]];
    let det = m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
    let inv_det = if det.abs() < 1e-12 { 0.0 } else { 1.0 / det };
    let r = [
        [
            (m[1][1] * m[2][2] - m[1][2] * m[2][1]) * inv_det,
            (m[0][2] * m[2][1] - m[0][1] * m[2][2]) * inv_det,
            (m[0][1] * m[1][2] - m[0][2] * m[1][1]) * inv_det,
        ],
        [
            (m[1][2] * m[2][0] - m[1][0] * m[2][2]) * inv_det,
            (m[0][0] * m[2][2] - m[0][2] * m[2][0]) * inv_det,
            (m[0][2] * m[1][0] - m[0][0] * m[1][2]) * inv_det,
        ],
        [
            (m[1][0] * m[2][1] - m[1][1] * m[2][0]) * inv_det,
            (m[0][1] * m[2][0] - m[0][0] * m[2][1]) * inv_det,
            (m[0][0] * m[1][1] - m[0][1] * m[1][0]) * inv_det,
        ],
    ];
    [
        [r[0][0] as f32, r[0][1] as f32, r[0][2] as f32, 0.0],
        [r[1][0] as f32, r[1][1] as f32, r[1][2] as f32, 0.0],
        [r[2][0] as f32, r[2][1] as f32, r[2][2] as f32, 0.0],
    ]
}

pub fn hit_quad(quad: &Quad, nx: f64, ny: f64) -> bool {
    match quad_to_uv(quad, nx, ny) {
        Some((u, v)) => (0.0..=1.0).contains(&u) && (0.0..=1.0).contains(&v),
        None => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const TV: Quad = [
        [0.65655, 0.298758],
        [0.88512, 0.280108],
        [0.873824, 0.521172],
        [0.65287, 0.491544],
    ];

    #[test]
    fn roundtrip_center() {
        let (x, y) = uv_to_quad(&TV, 0.5, 0.5).unwrap();
        let (u, v) = quad_to_uv(&TV, x, y).unwrap();
        assert!((u - 0.5).abs() < 1e-9);
        assert!((v - 0.5).abs() < 1e-9);
    }

    #[test]
    fn corners_hit() {
        for (u, v) in [(0.02, 0.02), (0.98, 0.02), (0.98, 0.98), (0.02, 0.98)] {
            let (x, y) = uv_to_quad(&TV, u, v).unwrap();
            assert!(hit_quad(&TV, x, y));
        }
        assert!(!hit_quad(&TV, 0.1, 0.1));
    }

    #[test]
    fn inverse_matrix_matches() {
        let rows = inverse_homography_rows(&TV);
        let (x, y) = uv_to_quad(&TV, 0.25, 0.75).unwrap();
        let p = [x as f32, y as f32, 1.0f32];
        let uvw = [
            rows[0][0] * p[0] + rows[0][1] * p[1] + rows[0][2],
            rows[1][0] * p[0] + rows[1][1] * p[1] + rows[1][2],
            rows[2][0] * p[0] + rows[2][1] * p[1] + rows[2][2],
        ];
        assert!((uvw[0] / uvw[2] - 0.25).abs() < 1e-4);
        assert!((uvw[1] / uvw[2] - 0.75).abs() < 1e-4);
    }
}
