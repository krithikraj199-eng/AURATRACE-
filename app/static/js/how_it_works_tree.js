"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const journey = document.getElementById("journey");
  const canvas = document.getElementById("tree");
  const scene = document.getElementById("scene");
  if (!journey || !canvas || !scene) return;

  const ctx = canvas.getContext("2d", { alpha: false });
  if (!ctx) return;

  const data = [
    {
      short: "Collection",
      title: "Herb Collection & Batch Registration",
      desc: "Authorized collectors log species, harvest quantity, measurement unit and a unique batch identifier, establishing the origin of the herb.",
      fields: ["Botanical species", "Harvest quantity", "Batch ID", "MySQL record"],
      p: [453, 650],
      start: 0,
      stem: [[625, 780], [470, 575], [306, 685]],
    },
    {
      short: "GPS",
      title: "GPS Geo-Tagging",
      desc: "Collection coordinates, district and capture method are recorded. Device accuracy is retained when available; manually entered locations are identified separately.",
      fields: ["Latitude & longitude", "Collection region", "Capture method", "Device accuracy"],
      p: [1185, 620],
      start: 1,
      stem: [[836, 720], [966, 575], [1086, 653]],
    },
    {
      short: "Custody",
      title: "Custody Transfer",
      desc: "Each authorized handover preserves the history of who controlled the batch as it travels between supply-chain participants.",
      fields: ["Sender", "Receiver", "Handover time", "Custody history"],
      p: [348, 469],
      start: 2,
      stem: [[601, 637], [361, 385], [180, 488]],
    },
    {
      short: "Processing",
      title: "Processing",
      desc: "Cleaning, drying and grading record botanical preparation, input and output quantities, yields and post-processing moisture.",
      fields: ["Input stock", "Output stock", "Drying yield", "Moisture"],
      p: [1300, 450],
      start: 3,
      stem: [[872, 509], [1094, 559], [1220, 465]],
    },
    {
      short: "Quality",
      title: "Quality Inspection",
      desc: "Inspectors record moisture, ash, heavy-metal and microbial checks. Rejected batches cannot enter manufacturing.",
      fields: ["Moisture", "Ash", "Heavy metals", "Microbial checks"],
      p: [427, 276],
      start: 4,
      stem: [[576, 384], [482, 219], [287, 272]],
    },
    {
      short: "Manufacturing",
      title: "Manufacturing",
      desc: "Quality-approved herb batches are linked into a finished Ayurvedic formulation with ingredient lineage and production dates.",
      fields: ["Ingredient batches", "Product code", "Manufacture date", "Expiry date"],
      p: [1217, 260],
      start: 5,
      stem: [[853, 350], [1002, 184], [1118, 258]],
    },
    {
      short: "Blockchain",
      title: "Blockchain Integrity Verification",
      desc: "SHA-256 fingerprints of canonical records are compared against the smart contract to detect unauthorized changes to recorded information.",
      fields: ["SHA-256 digest", "Smart contract", "Transaction evidence", "Integrity comparison"],
      p: [619, 135],
      start: 6,
      stem: [[647, 188], [553, 109], [476, 125]],
    },
    {
      short: "QR verification",
      title: "QR-Based Consumer Access",
      desc: "A unique QR label leads consumers to recorded product provenance, quality history and blockchain integrity without requiring an account.",
      fields: ["Product provenance", "QR verification URL", "Quality history", "Integrity status"],
      p: [1031, 121],
      start: 7,
      stem: [[742, 158], [840, 71], [916, 108]],
    },
  ];

  const WW = 1651;
  const WH = 953;
  const clamp = (n, l, h) => Math.min(h, Math.max(l, n));
  const mix = (a, b, t) => a + (b - a) * t;

  function seeded(seed) {
    return () => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return seed / 4294967296;
    };
  }

  const rand = seeded(81);
  const range = (a, b) => mix(a, b, rand());

  function bez(a, b, c, d, n = 42) {
    return Array.from({ length: n + 1 }, (_, i) => {
      const t = i / n;
      const s = 1 - t;
      return [
        s * s * s * a[0] + 3 * s * s * t * b[0] + 3 * s * t * t * c[0] + t * t * t * d[0],
        s * s * s * a[1] + 3 * s * s * t * b[1] + 3 * s * t * t * c[1] + t * t * t * d[1],
      ];
    });
  }

  function along(points, t) {
    const p = clamp(t, 0, 1) * (points.length - 1);
    const i = Math.min(points.length - 2, Math.floor(p));
    return [mix(points[i][0], points[i + 1][0], p - i), mix(points[i][1], points[i + 1][1], p - i)];
  }

  function normal(points, i) {
    const a = points[Math.max(0, i - 1)];
    const b = points[Math.min(points.length - 1, i + 1)];
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len = Math.hypot(dx, dy) || 1;
    return [-dy / len, dx / len];
  }

  function path(c, pts) {
    c.beginPath();
    pts.forEach((p, i) => (i ? c.lineTo(...p) : c.moveTo(...p)));
  }

  function joinCurves(p, segments) {
    const result = [p];
    for (const [b, c, d] of segments) {
      result.push(...bez(result[result.length - 1], b, c, d, 40).slice(1));
    }
    return result;
  }

  const trunk = joinCurves([810, 839], [
    [[755, 787], [786, 723], [803, 659]],
    [[857, 592], [855, 546], [843, 486]],
    [[870, 415], [793, 354], [808, 282]],
    [[783, 226], [828, 194], [835, 149]],
    [[858, 120], [830, 99], [835, 82]],
  ]);

  const anchors = [
    [797, 668],
    [845, 642],
    [828, 518],
    [859, 483],
    [816, 359],
    [832, 335],
    [810, 226],
    [831, 195],
  ];

  const branchSegments = [
    [[[675, 672], [611, 608], [557, 617]], [[509, 616], [475, 636], [453, 650]]],
    [[[957, 646], [1011, 587], [1090, 599]], [[1135, 599], [1166, 612], [1185, 620]]],
    [[[693, 559], [601, 476], [517, 452]], [[447, 429], [395, 449], [348, 469]]],
    [[[963, 467], [1045, 511], [1132, 496]], [[1203, 494], [1256, 476], [1300, 450]]],
    [[[704, 362], [638, 280], [543, 265]], [[491, 255], [452, 272], [427, 276]]],
    [[[931, 309], [991, 274], [1084, 250]], [[1135, 234], [1178, 241], [1217, 260]]],
    [[[766, 183], [672, 126], [619, 135]]],
    [[[883, 151], [969, 111], [1031, 121]]],
  ];

  const mainBranches = anchors.map((p, i) => joinCurves(p, branchSegments[i]));
  const paths = mainBranches.map((b, i) => {
    let n = 0;
    let best = Infinity;
    trunk.forEach((p, j) => {
      const d = Math.hypot(p[0] - anchors[i][0], p[1] - anchors[i][1]);
      if (d < best) {
        best = d;
        n = j;
      }
    });
    return trunk.slice(0, n + 1).concat(b);
  });

  const allTwigs = [];
  const leaves = [];

  function twig(start, angle, len, width, depth) {
    const p1 = [start[0] + Math.cos(angle - 0.14) * len * 0.35, start[1] + Math.sin(angle - 0.14) * len * 0.35];
    const p2 = [start[0] + Math.cos(angle + 0.18) * len * 0.7, start[1] + Math.sin(angle + 0.18) * len * 0.7];
    const end = [start[0] + Math.cos(angle) * len, start[1] + Math.sin(angle) * len];
    const pts = bez(start, p1, p2, end, 16);
    allTwigs.push({ pts, width });
    if (depth > 0) {
      for (let j = 0; j < 2; j++) {
        const t = range(0.5, 0.9);
        const p = along(pts, t);
        twig(p, angle + (j ? 1 : -1) * range(0.36, 0.9), len * range(0.37, 0.58), width * 0.55, depth - 1);
      }
    } else if (rand() > 0.08) {
      for (let k = 0; k < 5; k++) {
        const p = along(pts, range(0.53, 1));
        leaves.push({ x: p[0], y: p[1], a: angle + range(-1, 1), r: range(5, 13), shade: range(0.16, 0.55) });
      }
    }
  }

  mainBranches.forEach((p) => {
    for (let k = 0; k < 10; k++) {
      const t = 0.18 + k * 0.08;
      const start = along(p, t);
      const near = along(p, Math.min(t + 0.035, 1));
      const angle = Math.atan2(near[1] - start[1], near[0] - start[0]);
      twig(start, angle + (k % 2 ? 1 : -1) * range(0.52, 1.1), range(66, 144) * (1 - t * 0.36), range(2.4, 5.7), 2);
    }
  });

  for (let i = 0; i < 5; i++) {
    const t = 0.49 + i * 0.105;
    const p = along(trunk, t);
    twig(p, -Math.PI / 2 + (i % 2 ? 1 : -1) * range(0.25, 0.8), range(80, 135), 3.6, 2);
  }

  const roots = Array.from({ length: 9 }, (_, i) => {
    const a = (i - 4) * 0.25;
    const x = 810 + (i - 4) * range(58, 86);
    const y = range(896, 934);
    return bez(
      [810 + range(-12, 12), 815 + range(-8, 8)],
      [810 + a * 74, 850],
      [x - a * 20, y - 21],
      [x, y],
      36
    );
  });

  roots.forEach((p, i) => {
    const a = along(p, 0.6);
    const b = along(p, 0.66);
    const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
    twig(a, ang + (i % 2 ? 1 : -1) * 0.75, range(28, 60), 1.8, 1);
  });

  function drawWood(c, pts, width, opacity = 1, fibers = 3, decay = 0.82) {
    c.save();
    c.globalAlpha = opacity;
    c.lineCap = "round";
    c.lineJoin = "round";
    const grad = c.createLinearGradient(...pts[0], ...pts[pts.length - 1]);
    grad.addColorStop(0, "#745023");
    grad.addColorStop(0.52, "#cba45c");
    grad.addColorStop(1, "#f3ca7a");
    for (let i = 1; i < pts.length; i++) {
      const t = i / (pts.length - 1);
      const w = Math.max(0.45, width * (1 - decay * t));
      c.beginPath();
      c.moveTo(...pts[i - 1]);
      c.lineTo(...pts[i]);
      c.strokeStyle = "#60431d";
      c.lineWidth = w + 1.3;
      c.stroke();
      c.strokeStyle = grad;
      c.lineWidth = w;
      c.stroke();
    }
    for (let f = 0; f < fibers; f++) {
      const offset = ((f + 0.5) / fibers - 0.5) * width * 0.65;
      const phase = rand() * 7;
      const pp = pts.map((p, i) => {
        const t = i / (pts.length - 1);
        const n = normal(pts, i);
        const r =
          offset * (1 - t * 0.78) +
          Math.sin(t * 19 + phase) * Math.min(width * 0.2, 7.5) +
          Math.sin(t * 7 + phase) * Math.min(width * 0.13, 4.5);
        return [p[0] + n[0] * r, p[1] + n[1] * r];
      });
      path(c, pp);
      c.strokeStyle = f % 2 ? "#ffe1a0" : "#b47b37";
      c.globalAlpha = opacity * 0.64;
      c.lineWidth = Math.max(0.48, width * 0.1);
      c.stroke();
    }
    c.restore();
  }

  function makeTree(c) {
    c.clearRect(0, 0, WW, WH);
    leaves.forEach((l) => {
      c.save();
      c.translate(l.x, l.y);
      c.rotate(l.a);
      c.globalAlpha = l.shade;
      c.fillStyle = "#536b35";
      c.beginPath();
      c.ellipse(0, 0, l.r, l.r * 0.37, 0, 0, Math.PI * 2);
      c.fill();
      c.strokeStyle = "#a5a76d";
      c.lineWidth = 0.6;
      c.stroke();
      c.restore();
    });
    allTwigs.forEach((t) => drawWood(c, t.pts, t.width, 0.72, 1, 0.9));
    roots.forEach((p, i) => drawWood(c, p, i === 4 ? 17 : range(6, 13), 0.95, 3, 0.97));
    c.save();
    c.lineCap = "round";
    c.lineJoin = "round";
    c.shadowColor = "#e9ad4b";
    c.shadowBlur = 19;
    for (const p of [...roots, ...mainBranches, trunk]) {
      path(c, p);
      c.strokeStyle = "#d6a64c";
      c.globalAlpha = 0.2;
      c.lineWidth = p === trunk ? 33 : 9;
      c.stroke();
    }
    c.restore();
    mainBranches.forEach((p, i) => drawWood(c, p, i < 4 ? 25 - i * 2 : 19 - (i - 4) * 2, 0.98, 7, 0.96));
    const trunkStrands = Array.from({ length: 6 }, (_, k) =>
      trunk.map((p, i) => {
        const t = i / (trunk.length - 1);
        const n = normal(trunk, i);
        const o = (k - 2.5) * 13 * (1 - t * 0.85) + Math.sin(t * 6.3 + (k / 6) * Math.PI * 2) * 16 * (1 - t * 0.62);
        return [p[0] + n[0] * o, p[1] + n[1] * o];
      })
    );
    trunkStrands.forEach((p, i) => drawWood(c, p, 18 - i * 0.65, 0.93, 4, 0.95));
    drawWood(c, trunk, 27, 0.86, 7, 0.94);
    c.save();
    c.shadowColor = "#e9b454";
    c.shadowBlur = 7;
    c.lineCap = "round";
    for (let k = 0; k < 12; k++) {
      const p = trunk.map((q, i) => {
        const t = i / (trunk.length - 1);
        const n = normal(trunk, i);
        const o = ((k - 5.5) * 4.8 + Math.sin(t * 15 + k * 1.37) * 7) * (1 - t * 0.8);
        return [q[0] + n[0] * o, q[1] + n[1] * o];
      });
      path(c, p);
      c.strokeStyle = k % 3 ? "#f8d189" : "#fff3c3";
      c.globalAlpha = 0.35;
      c.lineWidth = 1.3;
      c.stroke();
    }
    c.restore();
    c.save();
    c.lineCap = "round";
    path(c, trunk);
    c.globalAlpha = 0.4;
    c.strokeStyle = "#edb65e";
    c.shadowColor = "#dfa34d";
    c.shadowBlur = 13;
    c.lineWidth = 3;
    c.stroke();
    c.restore();
  }

  const stars = Array.from({ length: 255 }, () => ({
    x: range(0, 1),
    y: range(0, 1),
    r: range(0.45, 1.6),
    a: range(0.08, 0.45),
    phase: range(0, 10),
  }));
  const motes = Array.from({ length: 68 }, () => ({
    p: rand(),
    path: Math.floor(rand() * 8),
    g: range(0.2, 1),
    s: range(0.5, 1.5),
    offset: range(-32, 32),
  }));

  function drawSky(c, width, height, t, camState) {
    const g = c.createRadialGradient(width * 0.52, height * 0.45, 0, width * 0.52, height * 0.45, Math.max(width, height) * 0.75);
    g.addColorStop(0, "#253222");
    g.addColorStop(0.36, "#14271c");
    g.addColorStop(0.78, "#091710");
    g.addColorStop(1, "#06100e");
    c.fillStyle = g;
    c.fillRect(0, 0, width, height);

    const glow = c.createRadialGradient(width * 0.5, height * 0.7, 0, width * 0.5, height * 0.7, width * 0.44);
    glow.addColorStop(0, "#b58b4320");
    glow.addColorStop(1, "#b58b4300");
    c.fillStyle = glow;
    c.fillRect(0, 0, width, height);

    for (const [x, y, r, color] of [
      [0.18, 0.2, 0.33, "#55714a17"],
      [0.82, 0.35, 0.38, "#a7925018"],
      [0.19, 0.78, 0.28, "#b08a4814"],
      [0.84, 0.84, 0.32, "#4c70481b"],
    ]) {
      const fog = c.createRadialGradient(width * x, height * y, 0, width * x, height * y, width * r);
      fog.addColorStop(0, color);
      fog.addColorStop(1, "#00000000");
      c.fillStyle = fog;
      c.fillRect(0, 0, width, height);
    }

    for (const s of stars) {
      const x = (((s.x * width - (camState.cx - 700) * 0.025) % width) + width) % width;
      const y = (((s.y * height - (camState.cy - 470) * 0.025) % height) + height) % height;
      c.globalAlpha = s.a * (0.7 + 0.3 * Math.sin(t * 0.0006 + s.phase));
      c.fillStyle = "#e7d99d";
      c.beginPath();
      c.arc(x, y, s.r, 0, Math.PI * 2);
      c.fill();
    }
    c.globalAlpha = 1;
  }

  function halo(c, p, size, isActive) {
    const r = (isActive ? 30 : 17) * size;
    c.save();
    const g = c.createRadialGradient(p[0], p[1], 0, p[0], p[1], r);
    g.addColorStop(0, "#fff9d9");
    g.addColorStop(0.13, "#ffe4a4d9");
    g.addColorStop(0.38, "#ecb04d66");
    g.addColorStop(1, "#e0aa4900");
    c.fillStyle = g;
    c.beginPath();
    c.arc(...p, r, 0, Math.PI * 2);
    c.fill();
    c.strokeStyle = isActive ? "#ffdf91aa" : "#d8ac6577";
    c.lineWidth = isActive ? 1.7 : 1.2;
    c.beginPath();
    c.arc(...p, r * 0.6, 0, Math.PI * 2);
    c.stroke();
    c.restore();
  }

  function drawLight(c, idx, elapsed, t, reduceMotion) {
    if (idx < 0) {
      for (let i = 0; i < data.length; i++) {
        halo(c, data[i].p, reduceMotion ? 0.65 : 0.65 + 0.21 * Math.sin(t * 0.002 + i), false);
      }
      if (!reduceMotion) {
        c.save();
        for (const m of motes) {
          const q = (t * 0.00009 * m.g + m.p) % 1;
          const pt = along(paths[m.path], q);
          c.globalAlpha = 0.2 + 0.4 * Math.sin(q * Math.PI);
          c.fillStyle = "#f6d28a";
          c.shadowColor = "#e5b46a";
          c.shadowBlur = 8;
          c.beginPath();
          c.arc(
            pt[0] + Math.sin(t * 0.0008 + m.p * 80) * m.offset,
            pt[1] + Math.cos(t * 0.001 + m.p * 40) * m.offset * 0.6,
            m.s,
            0,
            Math.PI * 2
          );
          c.fill();
        }
        c.restore();
      }
      return;
    }

    const route = paths[idx];
    const p = reduceMotion ? 1 : clamp(elapsed / 1050, 0, 1);
    const len = Math.max(2, Math.floor(p * (route.length - 1)) + 1);
    const lit = route.slice(0, len);
    c.save();
    c.lineCap = "round";
    c.lineJoin = "round";
    path(c, lit);
    c.strokeStyle = "#eab755";
    c.globalAlpha = 0.18;
    c.lineWidth = 13;
    c.shadowColor = "#f0a42a";
    c.shadowBlur = 26;
    c.stroke();
    path(c, lit);
    c.strokeStyle = "#ffd583";
    c.lineWidth = 4;
    c.globalAlpha = 0.78;
    c.shadowColor = "#ffbd4c";
    c.shadowBlur = 13;
    c.stroke();
    path(c, lit);
    c.strokeStyle = "#fff5c5";
    c.lineWidth = 1.8;
    c.globalAlpha = 0.95;
    c.shadowBlur = 3;
    c.stroke();
    c.restore();

    const point = along(route, p);
    halo(c, point, 1, true);
    if (p > 0.99) {
      const pulse = reduceMotion ? 1 : 0.85 + 0.15 * Math.sin(t * 0.003);
      halo(c, data[idx].p, pulse, true);
    }
    if (!reduceMotion) {
      c.save();
      for (const m of motes) {
        if (m.path !== idx) continue;
        const q = ((t * 0.00031 * m.g + m.p) % 1) * p;
        const pt = along(route, q);
        c.globalAlpha = 0.38 + 0.45 * Math.sin(q * Math.PI);
        c.fillStyle = "#fff0af";
        c.shadowColor = "#ecae48";
        c.shadowBlur = 8;
        c.beginPath();
        c.arc(
          pt[0] + Math.sin(t * 0.002 + m.p * 50) * m.offset,
          pt[1] + Math.cos(t * 0.002 + m.p * 20) * m.offset * 0.45,
          m.s * 1.7,
          0,
          Math.PI * 2
        );
        c.fill();
      }
      c.restore();
    }
  }

  function screenPoint(p, camState, width, height) {
    return [(p[0] - camState.cx) * camState.z + width / 2, (p[1] - camState.cy) * camState.z + height / 2];
  }

  const holoLabels = [
    ["BOTANICAL RECORD", "SPECIES · BATCH ID"],
    ["ORIGIN COORDINATES", "GPS / MANUAL"],
    ["CUSTODY HANDOVER", "SENDER · RECEIVER"],
    ["PROCESSING YIELD", "INPUT · OUTPUT"],
    ["QUALITY GATE", "LAB INSPECTION"],
    ["FINISHED FORMULATION", "INGREDIENT LINEAGE"],
    ["INTEGRITY PROOF", "SHA-256 · REGISTRY"],
    ["CONSUMER ACCESS", "ILLUSTRATIVE QR MOTIF"],
  ];

  function ring3(r, y, n = 44, cx = 0, cz = 0) {
    return Array.from({ length: n + 1 }, (_, i) => {
      const a = (i / n) * Math.PI * 2;
      return [cx + Math.cos(a) * r, y, cz + Math.sin(a) * r];
    });
  }

  function cube3(x, y, z, cw, ch, cd) {
    const p = [
      [-1, -1, -1],
      [1, -1, -1],
      [1, 1, -1],
      [-1, 1, -1],
      [-1, -1, 1],
      [1, -1, 1],
      [1, 1, 1],
      [-1, 1, 1],
    ].map((q) => [x + (q[0] * cw) / 2, y + (q[1] * ch) / 2, z + (q[2] * cd) / 2]);
    return {
      lines: [
        [0, 1, 2, 3, 0],
        [4, 5, 6, 7, 4],
        [0, 4],
        [1, 5],
        [2, 6],
        [3, 7],
      ].map((a) => a.map((i) => p[i])),
      faces: [
        [0, 1, 2, 3],
        [4, 5, 6, 7],
        [0, 1, 5, 4],
        [3, 2, 6, 7],
        [1, 2, 6, 5],
        [0, 3, 7, 4],
      ].map((a) => a.map((i) => p[i])),
    };
  }

  function cylinder3(r, y0, y1, x = 0, z = 0) {
    const a = ring3(r, y0, 40, x, z);
    const b = ring3(r, y1, 40, x, z);
    const lines = [a, b];
    for (let k = 0; k < 8; k++) {
      const i = k * 5;
      lines.push([a[i], b[i]]);
    }
    const faces = [];
    for (let i = 0; i < 40; i += 4) {
      faces.push([a[i], a[i + 4], b[i + 4], b[i]]);
    }
    faces.push(a, b);
    return { lines, faces };
  }

  function makeHolo(index) {
    const lines = [];
    const faces = [];
    const add = (o) => {
      lines.push(...o.lines);
      faces.push(...o.faces);
    };
    const line = (...pts) => lines.push(pts);
    if (index === 0) {
      for (const y of [-28, -5, 18]) add(cylinder3(28, y, y + 17, -8, 0));
      line([24, 30, 0], [32, 11, 0], [34, -18, 0], [35, -43, 0]);
      for (let k = 0; k < 3; k++) {
        const y = -5 - k * 14;
        const sign = k % 2 ? 1 : -1;
        line([34, y, 0], [34 + sign * 18, y - 17, 0], [34 + sign * 28, y - 20, 0], [34 + sign * 18, y - 5, 0], [34, y, 0]);
      }
    } else if (index === 1) {
      for (let k = -3; k <= 3; k++) {
        const lat = (k * Math.PI) / 8;
        const r = 43 * Math.cos(lat);
        const y = 43 * Math.sin(lat);
        lines.push(ring3(r, y, 54));
      }
      for (let k = 0; k < 8; k++) {
        const lon = (k * Math.PI) / 8;
        lines.push(
          Array.from({ length: 61 }, (_, j) => {
            const a = (j / 60) * Math.PI * 2;
            return [43 * Math.sin(a) * Math.cos(lon), 43 * Math.cos(a), 43 * Math.sin(a) * Math.sin(lon)];
          })
        );
      }
      line([18, -17, 37], [23, -27, 43], [28, -30, 43], [34, -25, 43], [28, -12, 43], [18, -17, 37]);
    } else if (index === 2) {
      add(cube3(-13, -9, 0, 62, 40, 42));
      add(cube3(34, 1, 0, 25, 25, 36));
      add(cube3(36, -17, 0, 19, 13, 34));
      line([-44, 24, -22], [49, 24, -22], [49, 24, 22], [-44, 24, 22], [-44, 24, -22]);
      for (const x of [-28, 34]) {
        for (const z of [-24, 24]) {
          lines.push(Array.from({ length: 33 }, (_, j) => [x + 11 * Math.cos((j / 32) * 2 * Math.PI), 27 + 11 * Math.sin((j / 32) * 2 * Math.PI), z]));
          lines.push(Array.from({ length: 25 }, (_, j) => [x + 5 * Math.cos((j / 24) * 2 * Math.PI), 27 + 5 * Math.sin((j / 24) * 2 * Math.PI), z]));
        }
      }
    } else if (index === 3) {
      const gear = (cx, cy, r, n, z0, z1) => {
        const contours = [];
        for (const z of [z0, z1]) {
          const pts = Array.from({ length: n * 4 + 1 }, (_, j) => {
            const a = (j / (n * 4)) * 2 * Math.PI;
            const rr = j % 4 === 0 || j % 4 === 3 ? r * 0.8 : r;
            return [cx + Math.cos(a) * rr, cy + Math.sin(a) * rr, z];
          });
          contours.push(pts);
          lines.push(pts);
          lines.push(Array.from({ length: 41 }, (_, j) => [cx + r * 0.28 * Math.cos((j / 40) * 2 * Math.PI), cy + r * 0.28 * Math.sin((j / 40) * 2 * Math.PI), z]));
        }
        for (let j = 0; j < n * 4; j += 2) line(contours[0][j], contours[1][j]);
        for (let j = 0; j < n * 4; j += 4) faces.push([contours[0][j], contours[0][j + 1], contours[1][j + 1], contours[1][j]]);
      };
      gear(-15, -4, 34, 12, -9, 9);
      gear(30, 22, 21, 10, -8, 8);
    } else if (index === 4) {
      const s = [[-36, -31], [0, -45], [36, -31], [33, 10], [19, 30], [0, 43], [-19, 30], [-33, 10], [-36, -31]];
      const front = s.map((p) => [...p, 10]);
      const back = s.map((p) => [...p, -10]);
      lines.push(front, back);
      faces.push(front, back);
      for (let i = 0; i < s.length - 1; i++) {
        line(front[i], back[i]);
        faces.push([front[i], front[i + 1], back[i + 1], back[i]]);
      }
      const check = [[-20, -1, 14], [-6, 15, 14], [22, -16, 14]];
      lines.push(check);
      lines.push(check.map((p) => [p[0], p[1] + 3, p[2]]));
    } else if (index === 5) {
      add(cylinder3(29, -24, 38));
      const shoulders = ring3(29, -24);
      const neck = ring3(17, -37);
      lines.push(neck);
      for (let i = 0; i < 44; i += 4) line(shoulders[i], neck[i]);
      add(cylinder3(19, -44, -36));
      for (const y of [-14, 19]) lines.push(ring3(30, y));
      line([-19, -14, 24], [19, -14, 24], [19, 19, 24], [-19, 19, 24], [-19, -14, 24]);
      line([0, -8, 26], [0, 12, 26]);
      line([0, 5, 26], [-10, -2, 26], [0, -8, 26], [10, -2, 26], [0, 5, 26]);
    } else if (index === 6) {
      for (let k = 0; k < 3; k++) {
        const x = (k - 1) * 38;
        const y = (k - 1) * 9;
        const z = (1 - k) * 10;
        add(cube3(x, y, z, 30, 31, 29));
        if (k < 2) line([x + 15, y, z], [x + 23, y, z - 5], [x + 23, y + 9, z - 5], [x + 23, y + 9, z - 10]);
      }
    } else {
      const z = 0;
      line([-43, -43, z], [43, -43, z], [43, 43, z], [-43, 43, z], [-43, -43, z]);
      for (const [x, y] of [[-29, -29], [29, -29], [-29, 29]]) {
        for (const a of [12, 6]) {
          line([x - a, y - a, z], [x + a, y - a, z], [x + a, y + a, z], [x - a, y + a, z], [x - a, y - a, z]);
        }
      }
      for (let row = 0; row < 15; row++) {
        for (let col = 0; col < 15; col++) {
          const x = -38 + col * 5.25;
          const y = -38 + row * 5.25;
          if ((row < 5 && (col < 5 || col > 9)) || (row > 9 && col < 5)) continue;
          if ((row * 13 + col * 17 + row * col * 3) % 11 < 5) {
            faces.push([[x, y, z], [x + 3.9, y, z], [x + 3.9, y + 3.9, z], [x, y + 3.9, z]]);
          }
        }
      }
      for (const a of [-1, 1]) {
        for (const b of [-1, 1]) {
          line([a * 51, b * 36, 0], [a * 51, b * 51, 0], [a * 36, b * 51, 0]);
        }
      }
    }
    return { lines, faces };
  }

  const holograms = Array.from({ length: 8 }, (_, i) => makeHolo(i));
  const sparkSeeds = Array.from({ length: 80 }, () => ({
    angle: range(0, Math.PI * 2),
    v: range(0.4, 1.9),
    size: range(0.5, 2.1),
    phase: range(0, 1),
  }));

  function drawWireHologram(c, index, node, camState, width, height, now, elapsed, reduceMotion) {
    if (index < 0 || (!reduceMotion && elapsed < 925)) return;
    const [px, py] = screenPoint(node, camState, width, height);
    const fade = reduceMotion ? 1 : clamp((elapsed - 925) / 325, 0, 1);
    const small = width < 520;
    const k = small ? 0.74 : 1.24;
    const x = clamp(px, small ? 70 : 110, width - (small ? 70 : 110));
    const platform = clamp(py - 12, small ? 112 : 184, height - 33);
    const cy = platform - 67 * k;
    let yaw = index === 7 ? 0.1 * Math.sin(now * 0.001) : index === 4 ? 0.3 * Math.sin(now * 0.001) : now * 0.0008;
    if (reduceMotion) yaw = index === 7 ? 0 : 0.32;
    const pitch = 0.18;
    const cos = Math.cos(yaw);
    const sin = Math.sin(yaw);
    const c2 = Math.cos(pitch);
    const s2 = Math.sin(pitch);

    function project(p) {
      const [a, b, cp] = p;
      const u = a * cos + cp * sin;
      const d = -a * sin + cp * cos;
      const v = b * c2 - d * s2;
      const z = b * s2 + d * c2;
      const f = 330 / (330 - z);
      return [x + u * k * f, cy + v * k * f, z];
    }

    c.save();
    c.globalAlpha = fade;
    const cone = c.createLinearGradient(x, cy - 45 * k, x, platform);
    cone.addColorStop(0, "#ffdb7b00");
    cone.addColorStop(0.8, "#ffce6530");
    cone.addColorStop(1, "#fff3bc70");
    c.fillStyle = cone;
    c.beginPath();
    c.moveTo(x - 54 * k, cy - 42 * k);
    c.lineTo(x + 54 * k, cy - 42 * k);
    c.lineTo(x + 16 * k, platform);
    c.lineTo(x - 16 * k, platform);
    c.closePath();
    c.fill();

    c.strokeStyle = "#f7d584b0";
    c.lineWidth = 0.85;
    c.shadowColor = "#eab046";
    c.shadowBlur = 9;
    c.beginPath();
    c.moveTo(px, py);
    c.lineTo(x, platform);
    c.stroke();

    for (const r of [17, 29, 43]) {
      c.beginPath();
      c.ellipse(x, platform, r * k, r * 0.29 * k, 0, 0, Math.PI * 2);
      c.strokeStyle = r === 43 ? "#f0bd5565" : "#f9dc98c0";
      c.stroke();
    }
    const rot = reduceMotion ? 0 : now * 0.0029;
    c.beginPath();
    c.ellipse(x, platform, 46 * k, 14 * k, 0, rot, rot + 1.7);
    c.lineWidth = 2;
    c.strokeStyle = "#ffedbb";
    c.stroke();

    const mesh = holograms[index];
    const faces = mesh.faces
      .map((f) => f.map(project))
      .sort((a, b) => a.reduce((s, p) => s + p[2], 0) / a.length - b.reduce((s, p) => s + p[2], 0) / b.length);
    c.shadowBlur = 0;
    for (const face of faces) {
      path(c, face.map((p) => [p[0], p[1]]));
      c.closePath();
      c.fillStyle = index === 7 ? "#ffe19bb0" : "#ffc85b28";
      c.fill();
    }
    c.shadowBlur = 10;
    c.shadowColor = "#f4b94d";
    c.strokeStyle = "#ffe29a";
    c.lineWidth = 1.3;
    for (const line of mesh.lines) {
      path(
        c,
        line.map((p) => {
          const z = project(p);
          return [z[0], z[1]];
        })
      );
      c.stroke();
    }
    if (!reduceMotion) {
      const scan = ((now * 0.035) % 96) - 48;
      c.strokeStyle = "#fff1b67a";
      c.lineWidth = 0.7;
      c.beginPath();
      c.moveTo(x - 45 * k, cy + scan * k);
      c.lineTo(x + 45 * k, cy + scan * k);
      c.stroke();
      for (let j = 0; j < 20; j++) {
        const s = sparkSeeds[j];
        const a = s.angle;
        const life = (now * 0.00055 * s.v + s.phase) % 1;
        const rr = (14 + 21 * life) * k;
        c.globalAlpha = fade * (0.15 + 0.6 * Math.sin(life * Math.PI));
        c.fillStyle = "#fff0a7";
        c.beginPath();
        c.arc(x + Math.cos(a + now * 0.001) * rr, platform - life * 118 * k, s.size * 0.7, 0, Math.PI * 2);
        c.fill();
      }
    }
    c.globalAlpha = fade;
    c.shadowBlur = 5;
    c.shadowColor = "#967031";
    c.fillStyle = "#ffe7a5";
    c.font = (small ? "bold 10px" : "600 12px") + " system-ui,sans-serif";
    c.textAlign = "center";
    c.fillText(holoLabels[index][0], x, cy - 60 * k - 6);
    c.shadowBlur = 0;
    c.fillStyle = "#eac98c";
    c.font = (small ? "8px" : "10px") + " system-ui,sans-serif";
    c.fillText(holoLabels[index][1], x, cy - 60 * k + 8);
    c.restore();
  }

  const holoBounds = [
    [11, 23, 384, 376],
    [475, 39, 374, 369],
    [909, 89, 410, 280],
    [1356, 29, 383, 370],
    [60, 462, 328, 391],
    [553, 466, 225, 386],
    [913, 481, 396, 357],
    [1383, 492, 333, 328],
  ];

  const holoAtlas = new Image();
  let holoReady = false;
  holoAtlas.onload = () => {
    holoReady = true;
  };
  const holoSrc = journey.getAttribute("data-holo-atlas");
  if (holoSrc) holoAtlas.src = holoSrc;

  const holoSurface = document.createElement("canvas");
  holoSurface.width = 420;
  holoSurface.height = 420;
  const hs = holoSurface.getContext("2d");

  function drawHologram(c, index, node, camState, width, height, now, elapsed, reduceMotion) {
    if (index < 0 || (!reduceMotion && elapsed < 925)) return;
    if (!holoReady) {
      drawWireHologram(c, index, node, camState, width, height, now, elapsed, reduceMotion);
      return;
    }
    const [px, py] = screenPoint(node, camState, width, height);
    const small = width < 520;
    const fade = reduceMotion ? 1 : clamp((elapsed - 925) / 325, 0, 1);
    const size = Math.min(small ? 112 : 184, height * 0.34, width * 0.3);
    const buffer = 420;
    const [sx, sy, sw, sh] = holoBounds[index];
    const aspect = sw / sh;
    const iconW = aspect >= 1 ? size : size * aspect;
    const iconH = aspect >= 1 ? size / aspect : size;
    const x = clamp(px, Math.max(iconW * 0.55 + 10, small ? 70 : 110), width - Math.max(iconW * 0.55 + 10, small ? 70 : 110));
    const font1 = small ? 9 : 12;
    const font2 = small ? 8 : 10;
    const platform = clamp(py - 13, iconH + 48, height - 25);
    const bob = reduceMotion ? 0 : Math.sin(now * 0.0022 + index * 0.7) * 3.5;
    const bottom = platform - 15 - bob;
    const top = bottom - iconH;
    const cy = top + iconH / 2;
    const scaleIn = reduceMotion ? 1 : 0.9 + 0.1 * fade;
    const rock = reduceMotion ? 0 : Math.sin(now * 0.0012 + index * 0.8);
    const xScale = 1 - 0.047 * (1 - Math.cos(now * 0.0015));

    c.save();
    c.globalAlpha = fade;
    const cone = c.createLinearGradient(x, top, x, platform);
    cone.addColorStop(0, "#ffdb7b00");
    cone.addColorStop(0.6, "#ffce6512");
    cone.addColorStop(1, "#fff3bc66");
    c.fillStyle = cone;
    c.beginPath();
    c.moveTo(x - iconW * 0.46, top);
    c.lineTo(x + iconW * 0.46, top);
    c.lineTo(x + 15, platform);
    c.lineTo(x - 15, platform);
    c.closePath();
    c.fill();

    c.strokeStyle = "#ffe1a0a0";
    c.lineWidth = 1;
    c.shadowColor = "#efb54e";
    c.shadowBlur = 10;
    c.beginPath();
    c.moveTo(px, py);
    c.lineTo(x, platform);
    c.stroke();

    for (const r of [18, 29, 43]) {
      c.beginPath();
      c.ellipse(x, platform, r * (small ? 0.75 : 1.12), r * 0.29 * (small ? 0.75 : 1.12), 0, 0, Math.PI * 2);
      c.strokeStyle = r === 43 ? "#eec16a77" : "#ffdf9fb0";
      c.stroke();
    }
    const rot = reduceMotion ? 0 : now * 0.0029;
    c.beginPath();
    c.ellipse(x, platform, small ? 34 : 49, small ? 10 : 15, 0, rot, rot + 1.7);
    c.lineWidth = 2;
    c.strokeStyle = "#fff0be";
    c.stroke();

    hs.setTransform(1, 0, 0, 1, 0, 0);
    hs.clearRect(0, 0, buffer, buffer);
    const bw = aspect >= 1 ? buffer : buffer * aspect;
    const bh = aspect >= 1 ? buffer / aspect : buffer;
    const bx = (buffer - bw) / 2;
    const by = (buffer - bh) / 2;
    hs.globalCompositeOperation = "source-over";
    hs.globalAlpha = 1;
    hs.drawImage(holoAtlas, sx, sy, sw, sh, bx, by, bw, bh);
    if (!reduceMotion) {
      const scan = ((now * 0.065 + index * 12) % (bh + 85)) - 43 + by;
      const beam = hs.createLinearGradient(0, scan - 26, 0, scan + 26);
      beam.addColorStop(0, "rgba(255,232,167,0)");
      beam.addColorStop(0.44, "rgba(255,233,179,.12)");
      beam.addColorStop(0.5, "rgba(255,250,220,.57)");
      beam.addColorStop(0.6, "rgba(255,233,179,.16)");
      beam.addColorStop(1, "rgba(255,232,167,0)");
      hs.globalCompositeOperation = "source-atop";
      hs.fillStyle = beam;
      hs.fillRect(bx, scan - 26, bw, 52);
      hs.globalCompositeOperation = "source-over";
    }

    c.save();
    c.translate(x, cy);
    if (!reduceMotion) c.rotate(rock * 0.035);
    c.scale(scaleIn * (reduceMotion ? 1 : xScale), scaleIn);
    c.globalAlpha = fade * (reduceMotion ? 1 : 0.975 + 0.025 * Math.sin(now * 0.004));
    c.shadowColor = "#f2b94f";
    c.shadowBlur = small ? 7 : 13;
    c.drawImage(holoSurface, bx, by, bw, bh, -iconW / 2, -iconH / 2, iconW, iconH);
    c.restore();

    if (!reduceMotion) {
      c.save();
      c.shadowBlur = 6;
      c.shadowColor = "#fbc86d";
      for (let j = 0; j < 20; j++) {
        const s = sparkSeeds[j];
        const life = (now * 0.00055 * s.v + s.phase) % 1;
        const rr = (14 + 21 * life) * (small ? 0.8 : 1.2);
        c.globalAlpha = fade * (0.15 + 0.6 * Math.sin(life * Math.PI));
        c.fillStyle = "#fff0a7";
        c.beginPath();
        c.arc(x + Math.cos(s.angle + now * 0.001) * rr, platform - life * (iconH + 15), s.size * 0.7, 0, Math.PI * 2);
        c.fill();
      }
      c.restore();
    }

    const ty = Math.max(font1 + 2, top - 19);
    c.globalAlpha = fade;
    c.textAlign = "center";
    c.font = "bold " + font1 + "px sans-serif";
    c.shadowBlur = 0;
    c.fillStyle = "#ffe7a5";
    c.fillText(holoLabels[index][0], x, ty);
    const labelW1 = c.measureText(holoLabels[index][0]).width;
    c.shadowBlur = 0;
    c.font = font2 + "px sans-serif";
    c.fillStyle = "#eac98c";
    c.fillText(holoLabels[index][1], x, ty + font1 + 2);
    const labelW = Math.max(labelW1, c.measureText(holoLabels[index][1]).width);
    const padX = small ? 18 : 28;
    const padY = small ? 14 : 20;
    const rect = {
      left: Math.min(x - iconW * 0.55, x - labelW * 0.6) - padX,
      right: Math.max(x + iconW * 0.55, x + labelW * 0.6) + padX,
      top: ty - font1 - padY,
      bottom: platform + 16,
    };
    c.restore();
    return rect;
  }

  function drawEnergy(c, index, elapsed, t, reduceMotion) {
    if (index < 0) return;
    const route = paths[index];
    const progress = reduceMotion ? 1 : clamp(elapsed / 1200, 0, 1);
    const n = Math.max(2, Math.floor(progress * (route.length - 1)) + 1);
    const partial = route.slice(0, n);
    c.save();
    c.lineCap = "round";
    c.lineJoin = "round";
    for (let k = 0; k < 5; k++) {
      const pts = partial.map((p, i) => {
        const f = i / (route.length - 1);
        const nn = normal(route, i);
        const wave = Math.sin(f * 24 + k * 2.1 - (reduceMotion ? 0 : t * 0.007));
        const r = (k - 2) * 2.7 + wave * 3.8;
        return [p[0] + nn[0] * r, p[1] + nn[1] * r];
      });
      path(c, pts);
      c.strokeStyle = k === 2 ? "#fff9d7" : "#ffcb69";
      c.shadowColor = "#ffc24d";
      c.shadowBlur = k === 2 ? 13 : 8;
      c.globalAlpha = k === 2 ? 0.86 : 0.5;
      c.lineWidth = k === 2 ? 2.7 : 1.5;
      c.stroke();
    }
    if (!reduceMotion) {
      for (const s of sparkSeeds) {
        const q = ((t * 0.00042 * s.v + s.phase) % 1) * progress;
        const pos = along(route, q);
        const spread = 8 + 18 * Math.sin(q * Math.PI);
        c.globalAlpha = 0.25 + 0.65 * Math.sin(q * Math.PI);
        c.fillStyle = "#fff1b2";
        c.shadowColor = "#fbb756";
        c.shadowBlur = 8;
        c.beginPath();
        c.arc(pos[0] + Math.cos(s.angle + t * 0.001) * spread, pos[1] + Math.sin(s.angle + t * 0.001) * spread, s.size, 0, Math.PI * 2);
        c.fill();
      }
      const age = (elapsed - 980) / 950;
      if (age > 0 && age < 1) {
        const p = data[index].p;
        c.globalAlpha = (1 - age) * 0.9;
        for (const s of sparkSeeds) {
          const r = age * 92 * s.v;
          c.beginPath();
          c.arc(p[0] + Math.cos(s.angle) * r, p[1] + Math.sin(s.angle) * r + age * age * 22, s.size * (1 - age * 0.5), 0, Math.PI * 2);
          c.fill();
        }
      }
    }
    c.restore();
  }

  const $ = (id) => document.getElementById(id);
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");

  const tree = document.createElement("canvas");
  tree.width = WW * 1.5;
  tree.height = WH * 1.5;
  const tc = tree.getContext("2d");
  tc.scale(1.5, 1.5);
  makeTree(tc);

  const art = new Image();
  let artReady = false;
  art.onload = () => {
    artReady = true;
  };
  const treeArtSrc = journey.getAttribute("data-tree-art");
  if (treeArtSrc) art.src = treeArtSrc;

  let w = 1;
  let h = 1;
  let dpr = 1;
  let unit = 400;
  let base = 0;
  let active = -1;
  let cam = { cx: WW / 2, cy: WH / 2, z: 1 };
  let from = { ...cam };
  let target = { ...cam };
  let started = 0;
  let selectedAt = 0;
  let raf = 0;

  // Exclusive How It Works tree sound engine (12.5% master volume, Web Audio API only)
  const TREE_MASTER_VOL = 0.125;
  let treeAudioCtx = null;
  let treeMasterGain = null;
  let treeNoiseBuf = null;
  let activeVoiceStops = [];
  let holoTimerId = null;
  let scrollAudioTimerId = null;
  let lastCueAt = 0;
  let audioTornDown = false;

  const getNoiseBuffer = (ctx) => {
    if (treeNoiseBuf && treeNoiseBuf.sampleRate === ctx.sampleRate) return treeNoiseBuf;
    const len = Math.floor(ctx.sampleRate * 1.2);
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const ch = buf.getChannelData(0);
    let b0 = 0;
    let b1 = 0;
    let b2 = 0;
    for (let i = 0; i < len; i++) {
      const white = Math.random() * 2 - 1;
      b0 = 0.99765 * b0 + white * 0.099046;
      b1 = 0.963 * b1 + white * 0.2965164;
      b2 = 0.57 * b2 + white * 1.0526913;
      ch[i] = (b0 + b1 + b2 + white * 0.1848) * 0.16;
    }
    treeNoiseBuf = buf;
    return buf;
  };

  const ensureTreeAudio = (allowCreate = false) => {
    if (audioTornDown) return null;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    if (!treeAudioCtx && allowCreate) {
      try {
        treeAudioCtx = new Ctor();
        treeMasterGain = treeAudioCtx.createGain();
        treeMasterGain.gain.value = TREE_MASTER_VOL;
        treeMasterGain.connect(treeAudioCtx.destination);
      } catch (_) {
        treeAudioCtx = null;
        treeMasterGain = null;
        return null;
      }
    }
    if (treeAudioCtx && treeAudioCtx.state === "suspended" && allowCreate) {
      try {
        const p = treeAudioCtx.resume();
        if (p && typeof p.catch === "function") p.catch(() => {});
      } catch (_) {}
    }
    return treeAudioCtx && treeMasterGain ? { ctx: treeAudioCtx, out: treeMasterGain } : null;
  };

  const unlockTreeAudio = () => {
    ensureTreeAudio(true);
  };

  ["pointerdown", "keydown"].forEach((evt) => {
    document.addEventListener(evt, unlockTreeAudio, { capture: true, passive: true });
  });

  const stopAllTreeVoices = (immediate = false) => {
    const stops = activeVoiceStops.splice(0, activeVoiceStops.length);
    stops.forEach((fn) => {
      try {
        fn(immediate);
      } catch (_) {}
    });
  };

  const clearTreeAudioTimers = () => {
    if (holoTimerId) {
      window.clearTimeout(holoTimerId);
      holoTimerId = null;
    }
    if (scrollAudioTimerId) {
      window.clearTimeout(scrollAudioTimerId);
      scrollAudioTimerId = null;
    }
  };

  const registerVoice = (gainNode, nodes, ctx, endAt) => {
    let stopped = false;
    const stopFn = (immediate) => {
      if (stopped) return;
      stopped = true;
      const now = ctx.currentTime;
      try {
        gainNode.gain.cancelScheduledValues(now);
        gainNode.gain.setValueAtTime(Math.max(0.0001, gainNode.gain.value || 0.0001), now);
        gainNode.gain.exponentialRampToValueAtTime(0.0001, now + (immediate ? 0.01 : 0.025));
      } catch (_) {}
      nodes.forEach((n) => {
        try {
          n.stop(now + (immediate ? 0.015 : 0.03));
        } catch (_) {}
      });
    };
    activeVoiceStops.push(stopFn);
    const msLeft = Math.max(120, Math.round((endAt - ctx.currentTime) * 1000) + 80);
    window.setTimeout(() => {
      const idx = activeVoiceStops.indexOf(stopFn);
      if (idx !== -1) activeVoiceStops.splice(idx, 1);
    }, msLeft);
  };

  // Helper: execute immediately when AudioContext is running, or right after first-gesture resume
  const withRunningTreeAudio = (fromGesture, fn) => {
    const audio = ensureTreeAudio(fromGesture);
    if (!audio) return;
    if (audio.ctx.state === "running") {
      fn(audio);
      return;
    }
    if (fromGesture) {
      try {
        const res = audio.ctx.resume();
        if (res && typeof res.then === "function") {
          res.then(() => {
            if (!audioTornDown && treeAudioCtx && treeMasterGain && treeAudioCtx.state === "running") {
              fn({ ctx: treeAudioCtx, out: treeMasterGain });
            }
          }).catch(() => {});
        }
      } catch (_) {}
    }
  };

  // Soft magical wind sweep on branch traversal
  const playBranchTraversalSound = (stageIdx, fromGesture) => {
    withRunningTreeAudio(fromGesture, ({ ctx, out }) => {
    stopAllTreeVoices(false);
    const now = ctx.currentTime;
    const dur = 0.52;

    const src = ctx.createBufferSource();
    src.buffer = getNoiseBuffer(ctx);
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.setValueAtTime(1.65, now);
    filter.frequency.setValueAtTime(300, now);
    filter.frequency.exponentialRampToValueAtTime(920 + stageIdx * 52, now + 0.24);
    filter.frequency.exponentialRampToValueAtTime(520, now + dur);

    const voiceGain = ctx.createGain();
    voiceGain.gain.setValueAtTime(0.0001, now);
    voiceGain.gain.linearRampToValueAtTime(0.62, now + 0.14);
    voiceGain.gain.exponentialRampToValueAtTime(0.0001, now + dur);

    const shimmerOsc = ctx.createOscillator();
    shimmerOsc.type = "sine";
    const baseHz = 440 + stageIdx * 32;
    shimmerOsc.frequency.setValueAtTime(baseHz, now);
    shimmerOsc.frequency.exponentialRampToValueAtTime(baseHz * 1.28, now + dur * 0.9);
    const shimmerGain = ctx.createGain();
    shimmerGain.gain.setValueAtTime(0.0001, now);
    shimmerGain.gain.linearRampToValueAtTime(0.11, now + 0.14);
    shimmerGain.gain.exponentialRampToValueAtTime(0.0001, now + dur * 0.95);

    src.connect(filter);
    filter.connect(voiceGain);
    voiceGain.connect(out);
    shimmerOsc.connect(shimmerGain);
    shimmerGain.connect(out);

    src.start(now);
    src.stop(now + dur + 0.02);
    shimmerOsc.start(now);
    shimmerOsc.stop(now + dur + 0.02);
    registerVoice(voiceGain, [src, shimmerOsc], ctx, now + dur + 0.02);
    });
  };

  // Gentle crystalline resonance synchronized with hologram materialization
  const playHologramResonanceSound = (stageIdx) => {
    withRunningTreeAudio(false, ({ ctx, out }) => {
    stopAllTreeVoices(false);
    const now = ctx.currentTime;
    const dur = 0.66;
    const notes = [528, 594, 660, 704, 792, 880, 990, 1056];
    const rootHz = notes[stageIdx % notes.length];

    const voiceGain = ctx.createGain();
    voiceGain.gain.setValueAtTime(0.0001, now);
    voiceGain.gain.linearRampToValueAtTime(0.55, now + 0.018);
    voiceGain.gain.exponentialRampToValueAtTime(0.0001, now + dur);
    voiceGain.connect(out);

    const osc1 = ctx.createOscillator();
    osc1.type = "sine";
    osc1.frequency.setValueAtTime(rootHz, now);

    const osc2 = ctx.createOscillator();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(rootHz * 2.0, now);
    const g2 = ctx.createGain();
    g2.gain.value = 0.32;

    const osc3 = ctx.createOscillator();
    osc3.type = "triangle";
    osc3.frequency.setValueAtTime(rootHz * 3.01, now);
    const g3 = ctx.createGain();
    g3.gain.value = 0.1;

    osc1.connect(voiceGain);
    osc2.connect(g2);
    g2.connect(voiceGain);
    osc3.connect(g3);
    g3.connect(voiceGain);

    [osc1, osc2, osc3].forEach((o) => {
      o.start(now);
      o.stop(now + dur + 0.02);
    });
    registerVoice(voiceGain, [osc1, osc2, osc3], ctx, now + dur + 0.02);
    });
  };

  // Reverse wind sweep when returning to whole-tree overview
  const playOverviewReturnSound = (fromGesture) => {
    withRunningTreeAudio(fromGesture, ({ ctx, out }) => {
    stopAllTreeVoices(false);
    const now = ctx.currentTime;
    const dur = 0.48;

    const src = ctx.createBufferSource();
    src.buffer = getNoiseBuffer(ctx);
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.setValueAtTime(1.5, now);
    filter.frequency.setValueAtTime(1020, now);
    filter.frequency.exponentialRampToValueAtTime(280, now + dur);

    const voiceGain = ctx.createGain();
    voiceGain.gain.setValueAtTime(0.0001, now);
    voiceGain.gain.exponentialRampToValueAtTime(0.56, now + dur * 0.62);
    voiceGain.gain.exponentialRampToValueAtTime(0.0001, now + dur);

    const breathOsc = ctx.createOscillator();
    breathOsc.type = "sine";
    breathOsc.frequency.setValueAtTime(590, now);
    breathOsc.frequency.exponentialRampToValueAtTime(360, now + dur);
    const breathGain = ctx.createGain();
    breathGain.gain.setValueAtTime(0.0001, now);
    breathGain.gain.linearRampToValueAtTime(0.08, now + dur * 0.55);
    breathGain.gain.exponentialRampToValueAtTime(0.0001, now + dur);

    src.connect(filter);
    filter.connect(voiceGain);
    voiceGain.connect(out);
    breathOsc.connect(breathGain);
    breathGain.connect(out);

    src.start(now);
    src.stop(now + dur + 0.02);
    breathOsc.start(now);
    breathOsc.stop(now + dur + 0.02);
    registerVoice(voiceGain, [src, breathOsc], ctx, now + dur + 0.02);
    });
  };

  const triggerTreeStageAudio = (index, prevIndex, fromScroll) => {
    clearTreeAudioTimers();
    const runCue = () => {
      const nowMs = performance.now();
      if (nowMs - lastCueAt < 140) return;
      lastCueAt = nowMs;

      if (index >= 0) {
        playBranchTraversalSound(index, !fromScroll);
        const holoDelay = reduce.matches ? 120 : 925;
        holoTimerId = window.setTimeout(() => {
          holoTimerId = null;
          if (active === index && !audioTornDown) {
            playHologramResonanceSound(index);
          }
        }, holoDelay);
      } else if (prevIndex >= 0) {
        playOverviewReturnSound(!fromScroll);
      }
    };

    if (fromScroll) {
      scrollAudioTimerId = window.setTimeout(() => {
        scrollAudioTimerId = null;
        if (active === index && !audioTornDown) runCue();
      }, 120);
    } else {
      runCue();
    }
  };

  const teardownTreeAudio = (closeCtx = false) => {
    clearTreeAudioTimers();
    stopAllTreeVoices(true);
    if (closeCtx) {
      audioTornDown = true;
      if (treeAudioCtx) {
        try {
          const p = treeAudioCtx.close();
          if (p && typeof p.catch === "function") p.catch(() => {});
        } catch (_) {}
        treeAudioCtx = null;
        treeMasterGain = null;
      }
    }
  };

  function destination(index) {
    const fit = Math.min(w / WW, h / WH) * 0.99;
    if (index < 0) return { cx: WW / 2, cy: WH / 2, z: fit };
    const p = data[index].p;
    const root = mainBranches[index][0];
    const small = w < 550;
    const z = fit * (small ? 2.15 : 2.5);
    const hx = w / (2 * z);
    const hy = h / (2 * z);
    const cx = hx < WW / 2 ? clamp(mix(root[0], p[0], 0.79), hx, WW - hx) : WW / 2;
    const cy = hy < WH / 2 ? clamp(mix(root[1], p[1], 0.76), hy, WH - hy) : WH / 2;
    return { cx, cy, z };
  }

  function setCamera(index, immediate = false) {
    from = { ...cam };
    target = destination(index);
    started = performance.now();
    if (immediate || reduce.matches) {
      cam = { ...target };
      from = { ...target };
    }
  }

  function getStickyOffset() {
    const navWrap = document.querySelector(".aura-nav-wrap");
    return navWrap ? Math.ceil(navWrap.getBoundingClientRect().height) : 0;
  }

  function resize() {
    const navH = getStickyOffset();
    const vh = window.innerHeight;
    const availH = Math.max(vh - navH, window.innerWidth < 480 ? 540 : 480);
    journey.style.setProperty("--hiw-top", `${navH}px`);
    journey.style.setProperty("--hiw-view", `${availH}px`);

    unit = Math.max(290, Math.round(availH * 0.65));
    journey.style.setProperty("--hiw-step", `${unit}px`);

    const box = scene.getBoundingClientRect();
    w = Math.max(1, box.width);
    h = Math.max(1, box.height);
    dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    base = Math.max(0, Math.round(journey.offsetTop - navH));
    setCamera(active, true);
  }

  const nodeButtons = data.map((d, i) => {
    const b = document.createElement("button");
    b.className = "aura-hiw-branch-node";
    b.type = "button";
    b.setAttribute("aria-label", `Branch ${i + 1}: ${d.title}`);
    const n = document.createElement("b");
    n.textContent = String(i + 1).padStart(2, "0");
    const lab = document.createElement("span");
    lab.className = "node-name";
    lab.textContent = d.short;
    b.append(n, lab);
    b.addEventListener("click", () => navigate(i));
    $("nodeLayer").append(b);
    return b;
  });

  const railButtons = data.map((d, i) => {
    const b = document.createElement("button");
    b.className = "aura-hiw-rail-step";
    b.type = "button";
    b.setAttribute("aria-label", `Stage ${i + 1}: ${d.title}`);
    const n = document.createElement("i");
    n.textContent = String(i + 1).padStart(2, "0");
    const lab = document.createElement("span");
    lab.textContent = d.short;
    b.append(n, lab);
    b.addEventListener("click", () => navigate(i));
    $("steps").append(b);
    return b;
  });

  function show(index, immediate = false, fromScroll = false) {
    index = clamp(index, -1, 7);
    const prevActive = active;
    const changed = index !== active;
    active = index;
    const d = data[index];
    $("kicker").textContent = d ? `Stage ${String(index + 1).padStart(2, "0")} of 08` : "The living journey";
    $("title").textContent = d ? d.title : "One herb. Eight connected stages.";
    $("desc").textContent = d
      ? d.desc
      : "Follow the golden branches from botanical collection to consumer verification. Each stage adds a record to the herb's traceable history.";
    $("recordLabel").textContent = d ? "Information recorded" : "Explore the tree";
    $("fields").replaceChildren(
      ...(d ? d.fields : ["Click a branch", "Scroll down", "Reverse to return"]).map((text) => {
        const e = document.createElement("span");
        e.textContent = text;
        return e;
      })
    );
    $("counter").textContent = d ? `${String(index + 1).padStart(2, "0")} / 08` : "Overview · 8 stages";
    $("railFill").style.width = `${index < 0 ? 0 : (index / 7) * 100}%`;
    $("prev").disabled = index === -1;
    $("next").disabled = index === 7;
    $("next").textContent = index < 0 ? "Explore roots →" : "Next branch →";

    nodeButtons.forEach((b, i) => {
      b.classList.toggle("active", i === index);
      b.classList.toggle("dim", index >= 0 && i !== index);
      b.setAttribute("aria-current", i === index ? "step" : "false");
    });

    railButtons.forEach((b, i) => {
      b.classList.toggle("active", i === index);
      b.classList.toggle("seen", i < index);
      b.setAttribute("aria-current", i === index ? "step" : "false");
    });

    if (changed || immediate) {
      setCamera(index, immediate);
      selectedAt = performance.now();
      const panelBody = $("panelBody");
      if (changed && !reduce.matches && panelBody && panelBody.animate) {
        panelBody.animate(
          [
            { opacity: 0.15, transform: "translateY(10px)" },
            { opacity: 1, transform: "translateY(0)" },
          ],
          { duration: 620, easing: "ease-out" }
        );
      }
      if (changed) {
        triggerTreeStageAudio(index, prevActive, fromScroll);
      }
    }
  }

  function navigate(index) {
    index = clamp(index, -1, 7);
    show(index, false, false);
    window.scrollTo({ top: base + (index + 1) * unit, behavior: "instant" });
  }

  function scrollStage() {
    const step = clamp(Math.round((window.scrollY - base) / unit) - 1, -1, 7);
    if (step !== active) show(step, false, true);
  }

  function draw(now) {
    if (document.hidden) {
      raf = 0;
      return;
    }
    const progress = reduce.matches ? 1 : clamp((now - started) / 1100, 0, 1);
    const e = progress < 0.5 ? 4 * progress ** 3 : 1 - (-2 * progress + 2) ** 3 / 2;
    cam = {
      cx: mix(from.cx, target.cx, e),
      cy: mix(from.cy, target.cy, e),
      z:
        mix(from.z, target.z, e) *
        (1 - (!reduce.matches && active >= 0 && from.z > target.z * 0.8 ? 0.14 * Math.sin(Math.PI * progress) : 0)),
    };
    if (active >= 0) {
      const hx = w / (2 * cam.z);
      const hy = h / (2 * cam.z);
      if (hx < WW / 2) cam.cx = clamp(cam.cx, hx, WW - hx);
      if (hy < WH / 2) cam.cy = clamp(cam.cy, hy, WH - hy);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawSky(ctx, w, h, reduce.matches ? 0 : now, cam);
    if (artReady) {
      const cover = Math.max(w / WW, h / WH);
      ctx.save();
      ctx.globalAlpha = 0.22;
      ctx.drawImage(art, (w - WW * cover) / 2, (h - WH * cover) / 2, WW * cover, WH * cover);
      ctx.restore();
    }

    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.scale(cam.z, cam.z);
    ctx.translate(-cam.cx, -cam.cy);
    ctx.drawImage(artReady ? art : tree, 0, 0, WW, WH);
    drawLight(ctx, active, now - selectedAt, now, reduce.matches);
    drawEnergy(ctx, active, now - selectedAt, now, reduce.matches);
    ctx.restore();

    let holoRect = null;
    if (active >= 0) {
      holoRect = drawHologram(ctx, active, data[active].p, cam, w, h, now, now - selectedAt, reduce.matches);
    }

    nodeButtons.forEach((b, i) => {
      const [x, rawY] = screenPoint(data[i].p, cam, w, h);
      const y = i === active ? rawY + 22 : rawY;
      b.style.left = `${x}px`;
      b.style.top = `${y}px`;
      const isOut = x < 12 || x > w - 12 || y < 12 || y > h - 12;
      b.classList.toggle("out", isOut);
      const overlapsHolo =
        Boolean(holoRect) &&
        i !== active &&
        x > holoRect.left &&
        x < holoRect.right &&
        y > holoRect.top &&
        y < holoRect.bottom;
      b.classList.toggle("holo-occluded", overlapsHolo);
      const hiddenFromInteraction = isOut || overlapsHolo;
      if (hiddenFromInteraction) {
        if (document.activeElement === b) b.blur();
        b.tabIndex = -1;
        b.setAttribute("aria-hidden", "true");
      } else {
        b.tabIndex = 0;
        b.removeAttribute("aria-hidden");
      }
    });

    raf = document.hidden ? 0 : window.requestAnimationFrame(draw);
  }

  function distanceSegment(p, a, b) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const t = clamp(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1), 0, 1);
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  }

  canvas.addEventListener("click", (ev) => {
    const r = canvas.getBoundingClientRect();
    const p = [(ev.clientX - r.left - w / 2) / cam.z + cam.cx, (ev.clientY - r.top - h / 2) / cam.z + cam.cy];
    let best = Infinity;
    let which = -1;
    mainBranches.forEach((route, i) => {
      for (let j = 1; j < route.length; j++) {
        const d = distanceSegment(p, route[j - 1], route[j]);
        if (d < best) {
          best = d;
          which = i;
        }
      }
    });
    if (best * cam.z < 25) navigate(which);
  });

  $("overview").addEventListener("click", () => navigate(-1));
  $("prev").addEventListener("click", () => navigate(active - 1));
  $("next").addEventListener("click", () => navigate(active + 1));

  window.addEventListener("scroll", scrollStage, { passive: true });
  window.addEventListener("load", () => {
    resize();
    scrollStage();
  });
  window.addEventListener("resize", () => {
    resize();
    scrollStage();
  });

  document.addEventListener("keydown", (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      navigate(active + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      navigate(active - 1);
    }
  });

  if ("ResizeObserver" in window) {
    new ResizeObserver(() => {
      const r = scene.getBoundingClientRect();
      if (Math.abs(r.width - w) > 1 || Math.abs(r.height - h) > 1) resize();
    }).observe(scene);
  }

  resize();
  show(-1, true);
  scrollStage();
  if (!document.hidden) {
    raf = window.requestAnimationFrame(draw);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      teardownTreeAudio(false);
      if (raf) {
        window.cancelAnimationFrame(raf);
        raf = 0;
      }
    } else if (!raf) {
      raf = window.requestAnimationFrame(draw);
    }
  });
  window.addEventListener("pagehide", () => teardownTreeAudio(true));
  window.addEventListener("beforeunload", () => teardownTreeAudio(true));
});
