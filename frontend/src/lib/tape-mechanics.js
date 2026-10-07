// A continuous Archimedean ribbon, including the changing exposed span.
// The decorative transport clock never represents transcription progress.
export const CORE = 14;
export const TAPE_WIDTH = 1.8;
export const PACK_PITCH = 2.2;
export const CAPSTAN_R = 3.25;
export const PINCH_R = 6.5;
export const CASSETTE_PERIOD = 6.85;
let stockCache = { width: 0, states: new Map() };

export function clamp01(v) {
    return Math.max(0, Math.min(1, v));
}

export function smooth(v) {
    v = clamp01(v);
    return v * v * (3 - 2 * v);
}

/** Motion-blur factor for a rotating detail: 1 while its per-paint rotation
 * stays clearly below the pattern's aliasing threshold (half the repeat
 * period), reaching 0 at that threshold. Fast periodic parts then read as
 * blur instead of false slow or reversed rotation (the wagon-wheel artifact). */
export function rotationFade(delta, halfPeriod) {
    const d = Math.abs(delta);
    if (d <= 0.6 * halfPeriod) return 1;
    if (d >= halfPeriod) return 0;
    return (halfPeriod - d) / (0.4 * halfPeriod);
}

export function lerp(a, b, t) {
    return a + (b - a) * t;
}

export function geom(W) {
    let cx = W / 2;
    let dx = Math.min(W * 0.28, 180);
    let lx = cx - dx,
        rx = cx + dx;
    let R = Math.max(34, Math.min(80, W * 0.1175));
    let cy = 102,
        pinchY = 204,
        pinchDX = Math.max(32, Math.min(48, W * 0.07));
    return {
        W: W,
        cx: cx,
        lx: lx,
        rx: rx,
        R: R,
        cy: cy,
        pinchY: pinchY,
        pinchDX: pinchDX,
        rollLX: lx + R * 0.35,
        rollRX: rx - R * 0.35,
        rollY: 188,
        guideLX: cx - pinchDX,
        guideRX: cx + pinchDX,
        guideY: 190,
        rollerR: 8 + TAPE_WIDTH / 2,
        guideR: 3.5 + TAPE_WIDTH / 2,
    };
}

export function motorIntegral(t, start, end, accelerating) {
    let x = clamp01((t - start) / (end - start));
    let ease = x * x * x - 0.5 * x * x * x * x;
    return (end - start) * (accelerating ? ease : x - ease);
}

export function tangent(a, b, side, branch) {
    let dx = b.x - a.x,
        dy = b.y - a.y,
        d = Math.hypot(dx, dy);
    let h = (a.r - side * b.r) / d,
        z = Math.sqrt(Math.max(0, 1 - h * h));
    let ux = dx / d,
        uy = dy / d,
        nx = ux * h - branch * uy * z,
        ny = uy * h + branch * ux * z;
    return {
        a: { x: a.x + a.r * nx, y: a.y + a.r * ny },
        b: { x: b.x + side * b.r * nx, y: b.y + side * b.r * ny },
    };
}

export function arcPoints(points, c, from, to, direction) {
    let a = Math.atan2(from.y - c.y, from.x - c.x);
    let b = Math.atan2(to.y - c.y, to.x - c.x),
        delta = b - a;
    if (direction > 0) {
        while (delta < 0) delta += Math.PI * 2;
    } else {
        while (delta > 0) delta -= Math.PI * 2;
    }
    let steps = Math.max(1, Math.ceil(Math.abs(delta) / 0.12));
    for (let i = 1; i <= steps; i++) {
        let angle = a + (delta * i) / steps;
        points.push({ x: c.x + c.r * Math.cos(angle), y: c.y + c.r * Math.sin(angle) });
    }
}

