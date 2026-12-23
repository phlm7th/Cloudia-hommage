"""Model the Cloudia scenery in Blender and paint the renders as watercolor WebP pictures.

Run from the repository root (Blender 5.x, nothing else to install):

    blender -b --factory-startup -P scripts/render_watercolor_art.py -- [--out DIR] [--only far,mid,...] [--samples 48]

Default output is public/art/watercolor/ and existing files are overwritten.
Names: far mid near, each also with -snow -dusk -night -night-snow; sheep cloud-1..4 storm-1..2 sun moon paper
"""

import argparse
import math
import os
import random
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Vector

QUALITY = 92  # WebP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --------------------------------------------------------------------------- scene helpers


def srgb(hex_color):
    """'#rrggbb' to the linear RGBA that Blender shaders expect."""
    c = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c) + (1.0,)


def reset(width, height, samples):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    try:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        for kind in ('OPTIX', 'CUDA', 'HIP', 'ONEAPI'):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == kind
                scene.cycles.device = 'GPU'
                break
    except Exception as e:  # CPU works as well, only slower
        print('GPU not used:', e)
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.view_settings.view_transform = 'Standard'
    return scene


def light(scene, sun_dir=(0.55, 0.75, -0.9), sun=3.0, sun_color='#fff0d2', sky='#c4dcff', sky_strength=0.75, angle=12):
    data = bpy.data.lights.new('sun', 'SUN')
    data.energy = sun
    data.angle = math.radians(angle)
    data.color = srgb(sun_color)[:3]
    obj = bpy.data.objects.new('sun', data)
    obj.rotation_euler = Vector(sun_dir).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(obj)
    world = bpy.data.worlds.new('sky')
    scene.world = world
    world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == 'BACKGROUND'), None)
    if bg is None:
        bg = world.node_tree.nodes.new('ShaderNodeBackground')
        out = world.node_tree.nodes.new('ShaderNodeOutputWorld')
        world.node_tree.links.new(bg.outputs[0], out.inputs[0])
    bg.inputs[0].default_value = srgb(sky)
    bg.inputs[1].default_value = sky_strength


def camera(scene, location, pitch_down=0.0, ortho=None, fov=40):
    data = bpy.data.cameras.new('cam')
    obj = bpy.data.objects.new('cam', data)
    obj.location = location
    obj.rotation_euler = (math.radians(90 - pitch_down), 0, 0)
    data.clip_end = 2000
    if ortho:
        data.type = 'ORTHO'
        data.ortho_scale = ortho
    else:
        data.sensor_fit = 'HORIZONTAL'
        data.angle = math.radians(fov)
    scene.collection.objects.link(obj)
    scene.camera = obj


SNOW = False  # the *-snow pictures: same scene, snow on every surface that faces up
TIME = 'day'  # or 'dusk' (also used at dawn) or 'night'
# distant ridges glow a little by themselves, as haze does; this tints that haze
HAZE = {'day': '#ffffff', 'dusk': '#e0aeb4', 'night': '#40557f'}


def daylight(scene):
    if TIME == 'dusk':  # the sun is low behind the hills: warm rims, cool fronts, long shadows toward us
        light(scene, (-0.12, -1, -0.6), 3.3, '#ffb27a', '#e8bcc4', 0.72, 8)
    elif TIME == 'night':  # moonlight
        light(scene, (0.55, 0.6, -0.9), 0.42 if SNOW else 0.62, '#a8c0ff', '#4a66a8', 0.24 if SNOW else 0.34, 8)
    elif SNOW:  # softer, cooler light
        light(scene, sun=1.55, sun_color='#fff1e0', sky='#cfe0fa', sky_strength=0.62, angle=25)
    else:
        light(scene)


def blend(a, b, t):
    return '#' + ''.join(f'{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}' for i in (1, 3, 5))


def snow_cover(nt, color, noise, snow_color, start):
    """Mix snow over a colour wherever the surface faces up, with a slightly ragged border."""
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    split = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(geo.outputs['Normal'], split.inputs[0])
    ragged = nt.nodes.new('ShaderNodeMath')
    ragged.operation = 'MULTIPLY_ADD'
    nt.links.new(noise.outputs[0], ragged.inputs[0])
    ragged.inputs[1].default_value = 0.5
    nt.links.new(split.outputs['Z'], ragged.inputs[2])
    edge = nt.nodes.new('ShaderNodeMapRange')
    nt.links.new(ragged.outputs[0], edge.inputs['Value'])
    edge.inputs['From Min'].default_value = start + 0.25
    edge.inputs['From Max'].default_value = start + 0.45
    return mix_color(nt, edge.outputs[0], color, snow_color)


def mix_color(nt, factor, color, other):
    mix = nt.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    fac = next(i for i in mix.inputs if i.type == 'VALUE' and i.enabled)
    a, b = [i for i in mix.inputs if i.type == 'RGBA']
    nt.links.new(factor, fac)
    nt.links.new(color, a)
    b.default_value = srgb(other)
    return next(o for o in mix.outputs if o.type == 'RGBA')


