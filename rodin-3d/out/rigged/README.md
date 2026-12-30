### 2. High-Level Final State of `2-to-vertex-color.py`

In glTF, geometry attributes (position, normal, color) are always stored on **vertices (points)**, never directly on triangles. To force crisp, hard edges between polygons, **all three functions disconnect every triangle** so no two triangles share a corner point (every triangle owns 3 private vertices).

What is stored in the final `.glb` file:

- **Reflectiveness / Surface finish:** Not stored per point or per polygon. The entire mesh shares **one material-wide matte setting** (`metallicFactor = 0.0`, `roughnessFactor = 0.85` or `0.95`). No gloss, roughness, metallic, or bump maps remain.
- **Faceted lighting (Normals):** All 3 corner points of a triangle store the **exact same normal vector** pointing perpendicular to that triangle. Light therefore hits each triangle as one flat plane instead of curving smoothly across edges.

- **Color (depends on which of the 3 output files you open):**

  1. `ducky_flat_basecolor.glb` (`flattenGlbKeepBaseColor`): **Flat faceted lighting + 2D color image.** Vertices store no colors; instead, each triangle maps onto a single 2D color image (`baseColorTexture`) via UV coordinates. Fine painted details (eyes, eyebrows, lips) render sharply inside individual triangles while 3D lighting stays flat and matte.


  2. `ducky_vcol_solid.glb` (`isFlatColor=True`): **Flat solid color per triangle.** No image textures exist in the file. All 3 private corner points of a triangle store the identical RGB value, so the triangle renders as one uniform solid color.

  3. `ducky_vcol_grad.glb` (`isFlatColor=False`): **Gradient per triangle.** No image textures exist in the file. Each of the 3 corner points of a triangle can store a different RGB value, and the GPU renders a smooth linear color gradient across the triangle between its 3 corners.