export function leftTape(g, radius) {
    // The spiral has radial pitch. Its tangent is not the tangent to a circle
    // of the same outer radius: solve the true peel direction before routing.
    let pitch = PACK_PITCH / (2 * Math.PI),
        effective = (radius * radius) / Math.hypot(radius, pitch);
    let reel = { x: g.lx, y: g.cy, r: effective };
    let outer = { x: g.rollLX, y: g.rollY, r: g.rollerR };
    let inner = { x: g.guideLX, y: g.guideY, r: g.guideR };
    let head = { x: g.cx - 11, y: g.pinchY, r: 0 };
    let first = tangent(reel, outer, 1, 1);
    let exitAngle = Math.atan2(first.a.y - g.cy, first.a.x - g.lx) - Math.atan2(pitch, radius);
    first.a = { x: g.lx + radius * Math.cos(exitAngle), y: g.cy + radius * Math.sin(exitAngle) };
    let middle = tangent(outer, inner, -1, 1);
    let last = tangent(inner, head, 1, -1);
    let pts = [first.a, first.b];
    arcPoints(pts, outer, first.b, middle.a, -1);
    pts.push(middle.b);
    arcPoints(pts, inner, middle.b, last.a, 1);
    pts.push(last.b);
    return pts;
}

export function buildPts(g, rs, rd) {
    let left = leftTape(g, rs),
        right = leftTape(g, rd)
            .reverse()
            .map(function (p) {
                return { x: g.W - p.x, y: p.y };
            });
    return left.concat(right);
}

export function spiralPrimitive(radius) {
    let a = PACK_PITCH / (2 * Math.PI),
        h = Math.hypot(radius, a);
    return (radius * h + a * a * Math.log(radius + h)) / (2 * a);
}

export function stockLength(radius) {
    return spiralPrimitive(radius) - spiralPrimitive(CORE);
}

export function bridgeLength(g, rs, rd) {
    let lengths = pathLen(buildPts(g, rs, rd));
    return lengths[lengths.length - 1];
}

export function tapePrefixAt(g, radius) {
    let points = leftTape(g, radius),
        lengths = pathLen(points);
    let tail = points[points.length - 2],
        end = points[points.length - 1];
    // Material distance from the source peel to the capstan contact.
    return lengths[lengths.length - 1] + 22 + Math.hypot(end.x - tail.x, end.y - tail.y) / 2;
}

export function driveGeometry(g, engage) {
    let points = leftTape(g, CORE),
        last = points[points.length - 1],
        before = points[points.length - 2];
    let a = { x: g.W - last.x, y: last.y },
        b = { x: g.W - before.x, y: before.y };
    let length = Math.hypot(b.x - a.x, b.y - a.y),
        v = { x: (b.x - a.x) / length, y: (b.y - a.y) / length };
    let n = { x: -v.y, y: v.x },
        contact = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    let capstan = {
        x: contact.x - n.x * (CAPSTAN_R + TAPE_WIDTH / 2),
        y: contact.y - n.y * (CAPSTAN_R + TAPE_WIDTH / 2),
    };
    let engagedPinch = {
        x: contact.x + n.x * (PINCH_R + TAPE_WIDTH / 2),
        y: contact.y + n.y * (PINCH_R + TAPE_WIDTH / 2),
    };
    let pivot = { x: engagedPinch.x - 4, y: 226 },
        angle = (1 - clamp01(engage)) * 0.65;
    let dx = engagedPinch.x - pivot.x,
        dy = engagedPinch.y - pivot.y;
    let pinch = {
        x: pivot.x + dx * Math.cos(angle) - dy * Math.sin(angle),
        y: pivot.y + dx * Math.sin(angle) + dy * Math.cos(angle),
    };
    return {
        v: v,
        n: n,
        contact: contact,
        capstan: capstan,
        engagedPinch: engagedPinch,
        pinch: pinch,
        pivot: pivot,
    };
}

