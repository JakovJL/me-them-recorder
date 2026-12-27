// Cached material of the conversation disc. All radii are fractions of
// half the canvas. Only the reflection turns, never the scale or the clock.
const TAU = Math.PI * 2;
const TOP = -Math.PI / 2;
export const EDGE = 0.9;
export const LABEL = 0.385;

function layer(px) {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = px;
    const ctx = canvas.getContext('2d');
    ctx?.translate(px / 2, px / 2);
    return ctx;
}

function ring(c, radius, width, ink, opacity = 1) {
    c.beginPath();
    c.arc(0, 0, radius, 0, TAU);
    c.lineWidth = width;
    c.strokeStyle = ink;
    c.globalAlpha = opacity;
    c.stroke();
}

// Two opposing reflections, each split into a soft fan and a narrow glint.
function reflection(c, angle, peak) {
    const light = c.createConicGradient(angle, 0, 0);
    for (const half of [0, 0.5]) {
        for (const [stop, power] of [[0, 0], [0.055, 0.32], [0.074, 1],
            [0.082, 0.44], [0.106, 0.13], [0.128, 0.26], [0.18, 0]]) {
            light.addColorStop(half + stop, `rgba(255, 249, 235, ${peak * power})`);
        }
    }
    return light;
}

export function buildDiscPlate(px, dpr, colors, compact) {
    const c = layer(px);
    if (!c) return null;
    const W = px / 2;
    const { light, text, dim, border, bg, elev, elev2 } = colors;
    const edge = EDGE * W;
    const inner = (LABEL + 0.021) * W;
    const outer = (EDGE - (compact ? 0.04 : 0.052)) * W;
    const ink = light ? 'rgba(57, 48, 34, 0.22)' : 'rgba(0, 0, 0, 0.64)';

    c.save();
    c.shadowColor = ink;
    c.shadowBlur = W * 0.078;
    c.shadowOffsetY = W * 0.038;
    const body = c.createRadialGradient(0, -W * 0.25, 0, 0, 0, edge);
    body.addColorStop(0, elev2);
    body.addColorStop(0.57, elev);
    body.addColorStop(1, bg);
    c.fillStyle = body;
    c.beginPath();
    c.arc(0, 0, edge, 0, TAU);
    c.fill();
    c.restore();

    // Alternate banks of densely cut grooves with wider lead-out spaces.
    // The pitch has a device-pixel floor to keep small discs free of moiré.
    const pitch = Math.max(2.4, W * 0.012);
    const wax = (inner + outer) / 2;
    ring(c, wax, outer - inner, ink, light ? 0.16 : 0.42);
    for (let r = inner + pitch, i = 0; r < outer - 1; r += pitch, i++) {
        const band = i % 9;
        if (band === 8) continue;
        ring(c, r, pitch * 0.40, text, band === 0 ? 0.12 : 0.045 + (i % 3) * 0.012);
        ring(c, r + pitch * 0.45, pitch * 0.45, ink, 0.57);
    }

    let sheen = null;
    if (c.createConicGradient) {
        ring(c, wax, outer - inner, reflection(c, -2.72, light ? 0.82 : 0.16));
        if (!compact) {
            const shine = layer(px);
            if (shine) {
                const fan = reflection(shine, -1.03, light ? 0.95 : 0.21);
                ring(shine, wax, outer - inner, fan, 0.42);
                for (let r = inner + pitch; r < outer; r += pitch) {
                    ring(shine, r, pitch * 0.42, fan);
                }
                sheen = shine.canvas;
            }
        }
    }

    // Machined lips catch light above and fall into shadow below.
    const bevel = c.createLinearGradient(-W * 0.36, -edge, W * 0.36, edge);
    bevel.addColorStop(0, dim);
    bevel.addColorStop(0.4, border);
    bevel.addColorStop(0.68, bg);
    bevel.addColorStop(1, dim);
    ring(c, edge - dpr, 2 * dpr, ink);
    ring(c, edge, dpr, bevel, 0.85);
    if (!compact) {
        ring(c, outer, dpr, dim, 0.28);
        ring(c, outer + 1.4 * dpr, 1.5 * dpr, ink);
        ring(c, inner, 1.5 * dpr, bevel, 0.75);
        ring(c, inner - 1.6 * dpr, 2 * dpr, ink);
    }

    // A fixed minute scale recessed into the rim.
    c.strokeStyle = dim;
    for (let i = 0; i < 60; i += compact ? 15 : 1) {
        const a = TOP + (TAU * i) / 60;
        const major = i % 5 === 0;
        const quarter = i % 15 === 0;
        c.globalAlpha = quarter ? 1 : major ? 0.78 : 0.42;
        c.lineWidth = dpr * (quarter ? 1.8 : major ? 1.25 : 1);
        const from = edge - W * (compact ? 0.09 : quarter ? 0.043 : major ? 0.034 : 0.024);
        const to = edge - W * 0.01;
        c.beginPath();
        c.moveTo(Math.cos(a) * from, Math.sin(a) * from);
        c.lineTo(Math.cos(a) * to, Math.sin(a) * to);
        c.stroke();
    }
    return { base: c.canvas, sheen };
}
