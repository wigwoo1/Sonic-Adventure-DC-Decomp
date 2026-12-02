"""Draw the authored catalog hierarchy through the Windows preview queue."""

from contextlib import ExitStack, contextmanager
import ctypes as C

from host_catalog_hierarchy import HierarchyTrack, MOTION_FRAMES
from native_gpu_test_support import F, I, P, Q, S, U
from native_packet_test_support import bind
from verify_native_character_tree import Node
from verify_native_model_preflight import Material, Mesh, Model, Span, Vec
from verify_native_motion_data import Entry
from verify_native_ninja_global import Control
from verify_native_paced_presentation import TriangleQueue


SCENE_FOCAL_LENGTH = 26.0
UNLIT_MIP_TEXTURE = 0x02200400  # Unlit texels with the SDK's 1.0 mip bias.


class Region(C.Structure):
    _fields_ = [('base', P), ('bytes', S), ('element', S), ('kind', I)]


class LightAttributes(C.Structure):
    _fields_ = [('source', I), ('ambient', F), ('diffuse', F), ('specular', F),
                ('near', F), ('far', F), ('callback', P), ('inner', I), ('outer', I), ('argb', F * 4)]


class Light(C.Structure):
    _fields_ = [('matrix', F * 16), ('position', Vec), ('direction', Vec),
                ('stat', I), ('reserved', I), ('calculated', F * 50), ('attributes', LightAttributes)]


class CatalogActionPreview:
    def __init__(self, frames):
        self.overlay = TriangleQueue(frames)
        self.release = self.overlay.release
        self.live_frames = self.overlay.live_frames
        vertices = (Vec * 3)(Vec(-0.5, -0.2, 2), Vec(0.5, -0.2, 2), Vec(0, 0.6, 2))
        indices = (C.c_int16 * 3)(0, 1, 2)
        uv = (C.c_int16 * 6)(0, 256, 256, 256, 128, 0)
        mesh = Mesh(0, 1, indices, None, None, None, C.addressof(uv))
        material = Material(0xffffffff, 0, 1, 0xc0000000, UNLIT_MIP_TEXTURE)
        model = Model(vertices, None, 3, C.pointer(mesh), C.pointer(material), 1, 1, Vec(0, 0, 2), 2)
        self.storage = (model, mesh, vertices, indices, material, uv)
        root = Node(0, C.addressof(model), (F * 3)(0, 0, 0), (I * 3)(0, 0, 0),
                    (F * 3)(1, 1, 1), None, None)
        self.track = HierarchyTrack(C.addressof(root))
        owner_callback = C.CFUNCTYPE(I, U, C.POINTER(Entry))
        entries = [Entry(None, C.addressof(asset), C.sizeof(asset), 0, 0, kind, 0, width)
                   for asset, kind, width in zip(self.storage, (2, 3, 0, 0, 0, 0),
                                                (C.sizeof(Model), C.sizeof(Mesh), 1, 1, 1, 1))]

        @owner_callback
        def owner_get(index, out):
            out[0] = entries[index]
            return 0

        self.regions = (Region * len(entries))()
        self.region_count = S()
        read = bind(frames, 'jp_simple_model_catalog_read', I, owner_callback, U, P, S, P)
        code = read(owner_get, len(entries), self.regions, len(entries), C.byref(self.region_count))
        if code:
            raise RuntimeError(f'Could not build the authored scene catalog ({code})')
        self.spans = (Span * 1)()
        self.matrix = (F * 16)(*[float(i % 5 == 0) for i in range(16)])
        self.light = Light()
        self.light.matrix[:] = self.matrix
        self.light.direction = Vec(0, -1, 0)
        self.light.attributes.ambient = 0.7
        self.light.attributes.diffuse = 0.3
        self.sample = 0.0
        self.rectangles = ()
        self.error = None
        action = bind(frames, 'njSimpleAction', None, P, F)
        set_matrix = bind(frames, 'njSetMatrix', None, P, P)
        scope_status = bind(frames, 'jp_simple_model_scope_status', I)
        selected_texture = U.in_dll(frames, '_nj_current_texture')
        callback = C.CFUNCTYPE(I, P)

        @callback
        def emit(_):
            try:
                if self.overlay.context(0, (U * 4)(0x8000000a, 0xe0800000, 0x20800000, 0)):
                    raise RuntimeError('Could not set the catalog scene draw state.')
                # Replacing the context clears its texture word. Make the SDK
                # reload that word even when the next material uses the same ID.
                selected_texture.value = 0xffffffff
                set_matrix(None, self.matrix)
                action(C.byref(self.track.action), self.sample)
                if scope_status() == 0:
                    self.overlay.record_rectangles(self.rectangles)
                return 0
            except (OSError, ValueError, RuntimeError) as error:
                self.error = error
                return 100

        self.emit = emit
        self.retain = bind(frames, 'jp_simple_model_catalog_capture', I, P, S, P, S, callback, P, P)

    def capture(self, step, offset=None, rectangles=()):
        self.sample = step % MOTION_FRAMES
        self.matrix[12] = (offset or 0) * 2 / SCENE_FOCAL_LENGTH
        self.rectangles = rectangles
        self.error = None
        frame = Q()
        result = self.retain(self.regions, self.region_count, self.spans, len(self.spans),
                             self.emit, None, C.byref(frame))
        if result:
            raise self.error or RuntimeError(f'Could not retain the catalog scene ({result})')
        return frame.value