def paint(name, colors, scale=1.0, attribute=None, emission=0.0, snow='#f7faff', snow_start=0.25):
    """Diffuse pigment that drifts between several tones, like an uneven wash."""
    if SNOW and name.startswith(('leaf', 'shelter', 'hedge', 'copse', 'blade')) and 'bark' not in name:
        colors = [blend(c, '#5f7f7c', 0.38) for c in colors]  # muted winter greens
        snow_start = 0.02
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = scale
    noise.inputs['Detail'].default_value = 3
    nt.links.new(geo.outputs['Position'], noise.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    el = ramp.color_ramp.elements
    while len(el) < len(colors):
        el.new(0.5)
    for i, c in enumerate(colors):
        el[i].position = 0.32 + 0.36 * i / max(len(colors) - 1, 1)
        el[i].color = srgb(c)
    nt.links.new(noise.outputs[0], ramp.inputs[0])
    color = ramp.outputs[0]
    if SNOW and snow:
        color = snow_cover(nt, color, noise, snow, snow_start)
    if attribute:  # (attribute name, colour): blend toward a colour where the vertex mask is 1
        attr = nt.nodes.new('ShaderNodeAttribute')
        attr.attribute_name = attribute[0]
        color = mix_color(nt, attr.outputs['Fac'], color, attribute[1])
    bsdf = nt.nodes.new('ShaderNodeBsdfDiffuse')
    nt.links.new(color, bsdf.inputs['Color'])
    shader = bsdf.outputs[0]
    if emission:
        em = nt.nodes.new('ShaderNodeEmission')
        haze = color
        if TIME != 'day':
            tint = nt.nodes.new('ShaderNodeMix')
            tint.data_type = 'RGBA'
            tint.blend_type = 'MULTIPLY'
            next(i for i in tint.inputs if i.type == 'VALUE' and i.enabled).default_value = 1
            a, b = [i for i in tint.inputs if i.type == 'RGBA']
            nt.links.new(color, a)
            b.default_value = srgb(HAZE[TIME])
            haze = next(o for o in tint.outputs if o.type == 'RGBA')
        nt.links.new(haze, em.inputs['Color'])
        ms = nt.nodes.new('ShaderNodeMixShader')
        ms.inputs[0].default_value = emission
        nt.links.new(shader, ms.inputs[1])
        nt.links.new(em.outputs[0], ms.inputs[2])
        shader = ms.outputs[0]
    nt.links.new(shader, out.inputs['Surface'])
    return mat


def mesh(name, verts, faces, mat, smooth=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    if smooth:
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
    if mat:
        me.materials.append(mat)
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def terrain(name, height, xs, ys, mat, mask=None):
    """Grid mesh for z = height(x, y); mask(x, y) in 0..1 is stored as the 'mask' attribute."""
    X, Y = np.meshgrid(xs, ys)
    Z = height(X, Y)
    nx, ny = len(xs), len(ys)
    verts = np.stack([X, Y, Z], -1).reshape(-1, 3)
    i = np.arange(nx * ny).reshape(ny, nx)
    faces = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
    obj = mesh(name, verts.tolist(), faces.tolist(), mat)
    if mask is not None:
        attr = obj.data.attributes.new('mask', 'FLOAT', 'POINT')
        attr.data.foreach_set('value', np.clip(mask(X, Y), 0, 1).ravel().astype(np.float32))
    return obj


_sphere_cache = {}


def sphere(detail=2):
    """Unit icosphere as (verts, faces)."""
    if detail not in _sphere_cache:
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=detail, radius=1)
        o = bpy.context.object
        v = np.array([p.co[:] for p in o.data.vertices])
        f = np.array([p.vertices[:] for p in o.data.polygons])
        bpy.data.objects.remove(o)
        _sphere_cache[detail] = (v, f)
    return _sphere_cache[detail]


def blobs(name, items, mat, detail=2):
    """One mesh from many ellipsoids: items = [(center, (rx, ry, rz)), ...]."""
    v, f = sphere(detail)
    verts = np.concatenate([v * np.array(r) + np.array(c) for c, r in items])
    faces = np.concatenate([f + i * len(v) for i in range(len(items))])
    return mesh(name, verts.tolist(), faces.tolist(), mat)


def rod(name, a, b, r0, r1, mat, sides=8):
    a, b = Vector(a), Vector(b)
    q = (b - a).to_track_quat('Z', 'Y')
    verts, faces = [], []
    for p, r in ((a, r0), (b, r1)):
        for i in range(sides):
            t = 2 * math.pi * i / sides
            verts.append(tuple(p + q @ Vector((math.cos(t) * r, math.sin(t) * r, 0))))
    for i in range(sides):
        j = (i + 1) % sides
        faces.append((i, j, sides + j, sides + i))
    faces += [tuple(range(sides))[::-1], tuple(range(sides, 2 * sides))]
    return mesh(name, verts, faces, mat, smooth=False)


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


# --------------------------------------------------------------------------- landscape

CAM = (0, -16, 5.0)
PITCH = 5.9


def landscape_scene(samples):
    scene = reset(1080, 900, samples)
    daylight(scene)
    camera(scene, CAM, PITCH)
    return scene


def tree(rng, x, y, z, size, leaf, bark, kind='round', lift=0.0):
    rod('trunk', (x, y, z - size * 0.1), (x + size * 0.03, y, z + size * (0.6 + lift)), size * 0.065, size * 0.035, bark)
    items = []
    if kind == 'round':
        crowns = [(0, 0, 0.95, 0.46), (-0.32, 0.05, 0.74, 0.33), (0.34, 0.0, 0.78, 0.34), (0.08, 0.0, 1.27, 0.3)]
        for cx, cy, cz, r in crowns:
            cz += lift
            items.append(((x + cx * size, y + cy * size, z + cz * size), (r * size * 0.92,) * 3))
            for _ in range(46):
                d = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1))).normalized()
                s = rng.uniform(0.07, 0.14) * size
                p = (x + (cx + d.x * r) * size, y + (cy + d.y * r) * size, z + (cz + d.z * r * 0.92) * size)
                items.append((p, (s, s, s * 0.8)))
    else:  # poplar
        for i in range(120):
            t = rng.random()
            r = 0.27 * math.sin(math.pi * min(1, 0.16 + t * 0.84)) ** 0.7
            a = rng.uniform(0, 2 * math.pi)
            s = rng.uniform(0.08, 0.14) * size
            items.append(((x + math.cos(a) * r * size * 0.7, y + math.sin(a) * r * size * 0.7,
                           z + (0.3 + t * 1.75) * size), (s, s, s * 1.4)))
    blobs('leaves', items, leaf)


