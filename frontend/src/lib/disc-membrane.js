// The live ribbon is a height field on the same polar grid as the
// wave solver. Shade its normals, then project just the annulus to Canvas.
import { discWaveHeight, WAVE_POINTS as N, RADIAL_STEPS as R } from './disc-wave.js';

const TAU = 2 * Math.PI;
const SUBDIVISIONS = 4;
const SAMPLES = R * SUBDIVISIONS;
const STRIDE = SAMPLES + 1;

// Keep the channel colour in the body and let highlights pick up white.
// The two views of the same buffer avoid per-pixel colour parsing.
function palette(rgb, light) {
    const tint = rgb.split(',').map(Number);
    const bytes = new Uint8ClampedArray(256 * 4);
    for (let i = 0; i < 256; i++) {
        const t = i / 255;
        const shade = Math.min(1, 0.22 + 1.55 * t);
        const gloss = Math.max(0, (t - 0.52) / 0.48);
        for (let c = 0; c < 3; c++) {
            bytes[4 * i + c] = tint[c] * shade + (255 - tint[c]) * gloss;
        }
        bytes[4 * i + 3] = 255 * (light ? 0.24 + 0.52 * t : 0.34 + 0.64 * t);
    }
    return new Uint32Array(bytes.buffer);
}

// Cache the screen-to-ring mapping until the disc changes size or theme.
function projection(size, base, reach) {
    const area = Math.PI * Math.abs((base + reach) ** 2 - base ** 2);
    const capacity = Math.ceil(area + TAU * size);
    const pixels = new Uint32Array(capacity);
    const angle = new Float32Array(capacity);
    const radius = new Float32Array(capacity);
    let count = 0;
    for (let y = 0; y < size; y++) {
        for (let x = 0; x < size; x++) {
            const dx = x + 0.5 - size / 2;
            const dy = y + 0.5 - size / 2;
            const r = (Math.sqrt(dx * dx + dy * dy) - base) / reach;
            if (r < 0 || r >= 1) continue;
            pixels[count] = y * size + x;
            angle[count] = ((Math.atan2(dx, -dy) / TAU + 1) % 1) * N;
            radius[count++] = r;
        }
    }
    return { pixels, angle, radius, count };
}

function mix(a, b, t) {
    return a + (b - a) * t;
}

function reflection(across, along, cos, sin, u) {
    // Two soft lights in opposite directions sweep across the sloping film.
    const nz = 1 / Math.sqrt(1 + across * across + along * along);
    const facing = (along * sin - across * cos) * nz;
    const key = Math.max(0, 0.8 * nz + 0.6 * facing);
    const fill = Math.max(0, 0.8 * nz - 0.6 * facing);
    return 0.22 + 0.22 * u + 0.13 * facing + 0.24 * (1 - nz)
        + 0.62 * key ** 32 + 0.45 * fill ** 24;
}

export function createDiscMembrane(base, reach, rgb, light) {
    const diameter = 2 * Math.max(base, base + reach);
    const size = Math.min(512, Math.ceil(diameter));
    const layer = document.createElement('canvas');
    layer.width = layer.height = size;
    const ctx = layer.getContext('2d');
    if (!ctx) return null;
    const image = ctx.createImageData(size, size);
    const output = new Uint32Array(image.data.buffer);
    const color = palette(rgb, light);
    const scale = size / diameter;
    const { pixels, angle, radius, count } = projection(size, base * scale, reach * scale);
    const span = Math.abs(reach) * scale;
    const edge = new Float32Array(N);
    const z = new Float32Array((R + 1) * N);
    const shade = new Float32Array(STRIDE * N);
    const arc = Math.abs(reach) * N / (TAU * base);

    return (target, wave, start = null) => {
        for (let i = 0; i < N; i++) {
            edge[i] = discWaveHeight(wave, i, 0, start);
            for (let row = 1; row < R; row++) {
                const u = row / R;
                const k = row * N + i;
                const arch = u * (1 - u) * (1 + 0.32 * wave.overtone[i]);
                z[k] = edge[i] * (arch + 0.32 * wave.surface[k]);
            }
        }
        for (let i = 0; i < N; i++) {
            const left = (i + N - 1) % N;
            const right = (i + 1) % N;
            const a = TAU * i / N + 0.65;
            const cos = Math.cos(a) * wave.direction;
            const sin = Math.sin(a);
            let prevAcross = 0, prevAlong = 0;
            for (let row = 0; row <= R; row++) {
                const k = row * N + i;
                const lo = row === 0 ? k : k - N;
                const hi = row === R ? k : k + N;
                const spacing = (hi - lo) / (R * N);
                const across = (z[hi] - z[lo]) / (spacing * Math.max(0.06, edge[i]));
                // Neighbours at the same row can be at different radii.
                const dr = (edge[right] - edge[left]) * row / R;
                const along = (z[row * N + right] - z[row * N + left] - across * dr) * arc / 2;
                // Interpolate normals before lighting to keep narrow glints
                // smooth as a wave travels between simulation rows.
                for (let j = row ? 1 : SUBDIVISIONS; j <= SUBDIVISIONS; j++) {
                    const r = (row - 1) * SUBDIVISIONS + j;
                    const t = j / SUBDIVISIONS;
                    shade[i * STRIDE + r] = reflection(mix(prevAcross, across, t),
                        mix(prevAlong, along, t), cos, sin, r / SAMPLES);
                }
                prevAcross = across;
                prevAlong = along;
            }
        }
        // Interpolate across the seam and soften the two subpixel edges.
        for (let p = 0; p < count; p++) {
            const i = Math.floor(angle[p]);
            const j = (i + 1) % N;
            const t = angle[p] - i;
            const width = mix(edge[i], edge[j], t);
            if (radius[p] >= width || (start !== null && angle[p] < start)) {
                output[pixels[p]] = 0;
                continue;
            }
            const u = radius[p] * SAMPLES / width;
            const row = Math.floor(u);
            const a = i * STRIDE + row;
            const b = j * STRIDE + row;
            const value = mix(mix(shade[a], shade[b], t), mix(shade[a + 1], shade[b + 1], t), u - row);
            output[pixels[p]] = color[Math.min(255, Math.round(255 * value))];
            const coverage = span * Math.min(radius[p], width - radius[p]);
            if (coverage < 1) image.data[pixels[p] * 4 + 3] *= coverage;
        }
        ctx.putImageData(image, 0, 0);
        target.drawImage(layer, -diameter / 2, -diameter / 2, diameter, diameter);
    };
}