@contextmanager
def catalog_action_scene(frames):
    scene = CatalogActionPreview(frames)
    stack = C.create_string_buffer(64 + 8 * 64)
    with ExitStack() as cleanup:
        previous_matrix = (F * 16)()
        bind(frames, 'njGetMatrix', None, P)(C.byref(previous_matrix))
        cleanup.callback(bind(frames, 'njSetMatrix', None, P, P), None, C.byref(previous_matrix))
        for name, ctype in (('_nj_base_matrix_ptr_', P), ('_nj_current_matrix_ptr_', P),
                            ('_stack_size_', I), ('_max_stack_size_', I), ('_nj_matrix_flag_', I)):
            field = ctype.in_dll(frames, name)
            cleanup.callback(setattr, field, 'value', field.value)
        bind(frames, 'njInitMatrix', None, P, I, I)((C.addressof(stack) + 63) & ~63, 8, 0)
        for name, value in (('_nj_near_clip_', 1.0), ('_nj_far_clip_', 1000.0),
                            ('port_draw_aspect', 1.0), ('_nj_scr_aspect_y_', -1.0)):
            field = F.in_dll(frames, name)
            cleanup.callback(setattr, field, 'value', field.value)
            field.value = value
        for name, values in (('_nj_screen_', (SCENE_FOCAL_LENGTH, 64, 64, 25, 32)),
                             ('_nj_2d_clip_', (0, 0, 64, 64)),
                             ('_nj_constant_material_', (1, 0.62, 0.34, 0.92)),
                             ('_nj_view_matrix_', tuple(scene.matrix))):
            array = (F * len(values)).in_dll(frames, name)
            cleanup.callback(array.__setitem__, slice(None), tuple(array))
            array[:] = values
        control = U.in_dll(frames, '_nj_control_3d_flag_')
        cleanup.callback(setattr, control, 'value', control.value)
        control.value = 0x110
        lights = Control.in_dll(frames, '_nj_light_control_').lights
        cleanup.callback(lights.__setitem__, 0, lights[0])
        lights[0] = C.addressof(scene.light)
        code = bind(frames, 'jp_simple_calc_initialize', I, U, S)(8, 320)
        if code:
            raise RuntimeError(f'Could not initialize the catalog projection scratch ({code})')
        try:
            yield scene
        finally:
            code = bind(frames, 'jp_simple_calc_shutdown', I)()
            if code:
                raise RuntimeError(f'Could not retire the catalog projection scratch ({code})')
