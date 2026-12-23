import { describe, it, expect, vi } from 'vitest';
import { artUrl, ART_PATHS, layerRect, loadArt, loadVariants, pickCloudSprite, sheepCell, type Sprite } from './artAssets';

const sprite = (width: number, height: number): Sprite => ({ img: {} as CanvasImageSource, width, height });

describe('artUrl', () => {
  it('resolves under the app base path (GitHub Pages sub-path)', () => {
    expect(artUrl('landscape/far.webp', '/cloudia/')).toBe('/cloudia/art/watercolor/landscape/far.webp');
    expect(artUrl('paper.webp', '/')).toBe('/art/watercolor/paper.webp');
  });
});

describe('ART_PATHS', () => {
  it('lists the files documented in the README', () => {
    expect(ART_PATHS).toEqual({
      landscape: ['landscape/far.webp', 'landscape/mid.webp', 'landscape/near.webp'],
      sheep: 'landscape/sheep.webp',
      clouds: ['clouds/cloud-1.webp', 'clouds/cloud-2.webp', 'clouds/cloud-3.webp', 'clouds/cloud-4.webp'],
      storms: ['clouds/storm-1.webp', 'clouds/storm-2.webp'],
      sun: 'celestial/sun.webp',
      moon: 'celestial/moon.webp',
      paper: 'paper.webp',
    });
  });
});

describe('loadArt', () => {
  it('keeps the files that load and drops missing ones', async () => {
    const present = new Set(['/art/watercolor/landscape/near.webp', '/art/watercolor/clouds/cloud-2.webp', '/art/watercolor/celestial/sun.webp']);
    const load = vi.fn(async (url: string) => (present.has(url) ? sprite(1080, 900) : null));
    const art = await loadArt('/', load);
    expect(load).toHaveBeenCalledTimes(13);
    expect(art.landscape).toHaveLength(1);
    expect(art.clouds).toHaveLength(1);
    expect(art.storms).toHaveLength(0);
    expect(art.sheep).toBeNull();
    expect(art.sun).not.toBeNull();
    expect(art.moon).toBeNull();
    expect(art.paper).toBeNull();
  });

  it('keeps landscape layers in back-to-front order', async () => {
    const load = async (url: string) => sprite(url.includes('far') ? 1 : url.includes('mid') ? 2 : 3, 1);
    const art = await loadArt('/', load);
    expect(art.landscape.map((s) => s.width)).toEqual([1, 2, 3]);
  });
});

describe('loadVariants', () => {
  it('keeps a landscape for dusk, night or snow only when all three layers exist', async () => {
    const all = await loadVariants('/', async () => sprite(1080, 900));
    expect(Object.keys(all).sort()).toEqual(['dusk', 'night', 'nightSnow', 'snow']);
    expect(all.dusk).toHaveLength(3);
    const missing = '/art/watercolor/landscape/mid-night-snow.webp';
    const partial = await loadVariants('/', async (url) => (url === missing ? null : sprite(1080, 900)));
    expect(Object.keys(partial).sort()).toEqual(['dusk', 'night', 'snow']);
  });
});

describe('layerRect', () => {
  it('fits the layer to the canvas width and anchors it to the bottom', () => {
    expect(layerRect(sprite(1080, 900), 360, 780)).toEqual({ x: 0, y: 480, w: 360, h: 300 });
  });
});

describe('sheepCell', () => {
  it('finds a pose on the 6 x 4 sheet', () => {
    expect(sheepCell(sprite(1536, 768), 0)).toEqual({ x: 0, y: 0, w: 256, h: 192 });
    expect(sheepCell(sprite(1536, 768), 17)).toEqual({ x: 1280, y: 384, w: 256, h: 192 });
  });
});

describe('pickCloudSprite', () => {
  const art = { clouds: [sprite(1, 1), sprite(2, 1)], storms: [sprite(9, 1)] };

  it('cycles through fair-weather clouds', () => {
    expect(pickCloudSprite(art, 0, false)?.width).toBe(1);
    expect(pickCloudSprite(art, 3, false)?.width).toBe(2);
  });

  it('uses storm clouds when it rains, falling back to fair clouds', () => {
    expect(pickCloudSprite(art, 1, true)?.width).toBe(9);
    expect(pickCloudSprite({ clouds: art.clouds, storms: [] }, 1, true)?.width).toBe(2);
  });

  it('returns null when there are no cloud images', () => {
    expect(pickCloudSprite({ clouds: [], storms: [] }, 0, false)).toBeNull();
  });
});
