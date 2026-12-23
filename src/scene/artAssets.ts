/**
 * Painted artwork for the scene, read from public/art/watercolor/ (see docs/watercolor-art.md).
 * Every file is optional: a missing one leaves the procedural drawing in place.
 */

export interface Sprite {
  img: CanvasImageSource;
  width: number;
  height: number;
}

export interface ArtSet {
  /** back to front: far, mid, near (only the ones that exist) */
  landscape: Sprite[];
  /** the same layers under snow; empty unless all of them exist, so the two never mix */
  snow: Sprite[];
  /** pose sheet of the walking, grazing sheep (see SHEEP_SHEET) */
  sheep: Sprite | null;
  clouds: Sprite[];
  storms: Sprite[];
  sun: Sprite | null;
  moon: Sprite | null;
  paper: Sprite | null;
}

export const EMPTY_ART: ArtSet = { landscape: [], snow: [], sheep: null, clouds: [], storms: [], sun: null, moon: null, paper: null };

export const ART_PATHS = {
  landscape: ['landscape/far.png', 'landscape/mid.png', 'landscape/near.png'],
  snow: ['landscape/far-snow.png', 'landscape/mid-snow.png', 'landscape/near-snow.png'],
  sheep: 'landscape/sheep.png',
  clouds: ['clouds/cloud-1.png', 'clouds/cloud-2.png', 'clouds/cloud-3.png', 'clouds/cloud-4.png'],
  storms: ['clouds/storm-1.png', 'clouds/storm-2.png'],
  sun: 'celestial/sun.png',
  moon: 'celestial/moon.png',
  paper: 'paper.png',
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

export async function loadArt(base: string, load: Loader = loadImage): Promise<ArtSet> {
  const one = (path: string) => load(artUrl(path, base)).catch(() => null);
  const many = async (paths: string[]) =>
    (await Promise.all(paths.map(one))).filter((s): s is Sprite => s !== null);
  const [landscape, snow, sheep, clouds, storms, sun, moon, paper] = await Promise.all([
    many(ART_PATHS.landscape),
    many(ART_PATHS.snow),
    one(ART_PATHS.sheep),
    many(ART_PATHS.clouds),
    many(ART_PATHS.storms),
    one(ART_PATHS.sun),
    one(ART_PATHS.moon),
    one(ART_PATHS.paper),
  ]);
  return { landscape, snow: snow.length === ART_PATHS.snow.length ? snow : [], sheep, clouds, storms, sun, moon, paper };
}

/** Layout of sheep.png: cells left to right, top to bottom, in the order of FRAMES (domain/flock). */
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
