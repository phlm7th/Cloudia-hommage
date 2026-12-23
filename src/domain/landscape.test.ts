import { describe, expect, it } from 'vitest';
import { pickLandscape, stepLayers, type Layer, type LandscapeKind } from './landscape';

const all = () => true;
const only = (...kinds: LandscapeKind[]) => (k: LandscapeKind) => kinds.includes(k);

describe('pickLandscape', () => {
  it('has its own picture for day, dusk and night, with no tint on top', () => {
    expect(pickLandscape('day', 20, 'none', all)).toEqual({ kind: 'day', tint: 0 });
    expect(pickLandscape('twilight', 20, 'none', all)).toEqual({ kind: 'dusk', tint: 0 });
    expect(pickLandscape('night', 20, 'none', all)).toEqual({ kind: 'night', tint: 0 });
    expect(pickLandscape('night', 100, 'rain', all)).toEqual({ kind: 'night', tint: 0 });
  });

  it('keeps the low sun out of an overcast or rainy dusk', () => {
    expect(pickLandscape('twilight', 90, 'none', all)).toEqual({ kind: 'day', tint: 0.2 });
    expect(pickLandscape('twilight', 50, 'rain', all)).toEqual({ kind: 'day', tint: 0.2 });
  });

  it('shows snow by day, dusk and night', () => {
    expect(pickLandscape('day', 90, 'snow', all)).toEqual({ kind: 'snow', tint: 0 });
    expect(pickLandscape('twilight', 90, 'snow', all)).toEqual({ kind: 'snow', tint: 0.2 });
    expect(pickLandscape('night', 90, 'snow', all)).toEqual({ kind: 'nightSnow', tint: 0 });
  });

  it('falls back to a tinted picture when artwork is missing', () => {
    expect(pickLandscape('night', 20, 'none', only('day'))).toEqual({ kind: 'day', tint: 0.55 });
    expect(pickLandscape('twilight', 20, 'none', only('day'))).toEqual({ kind: 'day', tint: 0.2 });
    expect(pickLandscape('night', 90, 'snow', only('day', 'snow'))).toEqual({ kind: 'snow', tint: 0.55 });
    expect(pickLandscape('night', 90, 'snow', only('day', 'night'))).toEqual({ kind: 'night', tint: 0 });
  });
});

describe('stepLayers', () => {
  const day = { kind: 'day', tint: 0 } as const;
  const snow = { kind: 'snow', tint: 0 } as const;
  const night = { kind: 'night', tint: 0 } as const;

  it('starts with the picture fully shown', () => {
    expect(stepLayers([], day, 0)).toEqual([{ ...day, alpha: 1 }]);
  });

  it('lets snow settle slowly over the old picture, then drops what it covers', () => {
    let layers: Layer[] = stepLayers([], day, 0);
    layers = stepLayers(layers, snow, 1.5);
    expect(layers.map((l) => l.kind)).toEqual(['day', 'snow']);
    expect(layers[1].alpha).toBeCloseTo(0.5);
    layers = stepLayers(layers, snow, 1.6);
    expect(layers).toEqual([{ ...snow, alpha: 1 }]);
  });

  it('melts as slowly, but changes the time of day quickly', () => {
    expect(stepLayers([{ ...snow, alpha: 1 }], day, 1.5)[1].alpha).toBeCloseTo(0.5);
    expect(stepLayers([{ ...day, alpha: 1 }], night, 1)).toEqual([{ ...night, alpha: 1 }]);
  });

  it('never blinks when the target changes halfway, and stays short while scrubbing', () => {
    let layers: Layer[] = [{ ...day, alpha: 1 }];
    for (let i = 0; i < 20; i++) layers = stepLayers(layers, [night, day, snow][i % 3], 0.02);
    expect(layers.length).toBeLessThanOrEqual(4);
    expect(layers[0].alpha).toBe(1);
  });
});
