import {
    CORE,
    TAPE_WIDTH,
    CAPSTAN_R,
    PINCH_R,
    CASSETTE_PERIOD,
    geom,
    stockAt,
    ribbonAt,
    pathFrom,
    edgePoints,
    reelAngles,
    driveGeometry,
    cassetteOutline,
    hubSocket,
    transportAt,
    engageAt,
    rotationFade,
    cassetteSkin,
} from './tape-mechanics.js';
import { motionReduced } from './motion.js';

let instance = 0;
const NS = 'http://www.w3.org/2000/svg';
// Material-anchored texture. At 30 paints/s the tape advances ~36 units per
// frame, so any pattern finer than ~90 units strobes instead of flowing. The
// speckle layer stays deliberately noise-like; the two long-period sheen bands
// are wide enough that consecutive frames read as directed flow.
const GRAIN = '0.9 38 1.2 54';
const SHEEN = '44 108';
const SHEEN2 = '20 76';
const PACE = 0.7;

/** SVG owns only mechanical decoration, never the worker or real progress. */
export function tapeDeck(svg, initial) {
    let options = initial;
    const id = `transcription-tape-${++instance}-`;
    function mk(tag, attrs, parent, styleText) {
        let el = document.createElementNS(NS, tag);
        for (let k in attrs) {
            el.setAttribute(k, k === 'id' ? attrs[k].replace('tv2', id) : attrs[k]);
        }
        if (styleText) el.setAttribute('style', styleText.replaceAll('#tv2', '#' + id));
        (parent || svg).appendChild(el);
        return el;
    }
    // One shared metal gradient for restrained material depth.
    let defs = mk('defs', {}, svg);
    let grad = mk('linearGradient', { id: 'tv2grad', x1: '0', y1: '0', x2: '0', y2: '1' }, defs);
    let st1 = mk('stop', { offset: '0%' }, grad);
    st1.setAttribute('style', 'stop-color:var(--tape-metal1)');
    let st2 = mk('stop', { offset: '100%' }, grad);
    st2.setAttribute('style', 'stop-color:var(--tape-metal2)');
    let filmGrad = mk(
        'linearGradient',
        { id: 'tv2film', x1: '0', y1: '0', x2: '0', y2: '1' },
        defs,
    );
    mk('stop', { offset: '0%' }, filmGrad, 'stop-color:var(--tape-film-edge)');
    mk('stop', { offset: '26%' }, filmGrad, 'stop-color:var(--tape-tape)');
    mk('stop', { offset: '100%' }, filmGrad, 'stop-color:var(--tape-film-shadow)');
    let headGrad = mk(
        'linearGradient',
        { id: 'tv2head', x1: '0', y1: '0', x2: '0', y2: '1' },
        defs,
    );
    mk('stop', { offset: '0%' }, headGrad, 'stop-color:var(--tape-head-light)');
    mk('stop', { offset: '100%' }, headGrad, 'stop-color:var(--tape-head-shadow)');
    let mechG = mk('g', {});
    let plate = mk(
        'rect',
        { rx: 14 },
        mechG,
        'fill:url(#tv2grad);stroke:var(--tape-line);stroke-width:1',
    );
    let plateTop = mk(
        'rect',
        { rx: 9 },
        mechG,
        'fill:none;stroke:var(--tape-metal2);stroke-width:1;opacity:.7',
    );
    // The cassette carries its entire ribbon, guides and pressure pad. Only
    // the reading head, motor capstan and retractable pinch arm belong to the deck.
    function makeScrew(parent, skin, index) {
        let g = mk('g', {}, parent);
        mk(
            'circle',
            { r: 3.2 },
            g,
            'fill:url(#tv2head);stroke:var(--tape-head-shadow);stroke-width:.6',
        );
        let face = mk(
            'g',
            {
                transform:
                    'rotate(' +
                    (((skin.boltAngle + index * 0.53) * 180) / Math.PI).toFixed(1) +
                    ')',
            },
            g,
        );
        mk(
            'line',
            { x1: -2.1, x2: 2.1, y1: 0, y2: 0 },
            face,
            'stroke:var(--tape-dark);stroke-width:.7',
        );
        if (skin.cross)
            mk(
                'line',
                { x1: 0, x2: 0, y1: -1.7, y2: 1.7 },
                face,
                'stroke:var(--tape-dark);stroke-width:.7',
            );
        mk(
            'path',
            { d: 'M-2 -1.2 Q0 -2.6 2 -1.2', fill: 'none' },
            g,
            'stroke:var(--tape-head-light);stroke-width:.5;opacity:.6',
        );
        return g;
    }
    function makeReel(parent, skin) {
        let g = mk('g', {}, parent);
        let well = mk(
            'circle',
            {},
            g,
            'fill:var(--tape-recess);stroke:var(--tape-dark);stroke-width:1.2',
        );
        // A rigid back flange. The continuous ribbon is drawn above both reels,
        // including their rims: its visible layer never changes at a peel point.
        let front = mk('g', {}, g);
        let flange = mk(
            'circle',
            { fill: 'none' },
            front,
            'stroke:url(#tv2grad);stroke-width:7.5;opacity:.85',
        );
        let rim = mk('circle', { fill: 'none' }, front, 'stroke:url(#tv2grad);stroke-width:4.5');
        let rimHi = mk('circle', { fill: 'none' }, front, 'stroke:var(--tape-line);stroke-width:1');
        let thin = [];
        for (let j = 0; j < skin.spokes; j++) {
            thin.push(
                mk(
                    'line',
                    { 'data-spoke': '' },
                    front,
                    'stroke:url(#tv2grad);stroke-width:' +
                        (skin.type === 'braced' ? 5 : 3.2) +
                        ';stroke-linecap:round;opacity:.85',
                ),
            );
        }
        let vents = [];
        for (let k = 0; k < skin.vents; k++)
            vents.push(
                mk(
                    'rect',
                    { width: 4, height: 2.1, rx: 1 },
                    front,
                    'fill:var(--tape-dark);stroke:var(--tape-metal1);stroke-width:.4',
                ),
            );
        mk(
            'circle',
            { r: CORE - TAPE_WIDTH / 2 },
            front,
            'fill:url(#tv2grad);stroke:var(--tape-dark);stroke-width:1.5',
        );
        mk(
            'circle',
            { r: 10.2, fill: 'none' },
            front,
            'stroke:var(--tape-head-light);stroke-width:.6;opacity:.45',
        );
        let socket = mk(
            'path',
            { d: hubSocket() },
            front,
            'fill:var(--tape-dark);stroke:var(--tape-head-shadow);stroke-width:.65',
        );
        let dot = mk('circle', { r: 2 }, front, 'fill:var(--tape-accent);opacity:.8');
        return {
            g: g,
            front: front,
            well: well,
            flange: flange,
            rim: rim,
            rimHi: rimHi,
            thin: thin,
            vents: vents,
            dot: dot,
            socket: socket,
        };
    }
    function makeCassette(name, index, skin) {
        let g = mk(
            'g',
            { 'data-cassette': index, 'data-skin': skin.type, 'aria-hidden': 'true' },
            mechG,
        );
        let shadow = mk(
            'path',
            { transform: 'translate(0 2.5)' },
            g,
            'fill:var(--tape-dark);opacity:.18',
        );
        let shell = mk(
            'path',
            {},
            g,
            'fill:color-mix(in srgb,var(--tape-card),var(--tape-metal2) ' +
                skin.finish +
                '%);stroke:var(--tape-line);stroke-width:1.2',
        );
        let lip = mk(
            'path',
            { fill: 'none', transform: 'translate(0 -.65)' },
            g,
            'stroke:var(--tape-head-light);stroke-width:.65;opacity:' + skin.grain,
        );
        let ribs = [];
        for (let side = 0; side < 2; side++)
            for (let rib = 0; rib < skin.ribs; rib++) {
                let rg = mk('g', {}, g);
                mk(
                    'line',
                    { x1: 0, x2: 6, y1: 0, y2: skin.type === 'radial' ? 3 : 0 },
                    rg,
                    'stroke:var(--tape-dark);stroke-width:1.4;stroke-linecap:round;opacity:.45',
                );
                mk(
                    'line',
                    { x1: 0, x2: 6, y1: -0.8, y2: skin.type === 'radial' ? 2.2 : -0.8 },
                    rg,
                    'stroke:var(--tape-head-light);stroke-width:.5;opacity:.35',
                );
                ribs.push(rg);
            }
        let tabs = [];
        for (let tab = 0; tab < 2; tab++) {
            let tg = mk('g', {}, g);
            mk(
                'rect',
                { width: 12, height: 4, rx: 1 },
                tg,
                'fill:var(--tape-dark);stroke:var(--tape-line);stroke-width:.5',
            );
            mk(
                'line',
                { x1: 2, x2: 10, y1: 3, y2: 3 },
                tg,
                'stroke:var(--tape-metal2);stroke-width:1',
            );
            tabs.push(tg);
        }
        let screws = [];
        for (let i = 0; i < (skin.extraBolt ? 5 : 4); i++) screws.push(makeScrew(g, skin, i));
        let rL = makeReel(g, skin),
            rR = makeReel(g, skin);
        let print = mk('g', {}, g);
        if (skin.plate !== 'plain') {
            // A shallow machined field uses the casing material, with a recessed upper
            // edge and a lower bevel that catches the same light as the engraved letters.
            mk(
                'rect',
                { x: -47, y: -16, width: 94, height: 25, rx: skin.plate === 'bolted' ? 3 : 5 },
                print,
                'fill:color-mix(in srgb,var(--tape-card),var(--tape-metal2) ' +
                    (skin.finish + 6) +
                    '%);stroke:var(--tape-head-shadow);stroke-width:.5;stroke-opacity:.45',
            );
            mk(
                'path',
                { d: 'M-42 -15.5 H42', fill: 'none' },
                print,
                'stroke:var(--tape-dark);stroke-width:.7;opacity:.35',
            );
            mk(
                'path',
                { d: 'M-42 8.5 H42', fill: 'none' },
                print,
                'stroke:var(--tape-head-light);stroke-width:.6;opacity:.3',
            );
            if (skin.plate === 'bolted')
                for (let boltX of [-41, 41]) {
                    mk(
                        'circle',
                        { cx: boltX, cy: -3.5, r: 1.45 },
                        print,
                        'fill:url(#tv2head);stroke:var(--tape-dark);stroke-width:.45',
                    );
                    mk(
                        'line',
                        { x1: boltX - 0.8, x2: boltX + 0.8, y1: -3.5, y2: -3.5 },
                        print,
                        'stroke:var(--tape-dark);stroke-width:.5',
                    );
                }
        }
        // The cut, bevel and etched face share identical typography and travel with
        // the casing. No glow or animation is needed to suggest physical depth.
        let labelTexts = [];
        let label = mk(
            'g',
            { 'data-engraving': index },
            g,
            'font-family:var(--font-mono);font-size:11.5px;font-weight:500;letter-spacing:.8px',
        );
        for (let engraving of [
            { x: 0.2, y: 0.75, style: 'fill:var(--tape-head-light);opacity:.65' },
            { x: -0.25, y: -0.4, style: 'fill:var(--tape-dark);opacity:.85' },
            {
                x: 0,
                y: 0,
                style: 'fill:var(--tape-engraving);stroke:var(--tape-dark);stroke-width:.25;paint-order:stroke fill',
            },
        ]) {
            let letters = mk(
                'text',
                { x: engraving.x, y: engraving.y, 'text-anchor': 'middle' },
                label,
                engraving.style,
            );
            letters.textContent = options.cassetteLabel(index);
            labelTexts.push(letters);
        }
        let badge = mk('g', {}, g);
        mk(
            'rect',
            { x: -10, y: 0, width: 20, height: 18, rx: 2 },
            badge,
            'fill:var(--tape-recess);stroke:var(--tape-line);stroke-width:.7',
        );
        let sideLabel = mk(
            'text',
            { x: 0, y: 13, 'text-anchor': 'middle' },
            badge,
            'fill:var(--tape-accent);font-family:var(--font-mono);font-size:12px',
        );
        sideLabel.textContent = 'A';
        let stamp = mk(
            'path',
            { fill: 'none' },
            g,
            'stroke:var(--tape-accent);stroke-width:1;opacity:.65',
        );
        let guides = [];
        for (let k = 0; k < 4; k++) {
            let outer = k === 0 || k === 3,
                gg = mk('g', { 'data-guide': outer ? 'roller' : 'fixed-pin' }, g);
            if (!outer)
                mk(
                    'line',
                    { x1: 0, x2: 0, y1: -10, y2: 0 },
                    gg,
                    'stroke:var(--tape-metal2);stroke-width:3',
                );
            let turn = mk('g', {}, gg);
            mk(
                'circle',
                { r: outer ? 7.4 : 3.15 },
                turn,
                'fill:url(#tv2grad);stroke:var(--tape-dark);stroke-width:' + (outer ? 1.2 : 0.7),
            );
            mk('circle', { r: outer ? 2.2 : 1 }, turn, 'fill:var(--tape-dark)');
            let marker = null;
            if (outer)
                marker = mk(
                    'line',
                    { x1: 0, y1: -4, x2: 0, y2: -6.5 },
                    turn,
                    'stroke:var(--tape-head-light);stroke-width:1',
                );
            guides.push({ g: gg, turn: turn, outer: outer, marker: marker });
        }
        let padGroup = mk('g', { 'data-pressure-pad': '' }, g);
        mk('circle', { cx: -11, cy: -10, r: 1.4 }, padGroup, 'fill:var(--tape-metal2)');
        mk('circle', { cx: 11, cy: -10, r: 1.4 }, padGroup, 'fill:var(--tape-metal2)');
        mk(
            'path',
            { d: 'M-11 -10 Q-14 -5 -9 -5 L9 -5 Q14 -5 11 -10', fill: 'none' },
            padGroup,
            'stroke:var(--tape-head-shadow);stroke-width:1.2',
        );
        mk(
            'line',
            { x1: 0, x2: 0, y1: -5, y2: -3.9 },
            padGroup,
            'stroke:var(--tape-head-shadow);stroke-width:2',
        );
        mk(
            'rect',
            { x: -9, y: -TAPE_WIDTH / 2 - 3, width: 18, height: 3, rx: 0.7 },
            padGroup,
            'fill:var(--tape-muted)',
        );
        let film = mk(
            'path',
            {
                fill: 'none',
                'stroke-linecap': 'butt',
                'stroke-linejoin': 'round',
                'data-continuous-film': '',
            },
            g,
            'stroke:url(#tv2film);stroke-width:' + TAPE_WIDTH,
        );
        let edge = mk(
            'path',
            { fill: 'none', 'stroke-linecap': 'butt', 'stroke-linejoin': 'round' },
            g,
            'stroke:var(--tape-film-edge);stroke-width:.35;opacity:.4',
        );
        let grain = mk(
            'path',
            { fill: 'none', 'stroke-linecap': 'butt' },
            g,
            'stroke:var(--tape-film-edge);stroke-width:.4;stroke-dasharray:' +
                GRAIN +
                ';opacity:.15',
        );
        let sheen = mk(
            'path',
            { fill: 'none', 'stroke-linecap': 'butt' },
            g,
            'stroke:var(--tape-sheen);stroke-width:1.6;stroke-dasharray:' +
                SHEEN +
                ';stroke-dashoffset:13;opacity:.38',
        );
        let sheen2 = mk(
            'path',
            { fill: 'none', 'stroke-linecap': 'butt' },
            g,
            'stroke:var(--tape-sheen);stroke-width:1.1;stroke-dasharray:' +
                SHEEN2 +
                ';stroke-dashoffset:47;opacity:.22',
        );
        return {
            g: g,
            skin: skin,
            shadow: shadow,
            shell: shell,
            lip: lip,
            ribs: ribs,
            tabs: tabs,
            screws: screws,
            rL: rL,
            rR: rR,
            print: print,
            label: label,
            labelTexts: labelTexts,
            index: index,
            badge: badge,
            stamp: stamp,
            guides: guides,
            pad: padGroup,
            film: film,
            edge: edge,
            grain: grain,
            sheen: sheen,
            sheen2: sheen2,
        };
    }
    // Deck hardware is underneath the removable cassette, exposed by front
    // access slots. Moving a cassette cannot leave any of its tape behind.
    let driveG = mk('g', { 'data-deck-drive': '' }, mechG);
    let pinchArm = mk(
        'line',
        {},
        driveG,
        'stroke:url(#tv2grad);stroke-width:3.8;stroke-linecap:round',
    );
    let pinchPivot = mk(
        'circle',
        { r: 3.4 },
        driveG,
        'fill:url(#tv2head);stroke:var(--tape-dark);stroke-width:.7',
    );
    let pinchG = mk('g', { 'data-pinch-roller': '' }, driveG);
    mk(
        'circle',
        { r: PINCH_R - 0.35 },
        pinchG,
        'fill:var(--tape-dark);stroke:var(--tape-metal2);stroke-width:.7',
    );
    mk('circle', { r: 2.4 }, pinchG, 'fill:url(#tv2head)');
    let pinchMark = mk(
        'line',
        { x1: 0, x2: 0, y1: -3.5, y2: -5 },
        pinchG,
        'stroke:var(--tape-head-light);stroke-width:.8',
    );
    let capstanG = mk('g', { 'data-capstan': '' }, driveG);
    mk(
        'circle',
        { r: CAPSTAN_R - 0.25 },
        capstanG,
        'fill:url(#tv2head);stroke:var(--tape-head-shadow);stroke-width:.5',
    );
    let capstanMark = mk(
        'line',
        { x1: 0, x2: 0, y1: -1, y2: -2.2 },
        capstanG,
        'stroke:var(--tape-dark);stroke-width:.7',
    );
    let headG = mk('g', {}, driveG);
    let headBody = mk(
        'rect',
        { x: 0, y: 0, width: 36, height: 16, rx: 4, 'data-read-head': '' },
        headG,
        'fill:url(#tv2head);stroke:var(--tape-metal2);stroke-width:1',
    );
    let headFace = mk(
        'rect',
        { x: 6, y: 0, width: 24, height: 3, rx: 1 },
        headG,
        'fill:var(--tape-head-light);stroke:var(--tape-line);stroke-width:.5',
    );
    let headGap = mk(
        'line',
        { x1: 18, x2: 18, y1: 0, y2: 6 },
        headG,
        'stroke:var(--tape-dark);stroke-width:.8',
    );
    mk(
        'line',
        { x1: 4, x2: 32, y1: 13, y2: 13 },
        headG,
        'stroke:var(--tape-head-shadow);stroke-width:.7',
    );
    mk('circle', { cx: 4, cy: 8, r: 0.8 }, headG, 'fill:var(--tape-dark)');
    mk('circle', { cx: 32, cy: 8, r: 0.8 }, headG, 'fill:var(--tape-dark)');
    function placeReel(r, cx, cy, rotation, R, fade) {
        r.g.setAttribute('transform', 'translate(' + cx.toFixed(2) + ' ' + cy.toFixed(2) + ')');
        r.front.setAttribute(
            'transform',
            'rotate(' + ((rotation * 180) / Math.PI).toFixed(2) + ')',
        );
        r.well.setAttribute('r', R.toFixed(2));
        r.flange.setAttribute('r', (R - 5).toFixed(1));
        r.rim.setAttribute('r', R.toFixed(1));
        r.rimHi.setAttribute('r', (R - 3).toFixed(1));
        // Ghosted, not hidden: an aliasing detail keeps a faint blur so the
        // reel still reads as spinning, without inventing a false direction.
        let spokeOpacity = (0.85 * (0.2 + 0.8 * fade.spoke)).toFixed(3);
        for (let i = 0; i < r.thin.length; i++) {
            let b = (i * Math.PI * 2) / r.thin.length + 0.5;
            let x1 = Math.cos(b) * 11,
                y1 = Math.sin(b) * 11;
            let x2 = Math.cos(b) * (R - 3),
                y2 = Math.sin(b) * (R - 3);
            r.thin[i].setAttribute('x1', x1.toFixed(1));
            r.thin[i].setAttribute('y1', y1.toFixed(1));
            r.thin[i].setAttribute('x2', x2.toFixed(1));
            r.thin[i].setAttribute('y2', y2.toFixed(1));
            r.thin[i].style.opacity = spokeOpacity;
        }
        let ventOpacity = (0.25 + 0.75 * fade.vent).toFixed(3);
        for (let j = 0; j < r.vents.length; j++) {
            let angle = (j * 360) / r.vents.length + 12;
            r.vents[j].setAttribute(
                'transform',
                'rotate(' + angle.toFixed(1) + ') translate(' + (R - 7).toFixed(1) + ' -1.05)',
            );
            r.vents[j].style.opacity = ventOpacity;
        }
        r.dot.setAttribute('cx', (R - 5).toFixed(1));
        r.dot.setAttribute('cy', '0');
        r.dot.style.opacity = (0.8 * (0.2 + 0.8 * fade.single)).toFixed(3);
        r.socket.style.opacity = (0.35 + 0.65 * fade.socket).toFixed(3);
    }
    function placeCassette(c, g, stock, cassY) {
        c.g.setAttribute('transform', 'translate(0 ' + cassY.toFixed(1) + ')');
        let sx = g.lx - g.R - 14,
            sy = g.cy - g.R - 14,
            right = g.rx + g.R + 14;
        let outline = cassetteOutline(g);
        for (let part of [c.shell, c.shadow, c.lip]) part.setAttribute('d', outline);
        c.label.setAttribute('transform', 'translate(' + g.cx.toFixed(1) + ' 70)');
        updateEngraving(c, g);
        c.print.setAttribute('transform', 'translate(' + g.cx.toFixed(1) + ' 70)');
        c.badge.setAttribute('transform', 'translate(' + g.cx.toFixed(1) + ' 82)');
        let px = [sx + 11, right - 11, sx + 11, right - 11, g.cx],
            py = [sy + 11, sy + 11, 205, 205, sy + 10];
        for (let i = 0; i < c.screws.length; i++)
            c.screws[i].setAttribute(
                'transform',
                'translate(' + px[i].toFixed(1) + ' ' + py[i].toFixed(1) + ')',
            );
        for (let k = 0; k < c.ribs.length; k++) {
            let isRight = k >= c.skin.ribs,
                ribIndex = k % c.skin.ribs;
            let ribY = g.cy - 22 + (44 * ribIndex) / Math.max(1, c.skin.ribs - 1);
            c.ribs[k].setAttribute(
                'transform',
                'translate(' +
                    (isRight ? right - 13 : sx + 6).toFixed(1) +
                    ' ' +
                    ribY.toFixed(1) +
                    ')',
            );
        }
        c.tabs[0].setAttribute(
            'transform',
            'translate(' + (sx + 25).toFixed(1) + ' ' + (sy + 3).toFixed(1) + ')',
        );
        c.tabs[1].setAttribute(
            'transform',
            'translate(' + (right - 37).toFixed(1) + ' ' + (sy + 3).toFixed(1) + ')',
        );
        let stampY = 125 + c.skin.stamp * 5;
        c.stamp.setAttribute(
            'd',
            'M' +
                (g.cx - 12) +
                ' ' +
                stampY +
                ' h24 m-20 4 h16' +
                (c.skin.stamp === 2 ? ' m-12 4 h8' : ''),
        );
        let ribbon = c.cachedStock === stock ? c.cachedRibbon : ribbonAt(g, stock);
        c.cachedStock = stock;
        c.cachedRibbon = ribbon;
        let angles = reelAngles(g, stock);
        // Per-paint rotation deltas drive the motion blur of every periodic
        // reel detail; a first paint or a re-seated scene renders fully sharp.
        const dL = angles.source - (c.rotL === undefined ? angles.source : c.rotL);
        const dR = angles.destination - (c.rotD === undefined ? angles.destination : c.rotD);
        c.rotL = angles.source;
        c.rotD = angles.destination;
        placeReel(c.rL, g.lx, g.cy, angles.source, g.R, {
            spoke: rotationFade(dL, Math.PI / c.skin.spokes),
            vent: rotationFade(dL, Math.PI / c.skin.vents),
            single: rotationFade(dL, 0.9),
            socket: rotationFade(dL, Math.PI / 6),
        });
        placeReel(c.rR, g.rx, g.cy, angles.destination, g.R, {
            spoke: rotationFade(dR, Math.PI / c.skin.spokes),
            vent: rotationFade(dR, Math.PI / c.skin.vents),
            single: rotationFade(dR, 0.9),
            socket: rotationFade(dR, Math.PI / 6),
        });
        const dTravel = stock.travel - (c.travelPrev === undefined ? stock.travel : c.travelPrev);
        c.travelPrev = stock.travel;
        const rollerFade = rotationFade(dTravel / g.rollerR, 0.9);
        let positions = [
            { x: g.rollLX, y: g.rollY },
            { x: g.guideLX, y: g.guideY },
            { x: g.guideRX, y: g.guideY },
            { x: g.rollRX, y: g.rollY },
        ];
        for (let k = 0; k < 4; k++) {
            c.guides[k].g.setAttribute(
                'transform',
                'translate(' + positions[k].x.toFixed(2) + ' ' + positions[k].y.toFixed(2) + ')',
            );
            c.guides[k].turn.setAttribute(
                'transform',
                'rotate(' +
                    (c.guides[k].outer ? ((-stock.travel / 8) * 180) / Math.PI : 0).toFixed(2) +
                    ')',
            );
            if (c.guides[k].marker)
                c.guides[k].marker.style.opacity = (0.15 + 0.85 * rollerFade).toFixed(3);
        }
        c.pad.setAttribute('transform', 'translate(' + g.cx.toFixed(2) + ' ' + g.pinchY + ')');
        c.film.setAttribute('d', ribbon.d);
        c.edge.setAttribute('d', pathFrom(edgePoints(ribbon.points)));
        c.grain.setAttribute('d', ribbon.d);
        c.sheen.setAttribute('d', ribbon.d);
        c.sheen2.setAttribute('d', ribbon.d);
        for (let path of [c.film, c.grain, c.sheen, c.sheen2])
            path.setAttribute('pathLength', stock.total);
    }

    let current;
    let incoming;
    let cassetteIndex = 0;
    let width = 0;
    let raf = 0;
    let lastFrame = null;
    let lastPaint = -Infinity;
    let armed = false;
    let lastBasis = 0;
    let destroyed = false;
    const media =
        typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;

    function updateEngraving(cassette, geometry) {
        const text = options.cassetteLabel(cassette.index);
        const available = Math.min(82, geometry.rx - geometry.lx - 2 * geometry.R - 18);
        const key = `${text}:${available.toFixed(1)}`;
        if (cassette.engravingKey === key) return;
        cassette.engravingKey = key;
        // Keep the type size. Long localized names get two lines, rather than
        // becoming unreadable. Measure the actual language/font in the SVG.
        const probe = cassette.labelTexts[0];
        probe.textContent = text;
        const measure = (value) => {
            probe.textContent = value;
            return (
                probe.getComputedTextLength?.() ||
                Array.from(value).reduce(
                    (sum, char) => sum + (/[^\u0000-\u024f]/u.test(char) ? 12 : 7.7),
                    0,
                )
            );
        };
        let lines = [text];
        if (measure(text) > available) {
            const words = text.trim().split(/\s+/u);
            if (words.length > 1) {
                const number = words.pop();
                lines = [words.join(' '), number];
            } else {
                const chars = Array.from(text);
                let split = Math.ceil(chars.length / 2);
                while (split > 1 && measure(chars.slice(0, split).join('')) > available) split--;
                lines = [chars.slice(0, split).join(''), chars.slice(split).join('')];
            }
        }
        for (const letters of cassette.labelTexts) {
            letters.replaceChildren();
            for (let index = 0; index < lines.length; index++) {
                const line = mk(
                    'tspan',
                    {
                        x: letters.getAttribute('x'),
                        dy: index === 0 ? (lines.length > 1 ? -7 : 0) : 13,
                    },
                    letters,
                );
                line.textContent = lines[index];
            }
        }
    }

    function moving() {
        return (
            !!options.session &&
            options.active &&
            options.moving &&
            width > 0 &&
            !document.hidden &&
            !motionReduced(options.animations, !!media?.matches)
        );
    }

    function render() {
        if (destroyed || !options.session || width <= 0) return;
        // Wide presentation scales the complete mechanism and its engraving.
        // It must not keep growing the world while the reels stay the same size.
        const geometry = geom(Math.max(240, Math.min(660, width)));
        svg.setAttribute('viewBox', `0 0 ${geometry.W} 264`);
        const transport = transportAt(options.session.seconds);
        if (cassetteIndex !== transport.cassette) {
            // Reuse the inserted body after its predecessor is fully outside
            // the viewport. Nothing is left behind at the splice or guides.
            current?.g.remove();
            if (incoming?.index === transport.cassette) current = incoming;
            else {
                incoming?.g.remove();
                current = makeCassette(
                    'current',
                    transport.cassette,
                    cassetteSkin(options.session.seed, transport.cassette),
                );
            }
            incoming = makeCassette(
                'incoming',
                transport.cassette + 1,
                cassetteSkin(options.session.seed, transport.cassette + 1),
            );
            cassetteIndex = transport.cassette;
        }
        const staticScene = !moving();
        const source = stockAt(geometry, transport.wind);
        const next = stockAt(geometry, 0);
        const engage = staticScene ? (options.moving ? 1 : 0) : transport.engage;
        placeCassette(current, geometry, source, staticScene ? 0 : transport.oldY);
        placeCassette(incoming, geometry, next, staticScene ? 280 : transport.nextY);
        const g = geometry;
        plate.setAttribute('x', (g.lx - g.R - 22).toFixed(1));
        plate.setAttribute('y', '16');
        plate.setAttribute('width', (g.rx - g.lx + 2 * (g.R + 22)).toFixed(1));
        plate.setAttribute('height', '220');
        plateTop.setAttribute('x', (g.lx - g.R - 16).toFixed(1));
        plateTop.setAttribute('y', '22');
        plateTop.setAttribute('width', (g.rx - g.lx + 2 * (g.R + 16)).toFixed(1));
        plateTop.setAttribute('height', '208');
        const drive = driveGeometry(g, engage);
        pinchArm.setAttribute('x1', drive.pivot.x.toFixed(2));
        pinchArm.setAttribute('y1', drive.pivot.y.toFixed(2));
        pinchArm.setAttribute('x2', drive.pinch.x.toFixed(2));
        pinchArm.setAttribute('y2', drive.pinch.y.toFixed(2));
        pinchPivot.setAttribute('cx', drive.pivot.x.toFixed(2));
        pinchPivot.setAttribute('cy', drive.pivot.y.toFixed(2));
        // The capstan and pinch angles accumulate across cycles (cycle*fullTravel
        // + travel), so no cassette exchange teleports their rotation. While the
        // pinch is released the basis simply holds: the clutch is open.
        const basis = transport.cycle * source.full + source.travel;
        const dBasis = armed ? basis - lastBasis : 0;
        lastBasis = basis;
        armed = true;
        capstanG.setAttribute(
            'transform',
            `translate(${drive.capstan.x} ${drive.capstan.y}) rotate(${((-basis / CAPSTAN_R) * 180) / Math.PI})`,
        );
        pinchG.setAttribute(
            'transform',
            `translate(${drive.pinch.x} ${drive.pinch.y}) rotate(${((basis / PINCH_R) * 180) / Math.PI})`,
        );
        capstanMark.style.opacity = (0.15 + 0.85 * rotationFade(dBasis / CAPSTAN_R, 0.9)).toFixed(
            3,
        );
        pinchMark.style.opacity = (0.15 + 0.85 * rotationFade(dBasis / PINCH_R, 0.9)).toFixed(3);
        // The read head follows the pinch arm with a short mechanical lag: it
        // retracts together with the arm, then presses in just after closing.
        const lagged =
            (((transport.local - 0.09) % CASSETTE_PERIOD) + CASSETTE_PERIOD) % CASSETTE_PERIOD;
        const headEngage = Math.min(engage, engageAt(lagged));
        headG.setAttribute(
            'transform',
            `translate(${g.cx - 18} ${g.pinchY + TAPE_WIDTH / 2 + (1 - headEngage) * 16})`,
        );
        svg.dataset.cassette = String(transport.cassette);
        svg.dataset.transport = staticScene
            ? 'parked'
            : transport.motor > 0
              ? 'winding'
              : 'exchange';
    }

    function frame(now) {
        raf = 0;
        if (!moving()) {
            lastFrame = null;
            // A media preference can become readable before its change event.
            // Seat the whole cassette instead of leaving an exchange midair.
            render();
            return;
        }
        if (lastFrame !== null) {
            options.session.seconds += Math.min(0.06, Math.max(0, (now - lastFrame) / 1000)) * PACE;
        }
        lastFrame = now;
        // A dense, physical ribbon needs no more than 30 paints per second.
        if (now - lastPaint >= 1000 / 30) {
            render();
            lastPaint = now;
        }
        raf = requestAnimationFrame(frame);
    }

    function synchronize() {
        if (raf) cancelAnimationFrame(raf);
        raf = 0;
        lastFrame = null;
        lastPaint = -Infinity;
        armed = false;
        render();
        if (moving()) raf = requestAnimationFrame(frame);
    }

    function measure() {
        const measured = svg.getBoundingClientRect().width;
        if (width === measured) return;
        width = measured;
        synchronize();
    }

    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null;
    observer?.observe(svg);
    if (!observer) window.addEventListener('resize', measure);
    document.addEventListener('visibilitychange', synchronize);
    media?.addEventListener('change', synchronize);
    measure();

    return {
        update(nextOptions) {
            if (options.session !== nextOptions.session) {
                current?.g.remove();
                incoming?.g.remove();
                current = incoming = null;
                cassetteIndex = 0;
            }
            options = nextOptions;
            synchronize();
        },
        destroy() {
            destroyed = true;
            if (raf) cancelAnimationFrame(raf);
            observer?.disconnect();
            window.removeEventListener('resize', measure);
            document.removeEventListener('visibilitychange', synchronize);
            media?.removeEventListener('change', synchronize);
            svg.replaceChildren();
        },
    };
}
