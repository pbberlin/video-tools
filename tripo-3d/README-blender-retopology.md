### 3. Exact Blender UI Walkthrough (Blender 4.x / 5.x)

Quick layout reference so you always know which bar to look at:

* Top-Left of 3D Viewport: Mode Dropdown (`Object Mode` / `Edit Mode`) + Menus (`View`, `Select`, `Add`, `Object` or `Mesh`). When in `Edit Mode`, three tiny icons appear right next to `Edit Mode`: Vertex (dot, key `1`), Edge (line, key `2`), Face (square, key `3`).

* Top-Center of 3D Viewport: Magnet Icon (*Snapping*) + its Snap Target dropdown right next to it.

* Top-Right of Screen: Outliner (tree list of all objects in the scene).

* Bottom-Right of Screen: Properties Editor — look at the vertical column of colored icons along its left edge (especially the Blue Wrench icon = *Modifiers* and Red Checkered Sphere icon = *Materials*).

---

#### Step 1: Import `.fbx` & Align the 2D Reference Image

1. Select the default Cube -> press `Delete`.

2. Top-left main window menu: `File` -> `Import` -> `FBX (.fbx)` -> select `mesh_lowpoly.fbx`.

3. Press `Numpad 1` to snap to Front Orthographic view (no numpad: click the green `-Y` circle on the axis gizmo in the top-right corner of the 3D Viewport). Confirm the text in the top-left corner of the viewport says `Front Orthographic` (if `Front Perspective`, press `Numpad 5`).

4. Make sure the top-left dropdown says `Object Mode`. Click `Add` -> `Image` -> `Reference` -> choose `front_aligned.png`.

5. Press `S` (Scale) and `G` (Move) until the 2D image aligns directly over the 3D model.

6. With the Reference Image selected, look at the Bottom-Right Properties Editor -> click the Red Picture-Frame icon (*Data*) -> set `Depth` to `Front`, check `Opacity`, and set it to `0.45` so you see the 2D facet lines ghosted right over your 3D head.

---

#### Step 2: Create New Face, Add Mirror Modifier & Snap to Head

1. In `Object Mode`, click `Add` -> `Mesh` -> `Plane`.

2. Rotate it to face forward: press `R`, then `X`, type `90`, press `Enter`. Press `S` to shrink it down (`~0.05`) and `G` to move it onto the bridge of her nose.

3. Add the Mirror Modifier:
   * Keep your new `Plane` selected (highlighted orange).
   * Go to the Bottom-Right Properties Editor -> click the Blue Wrench icon (*Modifiers* tab on the vertical icon strip).
   * Click the `Add Modifier` button -> `Generate` -> `Mirror` (or type `Mirror` into the search bar at the top of the popup).
   * Inside the Mirror modifier box:
     * Ensure `Axis: X` is blue.
     * Check `Clipping` (locks center-line vertices on nose/lips/chin so the left and right halves never split apart).
     * At the top of the Mirror box, click the Triangle-with-dots icon (*On Cage*) so both mirrored sides display while editing.

4. Turn On Surface Snapping:
   * Look at the Top-Center header of the 3D Viewport.
   * Click the Magnet icon so it turns blue (Active).
   * Click the dropdown arrow right next to the Magnet:
     * Under *Snap Base / Target*, choose `Face Project`.
     * At the bottom of that same dropdown, check `Project Individual Elements`. (Every vertex you move now glues straight onto the 3D depth of `mesh_lowpoly` underneath.)

5. Trace the Facets:
   * With `Plane` selected, switch the top-left dropdown to `Edit Mode` (`Tab`), and click the Vertex Select icon (dot icon, key `1`).
   * Move (`G`) two vertices to the center line of the nose (`Clipping` snaps them to `X=0`) and the outer two vertices onto the corners of a 2D nose facet.
   * Switch to Edge Select (line icon, key `2`), click an edge, press `E` (*Extrude*), drag to the next 2D facet corner, and Left-Click. To close a gap between 3 or 4 vertices, `Shift + Left-Click` them and press `F` (*New Face*).
   * When the face is traced: press `Tab` back to `Object Mode`, Right-Click your new face -> `Shade Flat`.

---

#### Step 3: Separate / Delete Old Face, Simplify Body, and Join

