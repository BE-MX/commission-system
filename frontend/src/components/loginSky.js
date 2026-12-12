// Keep the sky reproducible across repaints and device pixel ratios.
export function skyRandom(seed) {
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return seed / 4294967296
  }
}

// Each pass fits between coast waves. Only visible map time advances this schedule.
const PASSES = [
  { start: 4500, duration: 1450, x: 0.94, y: 0.04, dx: -0.42, dy: 0.42 },
  { start: 25000, duration: 1250, x: 0.60, y: 0.03, dx: -0.41, dy: 0.26 },
  { start: 55500, duration: 1550, x: 0.98, y: 0.48, dx: -0.36, dy: 0.36 },
]

export function meteorAt(elapsed, width, height, blocks = []) {
  const time = elapsed % 77000
  const pass = PASSES.find(p => time >= p.start && time < p.start + p.duration)
  if (!pass) return null
  const t = (time - pass.start) / pass.duration
  const x = pass.x * width, y = pass.y * height
  const dx = pass.dx * width, dy = pass.dy * height
  // Travel is down and left. End at the first padded copy box, keeping the full fade-out.
  let end = 1
  for (const b of blocks) {
    const enter = Math.max((b.right + 8 - x) / dx, (b.top - 8 - y) / dy, 0)
    const leave = Math.min((b.left - 8 - x) / dx, (b.bottom + 8 - y) / dy)
    if (enter <= leave) end = Math.min(end, enter)
  }
  if (!end) return null
  return {
    x: x + dx * t * end, y: y + dy * t * end,
    angle: Math.atan2(dy, dx), length: Math.hypot(dx, dy) * end * Math.min(0.34, t),
    alpha: Math.sin(Math.PI * t) ** 1.4,
  }
}