export function cassetteOutline(g) {
    let sx = g.lx - g.R - 14,
        sy = g.cy - g.R - 14,
        right = g.rx + g.R + 14,
        bottom = 216,
        r = 16;
    let drive = driveGeometry(g, 1),
        headLeft = g.cx - 22,
        headTop = g.pinchY - 6;
    let driveLeft = Math.min(g.cx + 22, drive.capstan.x - CAPSTAN_R - 2);
    let driveRight = drive.engagedPinch.x + PINCH_R + 2,
        driveTop = drive.capstan.y - CAPSTAN_R - 2;
    return (
        'M' +
        (sx + r) +
        ' ' +
        sy +
        ' H' +
        (right - r) +
        ' Q' +
        right +
        ' ' +
        sy +
        ' ' +
        right +
        ' ' +
        (sy + r) +
        ' V' +
        (bottom - r) +
        ' Q' +
        right +
        ' ' +
        bottom +
        ' ' +
        (right - r) +
        ' ' +
        bottom +
        ' H' +
        driveRight +
        ' V' +
        driveTop +
        ' H' +
        driveLeft +
        ' V' +
        headTop +
        ' H' +
        headLeft +
        ' V' +
        bottom +
        ' H' +
        (sx + r) +
        ' Q' +
        sx +
        ' ' +
        bottom +
        ' ' +
        sx +
        ' ' +
        (bottom - r) +
        ' V' +
        (sy + r) +
        ' Q' +
        sx +
        ' ' +
        sy +
        ' ' +
        (sx + r) +
        ' ' +
        sy +
        ' Z'
    );
}

export function stockAt(g, fraction) {
    if (stockCache.width !== g.W) {
        stockCache = { width: g.W, states: new Map() };
    }
    let key = clamp01(fraction);
    if (stockCache.states.has(key)) return stockCache.states.get(key);
    let maxRadius = g.R - 8,
        capacity = stockLength(maxRadius);
    let total = capacity + bridgeLength(g, maxRadius, CORE);
    let initialPrefix = tapePrefixAt(g, maxRadius),
        fullTravel = capacity + initialPrefix - tapePrefixAt(g, CORE);
    let travel = fullTravel * key,
        low = CORE,
        high = maxRadius;
    // A constant-speed capstan controls actual transport. Changing exposed
    // tape length must not silently change its speed or material position.
    for (let si = 0; si < 23; si++) {
        let sourceMid = (low + high) / 2;
        let moved = capacity - stockLength(sourceMid) + initialPrefix - tapePrefixAt(g, sourceMid);
        if (moved > travel) low = sourceMid;
        else high = sourceMid;
    }
    let rs = key === 0 ? maxRadius : key === 1 ? CORE : (low + high) / 2,
        remaining = stockLength(rs);
    low = CORE;
    high = maxRadius;
    // The exposed span changes length as the two tangent points move. Include
    // it in the same material budget instead of making that tape disappear.
    for (let i = 0; i < 23; i++) {
        let mid = (low + high) / 2;
        if (stockLength(mid) + bridgeLength(g, rs, mid) < total - remaining) low = mid;
        else high = mid;
    }
    let rd = key === 0 ? CORE : key === 1 ? maxRadius : (low + high) / 2,
        span = bridgeLength(g, rs, rd);
    let result = {
        s: rs,
        d: rd,
        source: remaining,
        destination: stockLength(rd),
        span: span,
        total: total,
        travel: travel,
        full: fullTravel,
    };
    // Cache stationary frames (idle, parked old cassette, finished result).
    if (key === 0 || key === 1) stockCache.states.set(key, result);
    return result;
}

export function spiralPack(radius, exitAngle, hand) {
    let a = PACK_PITCH / (2 * Math.PI),
        sweep = (radius - CORE) / a;
    let steps = Math.max(1, Math.ceil(sweep / 0.12)),
        pts = [],
        gradients = [],
        dr = (radius - CORE) / steps;
    for (let i = 0; i <= steps; i++) {
        let r = CORE + ((radius - CORE) * i) / steps;
        let angle = exitAngle + (hand * (radius - r)) / a;
        pts.push({ x: r * Math.cos(angle), y: r * Math.sin(angle) });
        gradients.push({
            x: dr * (Math.cos(angle) + ((hand * r) / a) * Math.sin(angle)),
            y: dr * (Math.sin(angle) - ((hand * r) / a) * Math.cos(angle)),
        });
    }
    return { points: pts, gradients: gradients, angle: exitAngle + (hand * (radius - CORE)) / a };
}