def far_layer(samples):
    scene = landscape_scene(samples)
    # back to front: (distance, ridge height, amplitude, colours, haze)
    ridges = [
        (260, 10.6, 5.6, 0.4, ['#a9c6dd', '#b7d0e2', '#9fbfd9']),
        (185, 7.0, 4.2, 1.7, ['#9cc0c9', '#abcbcf', '#8fb6c4']),
        (125, 4.4, 2.5, 4.1, ['#9cc4a9', '#b0d0ae', '#8cb8a5']),
        (88, 2.6, 1.5, 2.6, ['#a4c989', '#bcd694', '#90bc85']),
    ]
    rng = random.Random(7)
    for i, (dist, top, amp, seed, colors) in enumerate(ridges):
        y0 = CAM[1] + dist

        def height(X, Y, y0=y0, top=top, amp=amp, seed=seed, dist=dist):
            u = X / dist
            crest = top + amp * (0.6 * np.sin(u * 7.5 + seed) + 0.3 * np.sin(u * 16 + seed * 2.3) + 0.12 * np.sin(u * 37 + seed))
            return crest - ((Y - y0) / (dist * 0.17)) ** 2 * (top + 5) * 0.8

        half = dist * 0.48
        mat = paint(f'ridge{i}', colors, 9 / dist, emission=(0.62, 0.5, 0.35, 0.18)[i],
                    snow=('#c3d3e6', '#d0ddec', '#dde7f2', '#e9f0f8')[i], snow_start=-0.6)
        terrain(f'ridge{i}', height, np.linspace(-half, half, 260), np.linspace(y0 - dist * 0.24, y0 + dist * 0.05, 50), mat)
        if i >= 2:  # copses along the nearer ridges
            dark = paint(f'copse{i}', [['#7fae95', '#92bd9f'], ['#7fae74', '#97bf7c']][i - 2], 0.15, emission=0.25 if i == 2 else 0.1)
            items = []
            for cx, n, spread in ((-0.27, 15, 0.05), (0.02, 9, 0.03), (0.2, 20, 0.07)) if i == 2 else ((-0.33, 12, 0.04), (0.31, 14, 0.05), (0.1, 6, 0.02)):
                for _ in range(n):
                    x = (cx + rng.gauss(0, spread)) * dist
                    y = y0 - rng.uniform(0, 0.05) * dist
                    r = rng.uniform(0.0075, 0.0125) * dist
                    z = float(height(np.array(x), np.array(y)))
                    items.append(((x, y, z + r * 0.6), (r, r, r * rng.uniform(1.0, 1.5))))
            blobs(f'copse{i}', items, dark)
    return scene


def mid_height(X, Y):
    crest = 1.0 + 1.0 * np.sin(X * 0.17 + 2.4) + 0.35 * np.sin(X * 0.41 + 0.6)
    rise = smoothstep(4, 27, Y)
    return -2.6 + (crest + 2.6) * rise - np.maximum(Y - 27, 0) ** 2 * 0.045


HOUSE = (-6.3, 23.0)


def lit_window():
    mat = bpy.data.materials.new('lit')
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = srgb('#ffd078')
    em.inputs['Strength'].default_value = 1.0
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(em.outputs[0], out.inputs['Surface'])
    return mat


def window_light(x, y, z):
    data = bpy.data.lights.new('window', 'POINT')
    data.energy = 16
    data.color = srgb('#ffb45a')[:3]
    data.shadow_soft_size = 0.25
    obj = bpy.data.objects.new('window', data)
    obj.location = (x, y, z)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def house(x, y, z):
    s = 1.0
    wall = paint('wall', ['#fdf6e6', '#f6ead2', '#fffaf0'], 0.9)
    roof = paint('roof', ['#cf5a45', '#e07a5a', '#b9483c'], 1.3)
    wood = paint('wood', ['#7c563c', '#91684a'], 2)
    glass = lit_window() if TIME == 'night' else paint('glass', ['#7fb2c9', '#a5cddb'], 2)
    w, d, h, g = 2.1 * s, 1.5 * s, 1.75 * s, 1.35 * s  # half width, half depth, wall height, gable height
    b = z - 0.6
    v = [(x - w, y - d, b), (x + w, y - d, b), (x + w, y + d, b), (x - w, y + d, b),
         (x - w, y - d, z + h), (x + w, y - d, z + h), (x + w, y + d, z + h), (x - w, y + d, z + h),
         (x - w, y, z + h + g), (x + w, y, z + h + g)]
    house_obj = mesh('walls', v, [(0, 1, 5, 4), (1, 2, 6, 9, 5), (2, 3, 7, 6), (3, 0, 4, 8, 7)], wall, smooth=False)
    o, t = 0.32, 0.16
    slope = g / d
    r = []
    for dz in (0, t):
        r += [(x - w - o, y - d - o, z + h - o * slope + dz), (x + w + o, y - d - o, z + h - o * slope + dz),
              (x + w + o, y, z + h + g + dz), (x - w - o, y, z + h + g + dz),
              (x + w + o, y + d + o, z + h - o * slope + dz), (x - w - o, y + d + o, z + h - o * slope + dz)]
    roof_obj = mesh('roof', r, [(6, 7, 8, 9), (9, 8, 10, 11), (0, 1, 7, 6), (1, 2, 8, 7), (0, 6, 9, 3), (2, 4, 10, 8), (3, 9, 11, 5), (0, 3, 2, 1), (3, 5, 4, 2)], roof, smooth=False)

    def box(name, cx, cy, cz, sx, sy, sz, mat):
        vs = [(cx + a * sx, cy + b_ * sy, cz + c * sz) for a in (-1, 1) for b_ in (-1, 1) for c in (-1, 1)]
        return mesh(name, vs, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)], mat, smooth=False)

    f = y - d
    parts = [house_obj, roof_obj,
             box('door', x + 0.55, f - 0.02, z + 0.55, 0.34, 0.06, 0.72, wood),
             box('chimney', x - 1.0, y + 0.3, z + h + g + 0.05, 0.22, 0.22, 0.6, roof)]
    for wx in (-1.1, 1.5):
        parts.append(box('frame', x + wx, f - 0.02, z + 0.85, 0.36, 0.05, 0.38, wood))
        parts.append(box('window', x + wx, f - 0.05, z + 0.85, 0.28, 0.05, 0.3, glass))
        if TIME == 'night':
            parts.append(window_light(x + wx, f - 0.75, z + 0.75))
    pivot = bpy.data.objects.new('house', None)
    pivot.location = (x, y, z)
    bpy.context.scene.collection.objects.link(pivot)
    bpy.context.view_layer.update()
    for p in parts:
        p.parent = pivot
        p.matrix_parent_inverse = pivot.matrix_world.inverted()
    pivot.rotation_euler = (0, 0, math.radians(-24))


