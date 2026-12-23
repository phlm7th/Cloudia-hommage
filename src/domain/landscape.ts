import { approach, type SkyPhase } from './sceneMath';

/** Which painted landscape: the plain one, or a version for its light and weather. */
export type LandscapeKind = 'day' | 'dusk' | 'night' | 'snow' | 'nightSnow';

export interface Landscape {
  kind: LandscapeKind;
  /** how much night blue to lay over it, for light it was not painted in */
  tint: number;
}

export interface Layer extends Landscape {
  alpha: number;
}

export const NIGHT_TINT: Record<SkyPhase, number> = { day: 0, twilight: 0.2, night: 0.55 };

const SNOW_SECONDS = 3;
const LIGHT_SECONDS = 0.8;
const MAX_LAYERS = 4;

export function pickLandscape(
  phase: SkyPhase,
  cloud: number,
  precip: 'none' | 'rain' | 'snow',
  has: (kind: LandscapeKind) => boolean,
): Landscape {
  if (precip === 'snow') {
    if (phase === 'night' && has('nightSnow')) return { kind: 'nightSnow', tint: 0 };
    if (has('snow')) return { kind: 'snow', tint: NIGHT_TINT[phase] };
  }
  if (phase === 'night' && has('night')) return { kind: 'night', tint: 0 };
  // the dusk picture is lit by a low sun, which rain and overcast hide
  if (phase === 'twilight' && precip === 'none' && cloud < 80 && has('dusk')) return { kind: 'dusk', tint: 0 };
  return { kind: 'day', tint: NIGHT_TINT[phase] };
}

const isSnowy = (l: Landscape) => l.kind === 'snow' || l.kind === 'nightSnow';

/** Fade towards `target`: the last layer is the one arriving, the first always covers everything. */
export function stepLayers(layers: Layer[], target: Landscape, dt: number): Layer[] {
  if (!layers.length) return [{ ...target, alpha: 1 }];
  let next = layers;
  const top = layers[layers.length - 1];
  if (top.kind !== target.kind || top.tint !== target.tint) next = [...layers, { ...target, alpha: 0 }];
  if (next.length > MAX_LAYERS) next = next.slice(-MAX_LAYERS).map((l, i) => (i ? l : { ...l, alpha: 1 }));
  if (next.length === 1) return next;
  const arriving = next[next.length - 1];
  const seconds = isSnowy(arriving) !== isSnowy(next[next.length - 2]) ? SNOW_SECONDS : LIGHT_SECONDS;
  const alpha = approach(arriving.alpha, 1, dt, seconds);
  if (alpha === 1) return [{ ...arriving, alpha }];
  return [...next.slice(0, -1), { ...arriving, alpha }];
}
