/**
 * Canvas visuals for the Falcon-inspired overview cards.
 *
 * Both are DPR-aware and redraw on resize via ResizeObserver. They are
 * deliberately lightweight: no animation loops run when the element is not
 * visible, and reduced-motion is respected.
 */

const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Set up a DPR-correct backing store. Returns the 2D context or null. */
function prepare(canvas) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(1, rect.width);
  const h = Math.max(1, rect.height);
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

/**
 * Observe size changes and redraw. Returns a teardown function.
 * Draw callbacks receive ({ ctx, w, h, t }).
 */
function mount(canvas, draw, { animate = false } = {}) {
  let frame = 0;
  let raf = 0;
  let running = false;
  let visible = true;

  const paint = () => {
    const setup = prepare(canvas);
    if (!setup) return;
    draw({ ...setup, t: frame });
  };

  const loop = () => {
    if (!running) return;
    frame += 1;
    paint();
    raf = requestAnimationFrame(loop);
  };

  const start = () => {
    if (running || !animate || reduceMotion() || !visible) return;
    running = true;
    raf = requestAnimationFrame(loop);
  };
  const stop = () => { running = false; cancelAnimationFrame(raf); };

  const ro = new ResizeObserver(() => paint());
  ro.observe(canvas);

  // Pause work when scrolled out of view — avoids burning CPU off-screen.
  const io = new IntersectionObserver((entries) => {
    visible = entries[0]?.isIntersecting ?? true;
    if (visible) { paint(); start(); } else { stop(); }
  }, { threshold: 0.05 });
  io.observe(canvas);

  paint();
  start();

  return () => { stop(); ro.disconnect(); io.disconnect(); };
}

/**
 * Sparkle: a small four-point star with a soft glow, used as the "Automate"
 * affordance on the assistant card.
 */
export function drawSparkle(canvas) {
  return mount(canvas, ({ ctx, w, h, t }) => {
    const cx = w / 2;
    const cy = h / 2;
    const pulse = reduceMotion() ? 1 : 0.86 + Math.sin(t / 26) * 0.14;

    const star = (radius, inner, rotation, alpha) => {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(rotation);
      ctx.beginPath();
      for (let i = 0; i < 8; i += 1) {
        const angle = (Math.PI / 4) * i;
        const r = i % 2 === 0 ? radius : inner;
        const x = Math.cos(angle) * r;
        const y = Math.sin(angle) * r;
        if (i === 0) ctx.moveTo(x, y); else ctx.quadraticCurveTo(0, 0, x, y);
      }
      ctx.closePath();
      ctx.fillStyle = `rgba(255, 105, 0, ${alpha})`;
      ctx.fill();
      ctx.restore();
    };

    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, Math.min(w, h) / 2);
    glow.addColorStop(0, 'rgba(255, 105, 0, 0.22)');
    glow.addColorStop(1, 'rgba(255, 105, 0, 0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, w, h);

    const base = Math.min(w, h) * 0.42 * pulse;
    star(base, base * 0.3, 0, 0.95);
    star(base * 0.55, base * 0.16, Math.PI / 4, 0.5);
  }, { animate: true });
}

/**
 * Decision flow: five warm orange ribbons fanning out on the left and
 * converging into a tight optimised decision node on the right, with white
 * hairline threads tracing each ribbon's centre.
 */
export function drawDecisionFlow(canvas) {
  return mount(canvas, ({ ctx, w, h, t }) => {
    const nodeX = w * 0.84;
    const nodeY = h / 2;
    const startX = w * 0.06;
    const phase = reduceMotion() ? 0 : t / 60;

    const ribbons = [
      { offset: -0.36, thickness: 0.115, alpha: 0.30 },
      { offset: -0.19, thickness: 0.135, alpha: 0.48 },
      { offset: 0.0, thickness: 0.155, alpha: 0.95 },
      { offset: 0.19, thickness: 0.135, alpha: 0.62 },
      { offset: 0.36, thickness: 0.115, alpha: 0.38 },
    ];

    ribbons.forEach((ribbon, index) => {
      const drift = reduceMotion() ? 0 : Math.sin(phase + index * 0.7) * h * 0.012;
      const y0 = nodeY + ribbon.offset * h + drift;
      const thickness = ribbon.thickness * h;

      // Centre line of the ribbon: fan on the left, converge on the right.
      const c1x = startX + (nodeX - startX) * 0.42;
      const c2x = startX + (nodeX - startX) * 0.72;

      const edge = (sign) => {
        const t0 = thickness / 2 * sign;
        const tEnd = thickness * 0.13 * sign;
        return {
          sx: startX, sy: y0 + t0,
          c1x, c1y: y0 + t0 * 0.92,
          c2x, c2y: nodeY + (y0 - nodeY) * 0.18 + tEnd,
          ex: nodeX, ey: nodeY + tEnd,
        };
      };

      const top = edge(-1);
      const bottom = edge(1);

      const grad = ctx.createLinearGradient(startX, 0, nodeX, 0);
      grad.addColorStop(0, `rgba(255, 176, 116, ${ribbon.alpha * 0.42})`);
      grad.addColorStop(0.55, `rgba(255, 133, 51, ${ribbon.alpha * 0.85})`);
      grad.addColorStop(1, `rgba(255, 105, 0, ${ribbon.alpha})`);

      ctx.beginPath();
      ctx.moveTo(top.sx, top.sy);
      ctx.bezierCurveTo(top.c1x, top.c1y, top.c2x, top.c2y, top.ex, top.ey);
      ctx.lineTo(bottom.ex, bottom.ey);
      ctx.bezierCurveTo(bottom.c2x, bottom.c2y, bottom.c1x, bottom.c1y, bottom.sx, bottom.sy);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      // White hairline thread along the ribbon centre.
      ctx.beginPath();
      ctx.moveTo(startX, y0);
      ctx.bezierCurveTo(c1x, y0, c2x, nodeY + (y0 - nodeY) * 0.18, nodeX, nodeY);
      ctx.strokeStyle = `rgba(255, 255, 255, ${0.30 + ribbon.alpha * 0.35})`;
      ctx.lineWidth = 0.75;
      ctx.stroke();
    });

    // Convergence node.
    const haloR = h * 0.19;
    const halo = ctx.createRadialGradient(nodeX, nodeY, 0, nodeX, nodeY, haloR);
    halo.addColorStop(0, 'rgba(255, 105, 0, 0.34)');
    halo.addColorStop(1, 'rgba(255, 105, 0, 0)');
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(nodeX, nodeY, haloR, 0, Math.PI * 2);
    ctx.fill();

    ctx.beginPath();
    ctx.arc(nodeX, nodeY, Math.max(4, h * 0.055), 0, Math.PI * 2);
    ctx.fillStyle = '#ff6900';
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#ffffff';
    ctx.stroke();

    // Outbound optimised path.
    ctx.beginPath();
    ctx.moveTo(nodeX + h * 0.075, nodeY);
    ctx.lineTo(w - 4, nodeY);
    ctx.strokeStyle = 'rgba(255, 105, 0, 0.55)';
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }, { animate: true });
}