export function pathFrom(pts) {
    let d = 'M' + pts[0].x.toFixed(2) + ' ' + pts[0].y.toFixed(2);
    for (let i = 1; i < pts.length; i++) {
        d += ' L' + pts[i].x.toFixed(2) + ' ' + pts[i].y.toFixed(2);
    }
    return d;
}

export function pathLen(pts) {
    let L = [0];
    for (let i = 1; i < pts.length; i++) {
        let dx = pts[i].x - pts[i - 1].x,
            dy = pts[i].y - pts[i - 1].y;
        L.push(L[i - 1] + Math.sqrt(dx * dx + dy * dy));
    }
    return L;
}

function appendPackPath(d, pack, cx, cy, reverse) {
    const pts = reverse ? pack.points.slice().reverse() : pack.points;
    const gradients = reverse
        ? pack.gradients
              .slice()
              .reverse()
              .map((p) => ({ x: -p.x, y: -p.y }))
        : pack.gradients;
    const pair = (p) => `${(p.x + cx).toFixed(3)} ${(p.y + cy).toFixed(3)}`;
    if (!d) d = 'M' + pair(pts[0]);
    for (let i = 1; i < pts.length; i++) {
        const p = pts[i - 1],
            q = pts[i],
            a = gradients[i - 1],
            b = gradients[i];
        d +=
            ' C' +
            pair({ x: p.x + a.x / 3, y: p.y + a.y / 3 }) +
            ' ' +
            pair({ x: q.x - b.x / 3, y: q.y - b.y / 3 }) +
            ' ' +
            pair(q);
    }
    return d;
}

export function edgePoints(pts) {
    return pts.map(function (p, i) {
        let a = pts[Math.max(0, i - 1)],
            b = pts[Math.min(pts.length - 1, i + 1)];
        let dx = b.x - a.x,
            dy = b.y - a.y,
            len = Math.hypot(dx, dy) || 1;
        let offset = TAPE_WIDTH / 2 - 0.3;
        return { x: p.x - (dy / len) * offset, y: p.y + (dx / len) * offset };
    });
}

export function ribbonAt(g, stock) {
    let span = buildPts(g, stock.s, stock.d),
        left = span[0],
        right = span[span.length - 1];
    let source = spiralPack(stock.s, Math.atan2(left.y - g.cy, left.x - g.lx), 1);
    let destination = spiralPack(stock.d, Math.atan2(right.y - g.cy, right.x - g.rx), -1);
    let d = appendPackPath('', source, g.lx, g.cy, false);
    for (let i = 1; i < span.length; i++)
        d += ' L' + span[i].x.toFixed(3) + ' ' + span[i].y.toFixed(3);
    d = appendPackPath(d, destination, g.rx, g.cy, true);
    let pts = source.points
        .map(function (p) {
            return { x: p.x + g.lx, y: p.y + g.cy };
        })
        .concat(
            span.slice(1),
            destination.points
                .slice()
                .reverse()
                .slice(1)
                .map(function (p) {
                    return { x: p.x + g.rx, y: p.y + g.cy };
                }),
        );
    return { d: d, points: pts, source: source, destination: destination };
}

export function reelAngles(g, stock) {
    let firstLeft = leftTape(g, g.R - 8)[0],
        firstRight = leftTape(g, CORE)[0];
    let left = leftTape(g, stock.s)[0],
        right = leftTape(g, stock.d)[0];
    let initialLeft =
        Math.atan2(firstLeft.y - g.cy, firstLeft.x - g.lx) +
        ((g.R - 8 - CORE) * 2 * Math.PI) / PACK_PITCH;
    let initialRight = Math.atan2(firstRight.y - g.cy, g.lx - firstRight.x);
    return {
        source:
            Math.atan2(left.y - g.cy, left.x - g.lx) +
            ((stock.s - CORE) * 2 * Math.PI) / PACK_PITCH -
            initialLeft,
        destination:
            Math.atan2(right.y - g.cy, g.lx - right.x) -
            ((stock.d - CORE) * 2 * Math.PI) / PACK_PITCH -
            initialRight,
    };
}

