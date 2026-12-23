/**
 * The sheep on the front meadow: each one grazes, looks up, turns and strolls to another spot.
 * Positions are in the landscape artwork's pixels (1080 x 900); x, y is where the feet stand.
 */

export type SheepMode = 'graze' | 'look' | 'turn' | 'walk' | 'lie' | 'sleep' | 'rise';

/** What the flock reacts to: it sleeps at night and shelters from the rain. */
export interface Mood {
  night: boolean;
  rain: boolean;
}

const FAIR_DAY: Mood = { night: false, rain: false };

export interface Sheep {
  x: number;
  y: number;
  /** 1 = a grown sheep; the lamb is smaller */
  size: number;
  /** -1 left, 1 right; while turning, the side it is turning to */
  facing: -1 | 1;
  mode: SheepMode;
  /** seconds spent in the current mode, and how long it lasts (walking ends on arrival) */
  t: number;
  duration: number;
  targetX: number;
  targetY: number;
  /** distance walked, drives the legs so the feet do not slide */
  walked: number;
}

/** Order of the pictures in sheep.webp, all drawn facing left (scripts/render_watercolor_art.py). */
export const FRAMES = {
  /** 0-7: one stride */
  walk: 8,
  /** 8 standing, then the head goes down to 11 */
  stand: 8,
  headDown: 11,
  /** 12: chewing, alternates with 11 */
  chew: 12,
  /** 13-17: turning from left to right through the front */
  turn: 13,
  turnCount: 5,
  /** 18-20: folding the legs, lying, head sinking */
  lie: 18,
  lieCount: 3,
  /** 21-22: asleep, breathing */
  sleep: 21,
  count: 23,
} as const;

const SPEED = 30;
const HURRY = 100;
/** Distance covered by one stride for a grown sheep, matching the leg swing in the artwork. */
const STRIDE = 54;
const TURN_SECONDS = 0.7;
const NOD_SECONDS = 0.8;
const CHEW_SECONDS = 0.45;
const LIE_SECONDS = 1.8;
const RISE_SECONDS = 1.3;
const BREATH_SECONDS = 1.6;
const LEFT = 105;
const RIGHT = 965;
const BOTTOM = 850;
const ROOM = 125;

/** Highest point of the meadow where feet can stand: below the fence on the left, near the crest on the right. */
const TOP: [number, number][] = [[LEFT, 770], [380, 770], [470, 745], [640, 715], [760, 690], [1000, 668]];

/** One dry place per sheep under the big tree of the front meadow (its trunk stands at 880, 665). */
export const SHELTER: { x: number; y: number; facing: -1 | 1 }[] = [
  { x: 772, y: 702, facing: 1 },
  { x: 880, y: 738, facing: -1 },
  { x: 960, y: 690, facing: -1 },
];

export function fieldTop(x: number): number {
  if (x <= TOP[0][0]) return TOP[0][1];
  for (let i = 1; i < TOP.length; i++) {
    const [x1, y1] = TOP[i];
    if (x > x1) continue;
    const [x0, y0] = TOP[i - 1];
    return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  }
  return TOP[TOP.length - 1][1];
}

/** Artwork pixels per unit of sheep: the ones further down the picture are closer. */
export function sheepScale(s: Pick<Sheep, 'y' | 'size'>): number {
  return s.size * (84 + (s.y - 668) * 0.11);
}

const between = (rng: () => number, a: number, b: number) => a + rng() * (b - a);

function enter(s: Sheep, mode: SheepMode, duration: number) {
  s.mode = mode;
  s.t = 0;
  s.duration = duration;
}

export function createFlock(rng: () => number): Sheep[] {
  const make = (x: number, y: number, size: number, facing: -1 | 1): Sheep => ({
    x, y, size, facing, mode: 'graze', t: 2 * CHEW_SECONDS, duration: between(rng, 3, 9), targetX: x, targetY: y, walked: 0,
  });
  return [make(690, 722, 1.1, -1), make(880, 742, 1.2, -1), make(960, 676, 0.8, 1)];
}

/** A free spot a short stroll away, or null when the neighbours leave no room. */
function pickSpot(s: Sheep, flock: Sheep[], rng: () => number): { x: number; y: number } | null {
  for (let i = 0; i < 12; i++) {
    const x = s.x + (rng() < 0.5 ? -1 : 1) * between(rng, 70, 230);
    if (x < LEFT || x > RIGHT) continue;
    const y = Math.max(fieldTop(x), Math.min(BOTTOM, s.y + between(rng, -45, 45)));
    if (flock.every((o) => o === s || Math.hypot(o.targetX - x, (o.targetY - y) * 2) > ROOM)) return { x, y };
  }
  return null;
}

/** Set off for a spot, turning around first when it lies behind. */
function goTo(s: Sheep, spot: { x: number; y: number }) {
  s.targetX = spot.x;
  s.targetY = spot.y;
  const facing = spot.x < s.x ? -1 : 1;
  if (facing === s.facing) {
    enter(s, 'walk', Infinity);
  } else {
    s.facing = facing;
    enter(s, 'turn', TURN_SECONDS);
  }
}