def mid_layer(samples):
    scene = landscape_scene(samples)
    hx, hy = HOUSE

    def path(X, Y):
        t = np.clip((Y - 5) / 16, 0, 1)
        center = -1.0 + 3.4 * np.sin(t * 3.4) * (1 - t) + (hx + 1.6) * t ** 1.6
        width = 0.95 - 0.4 * t
        return smoothstep(width + 0.35, width - 0.1, np.abs(X - center)) * smoothstep(22.2, 21, Y)

    grass = paint('meadow', ['#9cc765', '#b9d877', '#86b75c', '#c9df86'], 0.16, attribute=('mask', '#d3dbe6' if SNOW else '#ecd6a6'), snow_start=-0.6)
    terrain('meadow', mid_height, np.linspace(-26, 26, 520), np.linspace(2, 36, 340), grass, mask=path)
    ground = lambda x, y: float(mid_height(np.array(x), np.array(y)))
    house(hx, hy, ground(hx, hy))
    bark = paint('bark', ['#80604a', '#96755a'], 1.5)
    leaves = [paint('leaf-a', ['#5f9f4e', '#86bd5a', '#4b8a4c'], 0.75),
              paint('leaf-b', ['#4fa58c', '#7cc3a2', '#3f8f80'], 0.75),
              paint('leaf-c', ['#8fbf52', '#b5d265', '#74ab4c'], 0.75)]
    rng = random.Random(3)
    for x, y, size, leaf, kind in [
        (-11.6, 23.5, 3.1, 0, 'round'), (-9.6, 25.5, 2.4, 2, 'round'), (-2.6, 25.0, 1.9, 1, 'round'),
        (7.0, 23.5, 3.2, 1, 'round'), (9.8, 24.5, 2.5, 0, 'round'), (12.2, 25.0, 2.0, 'poplar' and 2, 'poplar'),
        (13.5, 25.4, 2.2, 0, 'poplar'), (4.2, 26, 1.5, 2, 'round'),
    ]:
        tree(rng, x, y, ground(x, y), size, leaves[leaf], bark, kind)
    items = []
    for _ in range(46):  # hedge row and bushes
        x = rng.choice([rng.uniform(1, 12), rng.uniform(-14, -8)])
        y = 15.5 + 1.0 * math.sin(x * 0.5) + rng.uniform(-0.3, 0.3)
        r = rng.uniform(0.28, 0.55)
        items.append(((x, y, ground(x, y) + r * 0.4), (r, r, r * 0.85)))
    blobs('hedge', items, paint('hedge', ['#6fa653', '#8cbc5d', '#5b9450'], 0.8))
    return scene


def near_height(X, Y):
    crest = 0.35 + 0.55 * np.sin(X * 0.42 - 0.9) + 0.12 * np.sin(X * 1.1)
    return -0.25 + crest * smoothstep(-7, 3, Y) - np.maximum(Y - 3, 0) ** 2 * 0.13


def path_center(Y):
    t = (Y + 6) / 10
    return 0.5 - 1.7 * t + 0.75 * np.sin(t * 5.2)


def near_layer(samples):
    scene = landscape_scene(samples)

    def path(X, Y):
        wobble = 0.08 * np.sin(Y * 3.1) + 0.05 * np.sin(Y * 7.7 + 1)
        return smoothstep(0.86, 0.6, np.abs(X - path_center(Y)) + wobble)

    grass = paint('grass', ['#6fae4c', '#8fc458', '#5c9c49', '#a5cf62'], 0.42, attribute=('mask', '#cfd8e4' if SNOW else '#ead2a0'), snow_start=-0.6)
    terrain('grass', near_height, np.linspace(-13, 13, 620), np.linspace(-9, 8, 420), grass, mask=path)
    ground = lambda x, y: float(near_height(np.array(x), np.array(y)))
    rng = random.Random(11)

    # grass tufts, thicker away from the path
    blade_mats = [paint('blade-a', ['#5d9b45', '#79b24d'], 1.0), paint('blade-b', ['#97c75c', '#b4d86c'], 1.0)]
    for m, mat in enumerate(blade_mats):
        verts, faces = [], []
        for _ in range(620):
            x, y = rng.uniform(-9, 9), rng.uniform(-6, 3.2)
            if abs(x - path_center(y)) < 0.95:
                continue
            z = ground(x, y)
            for _ in range(5):
                a, lean = rng.uniform(-0.06, 0.06), rng.uniform(-0.1, 0.1)
                hgt = rng.uniform(0.1, 0.24)
                k = len(verts)
                verts += [(x + a - 0.018, y, z - 0.02), (x + a + 0.018, y, z - 0.02), (x + a + lean, y, z + hgt)]
                if not SNOW or k % 7 == 0:  # only a few blades stick out of the snow
                    faces.append((k, k + 1, k + 2))
        mesh(f'blades{m}', verts, faces, mat, smooth=False)

    # flowers in drifts rather than evenly sprinkled
    palette = {'#ffffff': '#fff7ea', '#f2c230': '#ffd95a', '#e8685c': '#f08a78', '#9d86d6': '#b7a4e4', '#f4a3b8': '#f9c1cf'}
    drifts = [(-3.6, -2.6), (-2.3, -4.0), (-4.6, 0.2), (2.6, -3.6), (4.3, -2.0), (1.9, -0.6), (3.4, 1.4), (-1.9, 0.9), (5.2, 0.4)]
    for (base, tint), k in zip(palette.items(), range(5)):
        items, centers = [], []
        for d, (dx, dy) in enumerate(drifts):
            for _ in range(11 if d % 5 == k or (d + 2) % 5 == k else 2):
                x, y = dx + rng.gauss(0, 0.75), dy + rng.gauss(0, 0.5)
                if abs(x - path_center(y)) < 0.95 or y > 2.6:
                    continue
                z = ground(x, y) + rng.uniform(0.12, 0.24)
                r = rng.uniform(0.05, 0.075)
                for p in range(5):
                    a = 2 * math.pi * p / 5
                    items.append(((x + math.cos(a) * r * 0.8, y, z + math.sin(a) * r * 0.8), (r * 0.62, r * 0.35, r * 0.62)))
                centers.append(((x, y - r * 0.35, z), (r * 0.4, r * 0.3, r * 0.4)))
        if SNOW:
            continue  # buried, but the random sequence stays the same as in summer
        blobs('petals', items, paint('petal' + base, [base, tint], 3, emission=0.25), detail=1)
        blobs('centers', centers, paint('center' + base, ['#f0b429' if base != '#f2c230' else '#c9822a'], 3), detail=1)

    # fence following the crest on the left
    wood = paint('fence', ['#a57d58', '#bb9470', '#8d6848'], 2.2)
    posts = []
    for i in range(7):
        x = -7.3 + i * 0.88
        y = 1.5 + 0.12 * math.sin(i * 1.3)
        z = ground(x, y)
        tilt = rng.uniform(-0.05, 0.05)
        rod('post', (x, y, z - 0.1), (x + tilt, y, z + 0.92 + rng.uniform(-0.04, 0.04)), 0.065, 0.055, wood)
        posts.append((x, y - 0.06, z))
    for a, b in zip(posts, posts[1:]):
        for lift in (0.4, 0.72):
            rod('rail', (a[0] - 0.08, a[1], a[2] + lift), (b[0] + 0.08, b[1], b[2] + lift + rng.uniform(-0.03, 0.03)), 0.04, 0.036, wood)

    if SNOW:
        blobs('caps', [((x, y + 0.06, z + 0.96), (0.11, 0.1, 0.07)) for x, y, z in posts], paint('cap', ['#ffffff', '#f2f7ff'], 2))

    # the tree the sheep shelter under; SHELTER in src/domain/flock.ts matches its place
    tx, ty = 4.1, 1.9
    tree(rng, tx, ty, ground(tx, ty), 2.2, paint('shelter', ['#6aa84a', '#8fc256', '#559a4c'], 0.9),
         paint('shelter-bark', ['#80604a', '#96755a'], 1.5), lift=0.38)
    stones = [((path_center(y) + side * 0.92, y, ground(path_center(y) + side * 0.92, y) + 0.02), (r, r * 0.8, r * 0.6))
              for y, side, r in ((-3.6, 1, 0.12), (-3.3, 1, 0.08), (-1.6, -1, 0.11), (0.5, 1, 0.09), (-4.7, -1, 0.1))]
    blobs('stones', stones, paint('stone', ['#b9b3a8', '#cfcabf'], 3))
    return scene


