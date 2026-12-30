"""Renders the idle animation in mao.blend into assets/iris_idle.

Run it again after changing the model:   blender -b mao.blend --python render_idle.py
The blend file is not saved.
"""
import math
import os

import bpy
from mathutils import Vector

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "iris_idle")
FRAMES = range(0, 96, 2)  # the Idle action is 96 frames at 24 fps and loops
HEIGHT = 360

scene = bpy.context.scene
meshes = [bpy.data.objects["Mesh_0"], bpy.data.objects["Eyelids"]]
for obj in bpy.data.objects:
    if obj.type == "MESH":
        obj.hide_render = obj not in meshes

# the flat renderer shows each material's active texture, so make that the colour one
for obj in meshes:
    for slot in obj.material_slots:
        for node in slot.material.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED" and node.inputs["Base Color"].is_linked:
                slot.material.node_tree.nodes.active = node.inputs["Base Color"].links[0].from_node

# one fixed front camera that fits her in every frame
low, high = Vector((1e9,) * 3), Vector((-1e9,) * 3)
for frame in FRAMES[::4]:
    scene.frame_set(frame)
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in meshes:
        evaluated = obj.evaluated_get(graph)
        for vertex in evaluated.to_mesh().vertices:
            point = evaluated.matrix_world @ vertex.co
            for i in range(3):
                low[i], high[i] = min(low[i], point[i]), max(high[i], point[i])
        evaluated.to_mesh_clear()
width, height = (high.x - low.x) * 1.06, (high.z - low.z) * 1.03
lens = bpy.data.cameras.new("iris_cam")
lens.type, lens.ortho_scale = "ORTHO", max(width, height)
camera = bpy.data.objects.new("iris_cam", lens)
scene.collection.objects.link(camera)
camera.location = ((low.x + high.x) / 2, low.y - 5, (low.z + high.z) / 2)
camera.rotation_euler = (math.radians(90), 0, 0)
scene.camera = camera

render = scene.render
render.engine = "BLENDER_WORKBENCH"
render.film_transparent = True
render.resolution_x = int(HEIGHT * width / height / 2) * 2
render.resolution_y, render.resolution_percentage = HEIGHT, 100
render.image_settings.file_format = "PNG"
render.image_settings.color_mode = "RGBA"
scene.display.shading.light = "FLAT"
scene.display.shading.color_type = "TEXTURE"
scene.view_settings.view_transform = "Standard"

os.makedirs(OUT, exist_ok=True)
for number, frame in enumerate(FRAMES):
    scene.frame_set(frame)
    render.filepath = os.path.join(OUT, f"{number:03d}.png")
    bpy.ops.render.render(write_still=True)
