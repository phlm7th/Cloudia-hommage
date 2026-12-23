/**
 * Painted artwork for the scene, read from public/art/watercolor/ (see docs/watercolor-art.md).
 * Every file is optional: a missing one leaves the procedural drawing in place.
 */

import type { LandscapeKind } from '../domain/landscape';

export interface Sprite {
  img: CanvasImageSource;
  width: number;
  height: number;
}

export type Variant = Exclude<LandscapeKind, 'day'>;

export interface ArtSet {
  /** back to front: far, mid, near (only the ones that exist) */
  landscape: Sprite[];
  /** the same layers in other light and weather; a kind is there only with all its layers, so two never mix */
  variants: Partial<Record<Variant, Sprite[]>>;
  /** pose sheet of the walking, grazing sheep (see SHEEP_SHEET) */
  sheep: Sprite | null;
  clouds: Sprite[];
  storms: Sprite[];
  sun: Sprite | null;
  moon: Sprite | null;
  paper: Sprite | null;
}

export const EMPTY_ART: ArtSet = { landscape: [], variants: {}, sheep: null, clouds: [], storms: [], sun: null, moon: null, paper: null };

export const ART_PATHS = {
  landscape: ['landscape/far.webp', 'landscape/mid.webp', 'landscape/near.webp'],
  sheep: 'landscape/sheep.webp',
  clouds: ['clouds/cloud-1.webp', 'clouds/cloud-2.webp', 'clouds/cloud-3.webp', 'clouds/cloud-4.webp'],
  storms: ['clouds/storm-1.webp', 'clouds/storm-2.webp'],
  sun: 'celestial/sun.webp',
  moon: 'celestial/moon.webp',
  paper: 'paper.webp',
};

const layersOf = (suffix: string) => ['far', 'mid', 'near'].map((layer) => `landscape/${layer}-${suffix}.webp`);

export const VARIANT_PATHS: Record<Variant, string[]> = {
  snow: layersOf('snow'),
  dusk: layersOf('dusk'),
  night: layersOf('night'),
  nightSnow: layersOf('night-snow'),
};

export function artUrl(path: string, base: string): string {
  return `${base}art/watercolor/${path}`;
}

export function loadImage(url: string): Promise<Sprite | null> {
  return new Promise((resolve) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => resolve({ img, width: img.naturalWidth, height: img.naturalHeight });
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

type Loader = (url: string) => Promise<Sprite | null>;

/** Everything but the landscape variants, which loadVariants fetches afterwards. */
export async function loadArt(base: string, load: Loader = loadImage): Promise<ArtSet> {
  const one = (path: string) => load(artUrl(path, base)).catch(() => null);
  const many = async (paths: string[]) =>
    (await Promise.all(paths.map(one))).filter((s): s is Sprite => s !== null);
  const [landscape, sheep, clouds, storms, sun, moon, paper] = await Promise.all([
    many(ART_PATHS.landscape),
    one(ART_PATHS.sheep),
    many(ART_PATHS.clouds),
    many(ART_PATHS.storms),
    one(ART_PATHS.sun),
    one(ART_PATHS.moon),
    one(ART_PATHS.paper),
  ]);
  return { landscape, variants: {}, sheep, clouds, storms, sun, moon, paper };
}

/** The landscape for dusk, night and snow. Separate, so the first picture does not wait for them. */
export async function loadVariants(base: string, load: Loader = loadImage): Promise<ArtSet['variants']> {
  const variants: ArtSet['variants'] = {};
  await Promise.all(
    (Object.keys(VARIANT_PATHS) as Variant[]).map(async (kind) => {
      const layers = await Promise.all(VARIANT_PATHS[kind].map((p) => load(artUrl(p, base)).catch(() => null)));
      if (layers.every((l): l is Sprite => l !== null)) variants[kind] = layers;
    }),
  );
  return variants;
}

/** Layout of sheep.webp: cells left to right, top to bottom, in the order of FRAMES (domain/flock). */
export const SHEEP_SHEET = { columns: 6, rows: 4, footX: 142 / 256, footY: 172 / 192, unit: 140 / 256 };

/** Source rectangle of one pose; works for any export size with the same grid. */
export function sheepCell(s: Pick<Sprite, 'width' | 'height'>, frame: number) {
  const w = s.width / SHEEP_SHEET.columns;
  const h = s.height / SHEEP_SHEET.rows;
  return { x: (frame % SHEEP_SHEET.columns) * w, y: Math.floor(frame / SHEEP_SHEET.columns) * h, w, h };
}

/** Scale a landscape layer to the canvas width and sit it on the bottom edge. */
export function layerRect(s: Pick<Sprite, 'width' | 'height'>, w: number, h: number) {
  const scale = w / s.width;
  const lh = s.height * scale;
  return { x: 0, y: h - lh, w, h: lh };
}

export function pickCloudSprite(
  art: Pick<ArtSet, 'clouds' | 'storms'>,
  index: number,
  stormy: boolean,
): Sprite | null {
  const pool = stormy && art.storms.length ? art.storms : art.clouds;
  return pool.length ? pool[index % pool.length] : null;
}