# --------------------------------------------------------------------------- sheep

SHEEP_CELL = (256, 192)  # one picture; the feet stand at (142, 172)
SHEEP_PX = 140  # pixels per unit of sheep
SHEEP_COLUMNS = 6
STEP = 0.135  # how far a foot swings each way; one stride covers 4 * STEP
SHEEP_POSES = (
    [dict(stride=i / 8) for i in range(8)]  # 0-7 walking
    + [dict(head=h) for h in (0.0, 0.35, 0.7, 1.0)]  # 8 standing, 11 head in the grass
    + [dict(head=1.0, chew=1.0)]  # 12
    + [dict(yaw=a) for a in (30, 60, 90, 120, 150)]  # 13-17 turning left to right
    + [dict(lie=0.5), dict(lie=1.0), dict(lie=1.0, doze=0.5)]  # 18-20 lying down
    + [dict(lie=1.0, doze=1.0), dict(lie=1.0, doze=1.0, breath=1.0)]  # 21-22 asleep
)


def sheep(origin, mats, stride=None, head=0.0, chew=0.0, yaw=0.0, lie=0.0, doze=0.0, breath=0.0):
    """A sheep of about one unit, facing left (-x) at yaw 0, feet on z = 0 of its own space."""
    wool, face = mats
    rng = random.Random(5)
    parts = []
    phase = 0 if stride is None else stride * 2 * math.pi
    bob = 0 if stride is None else 0.012 * math.sin(2 * phase)
    bob -= 0.25 * lie
    puff = 1 + 0.035 * breath
    items = [((0, 0, 0.62 + bob), (0.5, 0.34, 0.34 * puff))]
    for _ in range(80):
        d = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1))).normalized()
        r = rng.uniform(0.09, 0.14)
        items.append(((d.x * 0.47, d.y * 0.32, 0.62 + bob + d.z * 0.31 * puff), (r, r, r)))
    up, down = Vector((-0.62, 0, 0.8 + bob)), Vector((-0.7 - 0.03 * chew, 0, 0.23 + 0.02 * chew))
    hc = up.lerp(down, head).lerp(Vector((-0.66, -0.1, 0.13)), doze)
    shoulder = Vector((-0.38, 0, 0.68 + bob))
    for t in (0.3, 0.6):
        c = shoulder.lerp(hc, t)
        items.append((tuple(c), (0.17 - 0.05 * t,) * 3))
    tilt = math.radians(22 + 14 * head - 12 * doze)  # muzzle forward
    fwd = Vector((-math.cos(tilt), 0, -math.sin(tilt)))
    top = Vector((-math.sin(tilt), 0, math.cos(tilt))) if head < 0.5 else Vector((0.1, 0, 0.99))
    crown = hc + top * 0.15 - fwd * 0.05
    for dy in (-0.06, 0.06):
        items.append(((crown.x, dy, crown.z), (0.1, 0.09, 0.075)))
    parts.append(blobs('wool', items, wool))
    muzzle = hc + fwd * 0.12
    parts.append(blobs('head', [(tuple(hc), (0.15, 0.125, 0.15)), (tuple(muzzle), (0.115, 0.09, 0.1)),
                                ((hc.x + 0.03, -0.17, hc.z + 0.06), (0.05, 0.1, 0.04)),
                                ((hc.x + 0.03, 0.17, hc.z + 0.06), (0.05, 0.1, 0.04))], face))
    for lx, ly, offset in ((0.27, -0.15, 0.0), (-0.27, -0.15, 0.25), (0.27, 0.15, 0.5), (-0.27, 0.15, 0.75)):
        dx = lift = 0
        if stride is not None:
            u = (stride + offset) % 1
            if u < 0.5:  # on the ground, moving back at a steady pace
                dx = STEP * (4 * u - 1)
            else:
                dx = STEP * math.cos((u - 0.5) * 2 * math.pi)
                lift = 0.09 * math.sin((u - 0.5) * 2 * math.pi)
        if lie == 1:  # folded in front of the body and under the haunch
            parts.append(rod('leg', (lx - 0.15, ly * 1.3, 0.05), (lx + 0.02, ly * 1.1, 0.12), 0.042, 0.055, face))
            continue
        parts.append(rod('leg', (lx + dx, ly, lift), (lx + dx * 0.15, ly, 0.45), 0.05, 0.058, face))
    pivot = bpy.data.objects.new('sheep', None)
    bpy.context.scene.collection.objects.link(pivot)
    for p in parts:
        p.parent = pivot
    pivot.rotation_euler = (0, 0, math.radians(yaw))
    pivot.location = origin


