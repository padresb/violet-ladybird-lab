//! CPU page surface only. The toolbar and keyboard keep physical screen coordinates.
pub fn point(physical: i32, scale: i32) -> i32 {
    physical.div_euclid(scale)
}

pub fn height(physical: u32, scale: u32) -> u32 {
    physical.div_ceil(scale)
}

// The destination spans just the area between toolbar and keyboard. Paint white
// where a previous frame is smaller, e.g. while a keyboard resize is in flight.
pub fn paint(dst: &mut [u32], pitch: usize, src: &[u32], width: usize, scale: usize) {
    let rows = src.len() / width;
    for (y, target) in dst.chunks_exact_mut(pitch).enumerate() {
        let row = y / scale;
        if row >= rows {
            target.fill(0xffffffff);
            continue;
        }
        let line = &src[row * width..(row + 1) * width];
        let used = (width * scale).min(pitch);
        if scale == 1 {
            target[..used].copy_from_slice(&line[..used]);
        } else {
            for (cols, &pixel) in target[..used].chunks_mut(scale).zip(line) {
                cols.fill(pixel);
            }
        }
        target[used..].fill(0xffffffff);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn doubles_only_page_pixels_and_crops_odd_heights() {
        let mut dst = [9; 20];
        paint(&mut dst[4..16], 4, &[1, 2, 3, 4], 2, 2);
        assert_eq!(&dst[..4], &[9; 4]);
        assert_eq!(&dst[4..16], &[1,1,2,2,1,1,2,2,3,3,4,4]);
        assert_eq!(&dst[16..], &[9; 4]);
        assert_eq!(height(3, 2), 2);
    }

    #[test]
    fn clips_and_clears_on_resize() {
        let mut dst = [0; 6];
        paint(&mut dst, 3, &[7, 8, 9, 10], 4, 1);
        assert_eq!(dst, [7,8,9,0xffffffff,0xffffffff,0xffffffff]);
        paint(&mut dst, 3, &[5], 1, 2);
        assert_eq!(dst, [5,5,0xffffffff,5,5,0xffffffff]);
    }

    #[test]
    fn page_tap_and_subpixel_drags_map_back_to_renderer() {
        assert_eq!((point(360,2), point(620-152,2)), (180,234));
        for scale in [1,2] {
            let dy: i32 = (0..23).map(|i| point(50+i,scale) - point(51+i,scale)).sum();
            assert_eq!(dy, point(50,scale) - point(73,scale));
            assert_eq!(point(719,scale) + 1, 720/scale);
        }
    }
}
