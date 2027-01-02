"""Renders the idle animation in mao.blend into PNG frames. The blend file is not saved.

Standing, into assets/iris_idle:   blender -b mao.blend --python render_idle.py
Sitting, into assets/iris_sit:     blender -b mao.blend --python render_idle.py -- sit

Run both again after changing the model.
"""
import math
import os
import sys

import bpy
from mathutils import Euler, Matrix, Vector

SIT = "sit" in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else False
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "iris_sit" if SIT else "iris_idle")
FRAMES = range(0, 96, 2)  # the Idle action is 96 frames at 24 fps and loops
HEIGHT = 360              # pixel height of the standing frames; sitting ones use the same scale
BEND = (("UpLeg", -85), ("Leg", 80))  # degrees: thighs come forward, shins hang down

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

armature = bpy.data.objects["SmartRigArmature"]
animation = armature.animation_data
action, action_slot = animation.action, getattr(animation, "action_slot", None)


def pose(frame, sit):
    """Puts her in the idle pose of this frame, with her legs bent if she is sitting."""
    animation.action = action
    if action_slot is not None:
        animation.action_slot = action_slot
    scene.frame_set(frame)
    bpy.context.view_layer.update()
    if not sit:
        return
    held = {bone.name: bone.matrix_basis.copy() for bone in armature.pose.bones}
    animation.action = None  # or rendering would put the legs straight again
    for bone in armature.pose.bones:
        bone.matrix_basis = held[bone.name]
    for part, degrees in BEND:
        for side in ("Left", "Right"):
            bpy.context.view_layer.update()
            bone = armature.pose.bones[f"mixamorig:{side}{part}"]
            joint = Matrix.Translation(bone.matrix.to_translation())
            bone.matrix = joint @ Matrix.Rotation(math.radians(degrees), 4, "X") @ joint.inverted() @ bone.matrix
    bpy.context.view_layer.update()


def bounds(turn, sit):
    """The box around her in every frame, as seen by a camera turned this way."""
    low, high = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    into_camera = turn.transposed()
    for frame in FRAMES[::4]:
        pose(frame, sit)
        graph = bpy.context.evaluated_depsgraph_get()
        for obj in meshes:
            evaluated = obj.evaluated_get(graph)
            for vertex in evaluated.to_mesh().vertices:
                point = into_camera @ (evaluated.matrix_world @ vertex.co)
                for i in range(3):
                    low[i], high[i] = min(low[i], point[i]), max(high[i], point[i])
            evaluated.to_mesh_clear()
    return low, high


# one fixed camera that fits her in every frame: from the front, or a little from the side when sitting
front = Euler((math.radians(90), 0, 0))
angle = Euler((math.radians(84), 0, math.radians(28))) if SIT else front
turn = angle.to_matrix()
low, high = bounds(turn, SIT)
width, height = (high.x - low.x) * 1.06, (high.y - low.y) * 1.03
tall = HEIGHT
if SIT:
    standing_low, standing_high = bounds(front.to_matrix(), False)
    tall = int(HEIGHT * height / ((standing_high.y - standing_low.y) * 1.03) / 2) * 2
lens = bpy.data.cameras.new("iris_cam")
lens.type, lens.ortho_scale = "ORTHO", max(width, height)
camera = bpy.data.objects.new("iris_cam", lens)
scene.collection.objects.link(camera)
camera.location = turn @ Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, high.z + 5))
camera.rotation_euler = angle
scene.camera = camera

render = scene.render
render.engine = "BLENDER_WORKBENCH"
render.film_transparent = True
render.resolution_x = int(tall * width / height / 2) * 2
render.resolution_y, render.resolution_percentage = tall, 100
render.image_settings.file_format = "PNG"
render.image_settings.color_mode = "RGBA"
scene.display.shading.light = "FLAT"
scene.display.shading.color_type = "TEXTURE"
scene.view_settings.view_transform = "Standard"

os.makedirs(OUT, exist_ok=True)
for number, frame in enumerate(FRAMES):
    pose(frame, SIT)
    render.filepath = os.path.join(OUT, f"{number:03d}.png")
    bpy.ops.render.render(write_still=True)
print("rendered", len(FRAMES), "frames into", OUT)