const isAt = (s: Sheep, spot: { x: number; y: number }) => s.x === spot.x && s.y === spot.y;

/** Put every sheep straight into the pose that fits, without walking there. */
export function settleFlock(flock: Sheep[], mood: Mood): void {
  flock.forEach((s, i) => {
    if (mood.rain) {
      const spot = SHELTER[i % SHELTER.length];
      s.x = spot.x;
      s.y = spot.y;
      s.facing = spot.facing;
    }
    s.targetX = s.x;
    s.targetY = s.y;
    if (mood.night) {
      enter(s, 'sleep', Infinity);
    } else {
      enter(s, 'graze', 4 + 2 * i);
      s.t = 2 * CHEW_SECONDS;
    }
  });
}

export function stepFlock(flock: Sheep[], dt: number, rng: () => number, mood: Mood = FAIR_DAY): void {
  flock.forEach((s, i) => {
    s.t += dt;
    const shelter = SHELTER[i % SHELTER.length];
    const mustMove = mood.rain && !isAt(s, shelter);

    if (s.mode === 'walk') {
      if (mustMove && (s.targetX !== shelter.x || s.targetY !== shelter.y)) {
        goTo(s, shelter);
        return;
      }
      const dx = s.targetX - s.x;
      const dy = s.targetY - s.y;
      const left = Math.hypot(dx, dy);
      const move = (mustMove ? HURRY : SPEED * s.size) * dt;
      if (left <= move) {
        s.x = s.targetX;
        s.y = s.targetY;
        if (mood.night || mood.rain) enter(s, 'look', between(rng, 0.4, 1.5));
        else enter(s, 'graze', between(rng, 5, 14));
      } else {
        s.x += (dx / left) * move;
        s.y = Math.max(fieldTop(s.x), s.y + (dy / left) * move);
        s.walked += move;
      }
      return;
    }

    // rain or nightfall cuts a meal short, but the head still comes up first
    if (s.mode === 'graze' && (mood.night || mustMove)) {
      s.duration = Math.min(s.duration, Math.max(s.t, NOD_SECONDS) + NOD_SECONDS);
    }
    if (s.mode === 'sleep') {
      if (!mood.night || mustMove) enter(s, 'rise', RISE_SECONDS);
      return;
    }
    if (s.t < s.duration) return;

    switch (s.mode) {
      case 'graze':
        enter(s, 'look', between(rng, 0.8, 3));
        break;
      case 'turn':
        enter(s, 'walk', Infinity);
        break;
      case 'lie':
        enter(s, 'sleep', Infinity);
        break;
      case 'rise':
        enter(s, 'look', between(rng, 0.3, 1.5));
        break;
      default: {
        if (mustMove) {
          goTo(s, shelter);
        } else if (mood.night) {
          enter(s, 'lie', LIE_SECONDS);
        } else {
          const spot = mood.rain ? null : pickSpot(s, flock, rng);
          if (spot) goTo(s, spot);
          else enter(s, 'graze', between(rng, 3, 8));
        }
      }
    }
  });
}

/** Which picture of the sheet to draw, and whether to mirror it (the pictures face left). */
export function sheepFrame(s: Sheep): { frame: number; mirror: boolean } {
  const mirror = s.facing === 1;
  if (s.mode === 'walk') {
    return { frame: Math.floor((s.walked / (STRIDE * s.size)) * FRAMES.walk) % FRAMES.walk, mirror };
  }
  if (s.mode === 'turn') {
    // the pictures turn left to right, so a turn to the left is the mirrored sequence
    const step = Math.min(FRAMES.turnCount - 1, Math.floor((s.t / s.duration) * FRAMES.turnCount));
    return { frame: FRAMES.turn + step, mirror: s.facing === -1 };
  }
  if (s.mode === 'graze') {
    const nod = Math.min(s.t, Math.max(s.duration - s.t, 0)) / NOD_SECONDS;
    if (nod < 1) return { frame: FRAMES.stand + Math.floor(nod * (FRAMES.headDown - FRAMES.stand)), mirror };
    return { frame: Math.floor(s.t / CHEW_SECONDS) % 2 ? FRAMES.chew : FRAMES.headDown, mirror };
  }
  if (s.mode === 'lie' || s.mode === 'rise') {
    const step = Math.min(FRAMES.lieCount - 1, Math.floor((s.t / s.duration) * FRAMES.lieCount));
    return { frame: FRAMES.lie + (s.mode === 'lie' ? step : FRAMES.lieCount - 1 - step), mirror };
  }
  if (s.mode === 'sleep') {
    return { frame: FRAMES.sleep + (Math.floor(s.t / BREATH_SECONDS) % 2), mirror };
  }
  return { frame: FRAMES.stand, mirror };
}