def sheep_sheet(samples):
    """All poses in one render, each painted with the same seed so the brushwork does not flicker."""
    cw, ch = SHEEP_CELL
    rows = -(-len(SHEEP_POSES) // SHEEP_COLUMNS)
    width, height = cw * SHEEP_COLUMNS, ch * rows
    scene = reset(width, height, samples)
    light(scene)
    pitch = math.radians(13)
    right, up = Vector((1, 0, 0)), Vector((0, math.sin(pitch), math.cos(pitch)))
    camera(scene, Vector((0, -20 * math.cos(pitch), 20 * math.sin(pitch))), 13, ortho=width / SHEEP_PX)
    mats = (paint('wool', ['#fffdf6', '#f7f0e4', '#ffffff'], 2), paint('face', ['#5b4c49', '#6d5c56'], 3))
    for i, pose in enumerate(SHEEP_POSES):
        px = (i % SHEEP_COLUMNS) * cw + 142 - width / 2
        py = height / 2 - ((i // SHEEP_COLUMNS) * ch + 172)
        sheep((right * px + up * py) / SHEEP_PX, mats, **pose)
    sheet = render(scene, 'sheep')
    y, x = np.mgrid[0:ch, 0:cw]
    for i, pose in enumerate(SHEEP_POSES):
        cell = np.s_[(i // SHEEP_COLUMNS) * ch:(i // SHEEP_COLUMNS + 1) * ch, (i % SHEEP_COLUMNS) * cw:(i % SHEEP_COLUMNS + 1) * cw]
        img = watercolor(sheet[cell], 8, radius=3.2, wobble=0.9, edge=1.0, wash=0.08, grain=0.03)
        # soft shadow on the grass, underneath
        half = 74 - 22 * abs(math.sin(math.radians(pose.get('yaw', 0))))
        shade = 0.34 * np.exp(-(((x - 148) / half) ** 2 + ((y - 168) / 10) ** 2) ** 1.5)
        a = img[..., 3]
        out_a = a + shade * (1 - a)
        rgb = (img[..., :3] * a[..., None] + np.array([0.14, 0.24, 0.24]) * (shade * (1 - a))[..., None]) / np.maximum(out_a, 1e-4)[..., None]
        out_a[out_a < 0.012] = 0
        sheet[cell] = np.concatenate([rgb, out_a[..., None]], -1)
    return sheet


# --------------------------------------------------------------------------- clouds, sun, moon

CLOUDS = {  # name: (seed, lobes as (x, z, radius)) in units where the picture is 6 wide
    'cloud-1': (1, [(-1.55, -0.45, 0.5), (-0.95, -0.12, 0.72), (-0.05, 0.22, 0.98), (0.85, -0.02, 0.74), (1.55, -0.42, 0.5)]),
    'cloud-2': (2, [(-1.7, -0.5, 0.42), (-1.0, -0.3, 0.6), (-0.1, -0.1, 0.72), (0.75, 0.22, 0.95), (1.6, -0.38, 0.56)]),
    'cloud-3': (3, [(-1.25, -0.35, 0.58), (-0.45, 0.28, 0.92), (0.45, 0.0, 0.76), (1.25, -0.42, 0.5)]),
    'cloud-4': (4, [(-1.95, -0.52, 0.38), (-1.2, -0.25, 0.62), (-0.35, 0.02, 0.76), (0.5, -0.1, 0.68), (1.25, -0.28, 0.58), (1.95, -0.55, 0.34)]),
    'storm-1': (5, [(-1.9, -0.35, 0.6), (-1.1, 0.12, 0.86), (-0.1, 0.32, 1.02), (0.95, 0.15, 0.9), (1.85, -0.3, 0.62)]),
    'storm-2': (6, [(-2.0, -0.4, 0.52), (-1.25, -0.1, 0.74), (-0.35, 0.18, 0.9), (0.65, 0.36, 1.02), (1.6, -0.12, 0.76), (2.1, -0.45, 0.45)]),
}


def cloud_scene(name, samples):
    storm = name.startswith('storm')
    seed, lobes = CLOUDS[name]
    scene = reset(*((900, 540) if storm else (600, 360)), samples)
    if storm:
        light(scene, (0.5, 0.45, -1), 2.1, '#eef3ff', '#a9b9d2', 0.72, 25)
    else:
        light(scene, (0.6, 0.5, -1), 2.0, '#fff4e2', '#cfdff5', 0.85, 25)
    camera(scene, (0, -20, 0), ortho=6)
    rng = random.Random(seed)
    items = []
    base = -0.85
    for x, z, r in lobes:
        z = base + r * 0.94 + 0.35 * max(z, 0)  # every lobe rests on the same flat base
        items.append(((x, 0, z), (r, r * 0.8, r * 0.94)))
        for _ in range(30):
            d = Vector((rng.gauss(0, 1), rng.gauss(0, 0.8), rng.gauss(0.25, 1))).normalized()
            s = r * rng.uniform(0.24, 0.46)
            cz = z + d.z * r * 0.82
            if cz - s * 0.6 < base:
                cz = base + s * 0.6 + rng.uniform(-0.06, 0.06)
            items.append(((x + d.x * r * 0.86, d.y * r * 0.7, cz), (s, s, s * 0.88)))
    colors = ['#a9b4c6', '#bcc6d4', '#98a5ba'] if storm else ['#ffffff', '#f6f9ff', '#fffdf8']
    obj = blobs('cloud', items, paint('cloud', colors, 0.9, emission=0.0 if storm else 0.12), detail=3)
    remesh = obj.modifiers.new('merge', 'REMESH')
    remesh.mode = 'VOXEL'
    remesh.voxel_size = 0.035
    remesh.use_smooth_shade = True
    soften = obj.modifiers.new('soften', 'SMOOTH')
    soften.factor = 0.6
    soften.iterations = 16
    return scene


def celestial_scene(name, samples):
    scene = reset(512, 512, samples)
    camera(scene, (0, -20, 0), ortho=2 / 0.6)  # body diameter = 60% of the picture
    if name == 'sun':
        light(scene, sun=0.0, sky='#ffffff', sky_strength=0.0)
        mat = paint('sun', ['#ffb63f', '#ffd45e', '#ffe58a', '#ffc64d'], 1.3, emission=1.0)
    else:
        light(scene, (0.35, 0.9, -0.35), 1.5, '#fff6e0', '#f2f0ea', 0.85, 40)
        mat = paint('moon', ['#e3dbc0', '#fbf3d8', '#fffaea', '#f0e7cc'], 1.25, emission=0.2)
    v, f = sphere(6)
    v = v.copy()
    if name == 'moon':
        rng = random.Random(9)
        for _ in range(46):  # shallow craters on the near side
            c = np.array([rng.uniform(-0.85, 0.85), -1, rng.uniform(-0.85, 0.85)])
            c /= np.linalg.norm(c)
            r = rng.choice([0.06, 0.08, 0.11, 0.17])
            d = np.linalg.norm(v - c, axis=1) / r
            v *= (1 + r * (-0.08 * np.exp(-(d / 0.75) ** 4) + 0.03 * np.exp(-((d - 1) / 0.22) ** 2)))[:, None]
    mesh(name, v.tolist(), f.tolist(), mat)
    return scene


# --------------------------------------------------------------------------- watercolor

PAD = 48


def blur(a, sigma):
    """Gaussian blur over the last two axes of (..., H, W), edges already padded."""
    h, w = a.shape[-2:]
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None]
    return np.fft.irfft2(np.fft.rfft2(a) * np.exp(-2 * (math.pi * sigma) ** 2 * (fx ** 2 + fy ** 2)), s=(h, w))


def noise(rng, shape, sigma):
    """Smooth, tileable noise with mean 0 and standard deviation 1."""
    n = blur(rng.standard_normal(shape), sigma)
    return (n - n.mean()) / n.std()


def warp(img, dx, dy):
    h, w = img.shape[-2:]
    y, x = np.mgrid[0:h, 0:w]
    x, y = np.clip(x + dx, 0, w - 1.001), np.clip(y + dy, 0, h - 1.001)
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = x - x0, y - y0
    return (img[:, y0, x0] * (1 - fx) * (1 - fy) + img[:, y0, x0 + 1] * fx * (1 - fy)
            + img[:, y0 + 1, x0] * (1 - fx) * fy + img[:, y0 + 1, x0 + 1] * fx * fy)


def brush(img, radius):
    """Kuwahara filter with 8 soft sectors: flat dabs of pigment with crisp borders."""
    h, w = img.shape[-2:]
    yy, xx = np.mgrid[0:h, 0:w]
    yy, xx = np.minimum(yy, h - yy) * np.where(yy > h / 2, -1, 1), np.minimum(xx, w - xx) * np.where(xx > w / 2, -1, 1)
    g = np.exp(-(xx ** 2 + yy ** 2) / (2 * (radius / 1.6) ** 2)) * (xx ** 2 + yy ** 2 <= (radius * 1.5) ** 2)
    ang = np.arctan2(yy, xx)
    F, F2 = np.fft.rfft2(img), np.fft.rfft2(img ** 2)
    num, den = 0, 0
    for k in range(8):
        d = np.angle(np.exp(1j * (ang - k * math.pi / 4)))
        ker = g * np.clip(np.cos(d * 2), 0, None) ** 1.5 * (np.abs(d) < math.pi / 4)
        ker[0, 0] = 0.15
        K = np.fft.rfft2(ker / ker.sum())
        mean = np.fft.irfft2(F * K, s=(h, w))
        var = np.clip(np.fft.irfft2(F2 * K, s=(h, w)) - mean ** 2, 0, None).sum(0)
        weight = 1 / (1e-5 + var) ** 3
        num, den = num + mean * weight, den + weight
    return num / den


def watercolor(rgba, seed, radius=4, wobble=2.0, edge=1.0, wash=0.16, grain=0.05, soft=0.0, fray=0.0):
    """rgba: (H, W, 4) straight alpha in 0..1. Returns the painted picture in the same form."""
    rng = np.random.default_rng(seed)
    p = np.pad(rgba, ((PAD, PAD), (PAD, PAD), (0, 0)), mode='edge').transpose(2, 0, 1).astype(np.float64)
    shape = p.shape[1:]
    p[:3] *= p[3]
    p = warp(p, wobble * noise(rng, shape, 9) + 0.5 * wobble * noise(rng, shape, 3),
             wobble * noise(rng, shape, 9) + 0.5 * wobble * noise(rng, shape, 3))
    p = brush(p, radius)
    if soft:
        # wet edge: feather outwards, unevenly
        wet = np.clip(0.5 + 0.5 * noise(rng, shape, 22), 0, 1)
        p = blur(p, soft * 0.35) * (1 - wet) + blur(p, soft) * wet
    a = np.clip(p[3], 0, 1)
    rgb = np.clip(p[:3] / np.maximum(a, 1e-3), 0, 1)
    if fray:
        a = np.clip(a * (1 + fray * noise(rng, shape, 7) * 4 * a * (1 - a)), 0, 1)

    # pigment density: pools at the borders of a wash, drifts across it, settles in the paper
    lum = (rgb * np.array([0.3, 0.59, 0.11])[:, None, None]).sum(0)
    border = np.clip(blur(lum, 5) - blur(lum, 1.0), -0.12, 0.12) * 2.4  # the darker side of a border gets darker
    rim = np.clip(a - blur(a, 4), 0, 1) * 0.9
    drift = 0.65 * noise(rng, shape, 60) + 0.45 * noise(rng, shape, 18)
    settle = noise(rng, shape, 0.9) + 0.7 * noise(rng, shape, 2.2)
    d = 1 + edge * (border + rim) + wash * drift + grain * settle
    d = np.clip(d, 0.35, 2.2)
    rgb = np.clip(rgb - (rgb - rgb ** 2) * (d - 1), 0, 1)
    out = np.concatenate([rgb, a[None]]).transpose(1, 2, 0)
    return out[PAD:-PAD, PAD:-PAD]


def halo(img, color, reach, strength, seed):
    """Bleed of pigment around a round body whose radius is 30% of the picture."""
    h, w = img.shape[:2]
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    r = np.hypot(x - (w - 1) / 2, y - (h - 1) / 2) / (0.3 * w)
    t = np.clip((r + 0.035 * noise(rng, (h, w), 16) - 0.96) / reach, 0, 1)
    glow = strength * (1 - t) ** 2.2 * (r < 1.62)
    a = img[..., 3]
    out_a = a + glow * (1 - a)
    rgb = (img[..., :3] * a[..., None] + np.array(color) * (glow * (1 - a))[..., None]) / np.maximum(out_a, 1e-4)[..., None]
    return np.concatenate([rgb, out_a[..., None]], -1)


def window_glow(img):
    """Warm light spreading from the lit windows, the only bright yellow in the night pictures."""
    rgb, a = img[..., :3], img[..., 3]
    lit = np.clip((rgb[..., 0] - 0.8) / 0.1, 0, 1) * np.clip((rgb[..., 0] - rgb[..., 2] - 0.25) / 0.1, 0, 1) * a
    glow = 1.5 * blur(lit, 9) + 2.2 * blur(lit, 26)
    glow = np.clip(glow, 0, 0.8)[..., None]
    out = 1 - (1 - rgb) * (1 - glow * np.array([1.0, 0.72, 0.34]))
    return np.concatenate([out, a[..., None]], -1)


def paper():
    """Tileable cold-press paper, lit from the upper left."""
    rng = np.random.default_rng(21)
    s = (512, 512)
    bump = noise(rng, s, 2.4) + 0.6 * noise(rng, s, 5) + 0.35 * noise(rng, s, 1.1)
    slope = (np.roll(bump, 1, 0) - np.roll(bump, -1, 0)) + (np.roll(bump, 1, 1) - np.roll(bump, -1, 1))
    slope /= slope.std()
    v = np.clip(0.95 - 0.022 * slope + 0.008 * noise(rng, s, 30), 0, 1)
    return np.repeat(v[..., None], 3, -1)


# --------------------------------------------------------------------------- files


def write_image(path, img):
    """Save a (H, W, 3 or 4) picture with straight alpha as WebP."""
    h, w, c = img.shape
    if c == 3:
        img = np.concatenate([img, np.ones((h, w, 1))], -1)
    pixels = np.clip(img, 0, 1).astype(np.float32)
    pixels[pixels[..., 3] < 0.5 / 255] = 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out = bpy.data.images.new('out', w, h, alpha=True)
    out.alpha_mode = 'STRAIGHT'
    out.pixels.foreach_set(pixels[::-1].ravel())
    out.file_format = 'WEBP'
    out.save(filepath=path, quality=QUALITY)
    bpy.data.images.remove(out)
    print(f'wrote {path} {w}x{h} {os.path.getsize(path) // 1024} KB')


def render(scene, name):
    path = os.path.join(tempfile.gettempdir(), f'cloudia-{name}.png')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    img.alpha_mode = 'STRAIGHT'
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    os.remove(path)
    return px.reshape(h, w, 4)[::-1].copy()


LANDSCAPE = {
    'far': (far_layer, dict(radius=5, wobble=2.4, edge=0.9, wash=0.22, grain=0.03)),
    'mid': (mid_layer, dict(radius=3.6, wobble=1.6, edge=1.1, wash=0.2, grain=0.035)),
    'near': (near_layer, dict(radius=3.2, wobble=1.3, edge=1.0, wash=0.2, grain=0.035)),
}
LANDSCAPE.update({name + kind: style for name, style in LANDSCAPE.items() for kind in ('-snow', '-dusk', '-night', '-night-snow')})


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(ROOT, 'public', 'art', 'watercolor'))
    ap.add_argument('--only', default='')
    ap.add_argument('--samples', type=int, default=48)
    args = ap.parse_args(argv)
    names = [*LANDSCAPE, 'sheep', *CLOUDS, 'sun', 'moon', 'paper']
    if args.only:
        names = [n for n in args.only.split(',') if n]
    out = os.path.abspath(args.out)
    for i, name in enumerate(names):
        if name in LANDSCAPE:
            global SNOW, TIME
            SNOW = name.endswith('-snow')
            TIME = next((t for t in ('dusk', 'night') if t in name), 'day')
            build, style = LANDSCAPE[name]
            img = watercolor(render(build(args.samples), name), 100 + len(name.split('-')[0]), **style)
            if name.startswith('mid-night'):
                img = window_glow(img)
            write_image(os.path.join(out, 'landscape', name + '.webp'), img)
        elif name == 'sheep':
            SNOW, TIME = False, 'day'
            write_image(os.path.join(out, 'landscape', 'sheep.webp'), sheep_sheet(args.samples))
        elif name in CLOUDS:
            storm = name.startswith('storm')
            img = watercolor(render(cloud_scene(name, args.samples), name), CLOUDS[name][0], radius=5 if storm else 4,
                             wobble=4 if storm else 3, edge=0.6, wash=0.18 if storm else 0.1, grain=0.03,
                             soft=9 if storm else 6, fray=0.5)
            write_image(os.path.join(out, 'clouds', name + '.webp'), img)
        elif name in ('sun', 'moon'):
            img = watercolor(render(celestial_scene(name, args.samples), name), 40, radius=4, wobble=1.0, edge=0.8, wash=0.22, grain=0.05)
            img = halo(img, (1.0, 0.82, 0.42), 0.62, 0.6, 3) if name == 'sun' else halo(img, (0.95, 0.95, 0.86), 0.6, 0.4, 4)
            write_image(os.path.join(out, 'celestial', name + '.webp'), img)
        elif name == 'paper':
            write_image(os.path.join(out, 'paper.webp'), paper())
        else:
            sys.exit(f'unknown picture: {name}')


main()
