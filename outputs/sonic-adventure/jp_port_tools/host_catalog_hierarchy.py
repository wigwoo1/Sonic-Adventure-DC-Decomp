"""Authored two-node motion used by the Windows catalog preview."""

import ctypes as C

from native_gpu_test_support import F, I, P, U
from verify_native_action_poses import Action, Motion
from verify_native_character_tree import Node


POSITION_KEYS = ((0, -0.125), (15, 0.375), (36, -0.25), (63, 0.5), (78, 0.125), (95, -0.125))
ROOT_ANGLES = ((0, 0), (24, 4096), (57, -4096), (95, 0))
CHILD_ANGLES = ((0, 0), (19, -6144), (70, 6144), (95, 0))
CHILD_POSITIONS = ((0, 1.125), (18, 1.375), (53, 1.0), (95, 1.125))
MOTION_FRAMES = 96


class PositionKey(C.Structure):
    _fields_ = [('tick', U), ('position', F * 3)]


class AngleKey(C.Structure):
    _fields_ = [('tick', U), ('angles', I * 3)]


class ActionData(C.Structure):
    _fields_ = [('keys', P * 2), ('counts', U * 2)]


class HierarchyTrack:
    def __init__(self, source):
        self.root = Node.from_buffer_copy(Node.from_address(source))
        self.child = Node(0, self.root.model, (F * 3)(1.125, 0.125, 0), (I * 3)(0, 0, 0),
                          (F * 3)(1, 1, 1), None, None)
        self.root.child = C.addressof(self.child)
        self.root.sibling = None
        self.original_nodes = bytes(self.root), bytes(self.child)
        self.keys = []
        self.data = (ActionData * 2)()
        for index, position, y, angle in (
                (0, POSITION_KEYS, 0, ROOT_ANGLES), (1, CHILD_POSITIONS, 0.125, CHILD_ANGLES)):
            positions = (PositionKey * len(position))(*[
                PositionKey(tick, (F * 3)(x, y, 0)) for tick, x in position])
            angles = (AngleKey * len(angle))(*[
                AngleKey(tick, (I * 3)(0, 0, z)) for tick, z in angle])
            self.keys.extend((positions, angles))
            self.data[index] = ActionData((P * 2)(C.addressof(positions), C.addressof(angles)),
                                          (U * 2)(len(positions), len(angles)))
        self.motion = Motion(C.addressof(self.data), MOTION_FRAMES, 3, 2)
        self.action = Action(C.addressof(self.root), C.addressof(self.motion))

    def nodes_unchanged(self):
        return (bytes(self.root), bytes(self.child)) == self.original_nodes