export function randomizedSkins(seed) {
    let next = function () {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        return seed / 4294967296;
    };
    let skins = [
        {
            type: 'ribbed',
            spokes: 3,
            vents: 6,
            ribs: 5,
            finish: 8,
            cross: false,
            extraBolt: true,
            plate: 'plain',
        },
        {
            type: 'radial',
            spokes: 6,
            vents: 8,
            ribs: 3,
            finish: 20,
            cross: true,
            extraBolt: false,
            plate: 'recessed',
        },
        {
            type: 'braced',
            spokes: 4,
            vents: 12,
            ribs: 7,
            finish: 14,
            cross: false,
            extraBolt: true,
            plate: 'bolted',
        },
    ];
    for (let i = skins.length - 1; i > 0; i--) {
        let j = Math.floor(next() * (i + 1)),
            swap = skins[i];
        skins[i] = skins[j];
        skins[j] = swap;
    }
    return skins.map(function (skin) {
        return Object.assign({}, skin, {
            boltAngle: next() * Math.PI,
            stamp: Math.floor(next() * 3),
            grain: next() * 0.15 + 0.25,
        });
    });
}

export function hubSocket() {
    let d = '';
    // The common six-lug drive interface is unchanged across all face designs.
    for (let i = 0; i < 24; i++) {
        let angle = (i * Math.PI) / 12,
            r = i % 4 < 2 ? 7.2 : 4.8;
        d +=
            (i ? ' L' : 'M') +
            (r * Math.cos(angle)).toFixed(2) +
            ' ' +
            (r * Math.sin(angle)).toFixed(2);
    }
    return d + ' Z';
}

/** Pinch/head engagement as a pure function of the local cycle time. */
export function engageAt(local) {
    if (local < 4.9) return 1;
    if (local < 5.15) return 1 - smooth((local - 4.9) / 0.25);
    if (local < 6.55) return 0;
    return smooth((local - 6.55) / 0.3);
}

/** An unbounded series of complete cassette exchanges. */
export function transportAt(seconds) {
    const time = Math.max(0, Number(seconds) || 0);
    const cycle = Math.floor(time / CASSETTE_PERIOD);
    const local = time - cycle * CASSETTE_PERIOD;
    const motor =
        local < 0.8
            ? smooth(local / 0.8)
            : local < 4.6
              ? 1
              : local < 4.9
                ? 1 - smooth((local - 4.6) / 0.3)
                : 0;
    const wind = clamp01(
        (motorIntegral(local, 0, 0.8, true) +
            Math.max(0, Math.min(3.8, local - 0.8)) +
            motorIntegral(local, 4.6, 4.9, false)) /
            4.35,
    );
    const engage = engageAt(local);
    // The mechanism flings a finished cassette away (accelerating eject), seats
    // its successor (decelerating insert) and lets it settle into the stops
    // with one small damped rebound before the pinch closes.
    const eject = clamp01((local - 5.15) / 0.45);
    const oldY = local < 5.15 ? 0 : local < 5.6 ? -280 * eject * eject * eject : -280;
    let nextY = 280;
    if (local >= 6.5) {
        nextY = 0;
    } else if (local >= 6.28) {
        const u = (local - 6.28) / 0.22;
        nextY = -8 * Math.sin(Math.PI * u) * (1 - u);
    } else if (local >= 5.72) {
        const x = (local - 5.72) / 0.56;
        nextY = 280 * (1 - x) * (1 - x) * (1 - x);
    }
    return { cycle, cassette: cycle + 1, local, motor, wind, engage, oldY, nextY };
}

/** Three different constructions in a stable shuffled order per job. */
export function cassetteSkin(seed, index) {
    const order = randomizedSkins(seed >>> 0);
    const base = order[(((index - 1) % order.length) + order.length) % order.length];
    const detail = randomizedSkins((seed ^ Math.imul(index, 2654435761)) >>> 0)[0];
    return { ...base, boltAngle: detail.boltAngle, stamp: detail.stamp, grain: detail.grain };
}