1. Where to Separate or Delete Polygons on `mesh_lowpoly`:
   * Click `mesh_lowpoly` in the Top-Right Outliner (temporarily click the Eye icon next to `Plane` in the Outliner to hide your new face while working on the old one).
   * Switch top-left dropdown to `Edit Mode` (`Tab`) and click the Face Select icon (square icon, key `3`).
   * Make sure X-Ray (the two-overlapping-squares icon at the top-right of the 3D Viewport, shortcut `Alt + Z`) is OFF so you don't select the back of her head/hair through the mesh.
   * Press `C` (*Circle Select*) and paint-drag over all old facial skin polygons down to the jawline; press `Esc` to exit Circle Select.
   * To delete the old face skin: press `Delete` -> click `Faces` (or top menu: `Mesh` -> `Delete` -> `Faces`).
   * If you also want to Separate the Hair from the Body (so you can decimate the body more aggressively than the hair): select the hair faces (hover mouse over hair and press `L` for *Select Linked*, or paint with `C`), then go to the Top-Left Viewport menu: `Mesh` -> `Separate` -> `Selection` (shortcut: press `P` -> `Selection`). Switch back to `Object Mode` (`Tab`)—you will now see two separate objects in the Outliner.

2. Simplify Body with `Decimate`:
   * In `Object Mode`, click the body object.
   * Go to Bottom-Right Properties Editor -> Blue Wrench icon (*Modifiers*) -> `Add Modifier` -> `Generate` -> `Decimate`.
   * Keep `Collapse` selected, check `Symmetry` (`X`), and drag `Ratio` to `0.35`–`0.50`.
   * Click the small `v` arrow next to the camera icon at the top-right of the Decimate box -> `Apply`.
   * Right-Click the body in the 3D Viewport -> `Shade Flat`.

3. Join New Face + Body Together:
   * Unhide your new `Plane` face in the Outliner, select it in `Object Mode`, go to Blue Wrench (*Modifiers*), click `v` -> `Apply` on the `Mirror` modifier.
   * Select your new Face, then `Shift + Left-Click` the Body (and Hair if separated) -> Top-Left menu `Object` -> `Join` (shortcut `Ctrl + J`).
   * Enter `Edit Mode` (`Tab`), turn Snapping Magnet OFF, select neighboring border vertices (`1`) around the jaw/hairline seam in groups of 3 or 4, and press `F` to stitch the gap closed.

---

#### Step 4: Crisp Texture (`Project from View`)

1. Switch to Material Preview mode so textures are visible: click the 3rd sphere icon at the top-right corner of the 3D Viewport.

2. Go to Bottom-Right Properties Editor -> Red Checkered Sphere icon (*Material*):
   * Select the character's material (or click `New`). If you want `front_aligned.png` directly: click the Yellow Dot next to `Base Color` -> `Image Texture` -> `Open` -> pick `front_aligned.png`. Set `Roughness` to `1.0`.

3. Press `Numpad 1` (*Front Orthographic*), enter `Edit Mode` (`Tab`), select all your new front face polygons (`3` Face Select, X-Ray OFF), then top menu `UV` -> `Project from View` (shortcut `U` -> `Project from View`).

4. Click the `UV Editing` workspace tab at the very top bar of Blender. On the left 2D image pane, press `A` to select the projected face UVs, then `S` (Scale) and `G` (Move) until the wireframe sits right over her face in `front_aligned.png`.

---

#### Step 5: Critical `.fbx` Export Settings for Tripo Auto-Rig

1. Click back to `Layout` at the very top bar, switch to `Object Mode`, and click ONLY your finished character mesh (do not select the Reference Image, Camera, or Light).

2. Top-left main menu: `File` -> `Export` -> `FBX (.fbx)`.

3. On the right-hand settings sidebar of the Export window, change two mandatory settings:
   * Check `Limit to: Selected Objects` (prevents exporting the Reference Image plane, Camera, or Lights into Tripo).
   * Change `Path Mode` from `Auto` to `Copy`, and click the tiny Box/File icon immediately to the right of `Copy` (*Embed Textures*) so it turns blue (embeds your PNG texture inside the binary `.fbx` so `uploadFile()` sends the texture to Tripo).

4. Save over `out-XX-.../mesh/mesh_lowpoly.fbx` (or save as `custom_faceted.fbx` and set `pthCustomMesh=Path("custom_faceted.fbx")` in `1-2d-to-mesh.py`), then run the script to rig and animate!
