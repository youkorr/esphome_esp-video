/*
 * SPDX-License-Identifier: MIT
 * Copyright (c) 2026 youkorr (Mallow)
 * Part of the ESP32-P4 3D SDK preview.
 *
 * Rounder shapes for e3d meshes, made once when a model is loaded: nothing here
 * runs while drawing.
 *
 * e3d_mesh_subdivide is Loop subdivision: every triangle becomes four and every
 * point moves towards the smooth surface its neighbours describe, so a curved
 * hull built from a few sections stops showing its facets and its silhouette
 * stops showing corners. Edges that are meant to be sharp stay sharp: where two
 * faces meet at more than crease_deg, where the colour changes (a painted stripe,
 * a canopy), and where the mesh is open, the edge is a crease (its points move
 * along it only) and a point where three such edges meet does not move. A box
 * stays a box; a cylinder's caps keep their rim.
 *
 * Four times the triangles: subdivide what is close to the camera and large on
 * screen (the player's ship), not the whole scene.
 */
#ifndef E3D_SHAPE_H
#define E3D_SHAPE_H

#include "e3d.h"

#ifdef __cplusplus
extern "C" {
#endif

/* A new mesh, m subdivided once, finished with crease_deg (the same angle decides
 * which edges stay sharp and how the new normals are smoothed). m is unchanged.
 * NULL when out of memory or when the result would pass e3d's limits (65535
 * vertices, 21845 triangles: m may have up to 5461). */
e3d_mesh *e3d_mesh_subdivide(const e3d_mesh *m, float crease_deg);

#ifdef __cplusplus
}
#endif

#endif
