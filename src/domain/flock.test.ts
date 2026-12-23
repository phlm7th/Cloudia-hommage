import { describe, expect, it } from 'vitest';
import { FRAMES, SHELTER, createFlock, fieldTop, settleFlock, sheepFrame, stepFlock, type Mood, type Sheep } from './flock';

/** Small deterministic generator so every run sees the same flock. */
function seeded(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function run(seconds: number, seed: number, visit: (flock: Sheep[], before: Sheep[]) => void) {
  const rng = seeded(seed);
  const flock = createFlock(rng);
  for (let t = 0; t < seconds; t += 1 / 30) {
    const before = flock.map((s) => ({ ...s }));
    stepFlock(flock, 1 / 30, rng);
    visit(flock, before);
  }
}

describe('flock', () => {
  it('starts with three sheep, already grazing so a still picture looks right', () => {
    const flock = createFlock(seeded(1));
    expect(flock).toHaveLength(3);
    for (const s of flock) expect(sheepFrame(s).frame).toBe(FRAMES.headDown);
  });

  it('every sheep walks and grazes within two minutes', () => {
    const seen = [new Set<string>(), new Set<string>(), new Set<string>()];
    run(120, 2, (flock) => flock.forEach((s, i) => seen[i].add(s.mode)));
    for (const modes of seen) {
      expect(modes).toContain('walk');
      expect(modes).toContain('graze');
    }
  });

  it('stays on the meadow and never jumps', () => {
    run(300, 3, (flock, before) =>
      flock.forEach((s, i) => {
        expect(s.x).toBeGreaterThanOrEqual(105);
        expect(s.x).toBeLessThanOrEqual(965);
        expect(s.y).toBeGreaterThanOrEqual(fieldTop(s.x) - 0.01);
        expect(s.y).toBeLessThanOrEqual(850);
        expect(Math.hypot(s.x - before[i].x, s.y - before[i].y)).toBeLessThan(2);
      }),
    );
  });

  it('keeps its feet still unless it is walking', () => {
    run(120, 4, (flock, before) =>
      flock.forEach((s, i) => {
        if (before[i].mode !== 'walk') expect([s.x, s.y]).toEqual([before[i].x, before[i].y]);
      }),
    );
  });

  it('faces the way it walks, turning first', () => {
    let turns = 0;
    run(300, 5, (flock, before) =>
      flock.forEach((s, i) => {
        if (s.mode === 'turn') turns++;
        const dx = s.x - before[i].x;
        if (Math.abs(dx) > 0.01) expect(Math.sign(dx)).toBe(before[i].facing);
      }),
    );
    expect(turns).toBeGreaterThan(0);
  });

  it('only shows frames that exist, and mirrors the ones for walking right', () => {
    run(300, 6, (flock) =>
      flock.forEach((s) => {
        const f = sheepFrame(s);
        expect(Number.isInteger(f.frame)).toBe(true);
        expect(f.frame).toBeGreaterThanOrEqual(0);
        expect(f.frame).toBeLessThan(FRAMES.count);
        if (s.mode === 'walk') expect(f.mirror).toBe(s.facing === 1);
      }),
    );
  });

  it('sheep do not settle on top of each other', () => {
    run(300, 7, (flock) => {
      const still = flock.filter((s) => s.mode === 'graze');
      for (const a of still) for (const b of still) {
        if (a !== b) expect(Math.hypot(a.x - b.x, (a.y - b.y) * 2)).toBeGreaterThan(100);
      }
    });
  });
});

describe('flock at night and in the rain', () => {
  const DAY: Mood = { night: false, rain: false };
  const NIGHT: Mood = { night: true, rain: false };
  const RAIN: Mood = { night: false, rain: true };
  const RAINY_NIGHT: Mood = { night: true, rain: true };

  function live(flock: Sheep[], seconds: number, mood: Mood, rng: () => number, visit?: () => void) {
    for (let t = 0; t < seconds; t += 1 / 30) {
      stepFlock(flock, 1 / 30, rng, mood);
      visit?.();
    }
  }
  const sheltered = (flock: Sheep[]) => flock.every((s, i) => s.x === SHELTER[i].x && s.y === SHELTER[i].y);

  it('all lie down and sleep soon after dark, wherever they were', () => {
    for (let seed = 1; seed <= 10; seed++) {
      const rng = seeded(seed);
      const flock = createFlock(rng);
      live(flock, 7 * seed, DAY, rng);
      live(flock, 20, NIGHT, rng);
      expect(flock.map((s) => s.mode)).toEqual(['sleep', 'sleep', 'sleep']);
      for (const s of flock) expect(sheepFrame(s).frame).toBeGreaterThanOrEqual(FRAMES.sleep);
    }
  });

  it('get up in the morning and go back to grazing', () => {
    const rng = seeded(3);
    const flock = createFlock(rng);
    settleFlock(flock, NIGHT);
    const seen = flock.map(() => new Set<string>());
    live(flock, 90, DAY, rng, () => flock.forEach((s, i) => seen[i].add(s.mode)));
    for (const modes of seen) {
      expect(modes).toContain('rise');
      expect(modes).toContain('graze');
      expect(modes).toContain('walk');
    }
  });

  it('gather under the tree when it rains and stay there', () => {
    for (let seed = 1; seed <= 10; seed++) {
      const rng = seeded(seed);
      const flock = createFlock(rng);
      live(flock, 9 * seed, DAY, rng);
      live(flock, 20, RAIN, rng);
      expect(sheltered(flock)).toBe(true);
      live(flock, 60, RAIN, rng, () => expect(sheltered(flock)).toBe(true));
    }
  });

  it('wander off again after the rain', () => {
    const rng = seeded(4);
    const flock = createFlock(rng);
    settleFlock(flock, RAIN);
    live(flock, 60, DAY, rng);
    expect(sheltered(flock)).toBe(false);
  });

  it('sleep under the tree on a rainy night, even when the rain wakes them', () => {
    const rng = seeded(5);
    const flock = createFlock(rng);
    settleFlock(flock, NIGHT);
    live(flock, 30, RAINY_NIGHT, rng);
    expect(sheltered(flock)).toBe(true);
    expect(flock.every((s) => s.mode === 'sleep')).toBe(true);
  });

  it('settles at once for the first picture and for reduced motion', () => {
    const flock = createFlock(seeded(6));
    settleFlock(flock, RAINY_NIGHT);
    expect(sheltered(flock)).toBe(true);
    expect(flock.every((s) => sheepFrame(s).frame === FRAMES.sleep)).toBe(true);
    settleFlock(flock, DAY);
    expect(flock.every((s) => sheepFrame(s).frame === FRAMES.headDown)).toBe(true);
  });

  it('only shows frames that exist and keeps to the meadow through changing weather', () => {
    const rng = seeded(7);
    const flock = createFlock(rng);
    for (const mood of [DAY, RAIN, RAINY_NIGHT, NIGHT, DAY, NIGHT, RAIN, DAY]) {
      live(flock, 6.5, mood, rng, () =>
        flock.forEach((s) => {
          const { frame } = sheepFrame(s);
          expect(Number.isInteger(frame) && frame >= 0 && frame < FRAMES.count).toBe(true);
          expect(s.y).toBeGreaterThanOrEqual(fieldTop(s.x) - 0.01);
        }),
      );
    }
  });
});
