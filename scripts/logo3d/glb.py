"""Read triangles out of a binary glTF (.glb) with the standard library only.

Enough of the format to get printable geometry out of an image-to-3D result:
the JSON chunk, the BIN chunk, accessors, buffer views, and the node transforms
needed to place each mesh in world space. Materials, textures, animations and
external buffers are all ignored on purpose.
"""

from __future__ import annotations

import json
import math
import pathlib
import struct

# glTF componentType -> (struct format, byte size)
_COMPONENT = {
    5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
    5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4),
}
_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _chunks(data: bytes):
    magic, _, length = struct.unpack("<4sII", data[:12])
    if magic != b"glTF":
        raise ValueError("not a GLB file")
    out = {}
    off = 12
    while off < length:
        clen, ctype = struct.unpack("<I4s", data[off:off + 8])
        out[ctype.strip(b"\x00")] = data[off + 8:off + 8 + clen]
        off += 8 + clen + ((4 - clen % 4) % 4)
    return out


def _read_accessor(gltf, binary, index):
    acc = gltf["accessors"][index]
    fmt, size = _COMPONENT[acc["componentType"]]
    per = _COUNT[acc["type"]]
    view = gltf["bufferViews"][acc["bufferView"]]
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = view.get("byteStride") or size * per

    values = []
    for i in range(acc["count"]):
        start = base + i * stride
        values.append(struct.unpack_from("<" + fmt * per, binary, start))
    return values


def _matrix(node):
    if "matrix" in node:                       # column-major in glTF
        m = node["matrix"]
        return [[m[0], m[4], m[8], m[12]],
                [m[1], m[5], m[9], m[13]],
                [m[2], m[6], m[10], m[14]],
                [m[3], m[7], m[11], m[15]]]

    t = node.get("translation", [0, 0, 0])
    r = node.get("rotation", [0, 0, 0, 1])     # xyzw quaternion
    s = node.get("scale", [1, 1, 1])
    x, y, z, w = r
    rot = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    return [[rot[i][j] * s[j] for j in range(3)] + [t[i]] for i in range(3)] + [[0, 0, 0, 1]]


def _multiply(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _apply(m, p):
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))


IDENTITY = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


def load_triangles(path: str):
    """Return a flat list of world-space triangles from every mesh in the file."""
    data = pathlib.Path(path).read_bytes()
    parts = _chunks(data)
    gltf = json.loads(parts[b"JSON"])
    binary = parts[b"BIN"]

    tris = []

    def walk(node_index, parent):
        node = gltf["nodes"][node_index]
        world = _multiply(parent, _matrix(node))
        if "mesh" in node:
            for prim in gltf["meshes"][node["mesh"]].get("primitives", []):
                if prim.get("mode", 4) != 4:          # triangles only
                    continue
                pos = _read_accessor(gltf, binary, prim["attributes"]["POSITION"])
                verts = [_apply(world, p) for p in pos]
                if "indices" in prim:
                    idx = [i[0] for i in _read_accessor(gltf, binary, prim["indices"])]
                else:
                    idx = list(range(len(verts)))
                for k in range(0, len(idx) - 2, 3):
                    tris.append((verts[idx[k]], verts[idx[k + 1]], verts[idx[k + 2]]))
        for child in node.get("children", []):
            walk(child, world)

    scene = gltf.get("scenes", [{}])[gltf.get("scene", 0)]
    roots = scene.get("nodes") or list(range(len(gltf.get("nodes", []))))
    for r in roots:
        walk(r, IDENTITY)
    return tris
