"""Read preview actions using logical buttons from the Windows input provider."""

from dataclasses import dataclass
import json


PAD_A, PAD_START, PAD_LEFT, PAD_RIGHT = 4, 8, 64, 128
BUTTONS = {
    'a': PAD_A, 'b': 2, 'x': 1024, 'y': 512, 'start': PAD_START,
    'dpad_up': 16, 'dpad_down': 32, 'dpad_left': PAD_LEFT, 'dpad_right': PAD_RIGHT,
    'left_shoulder_or_trigger': 1 << 17, 'right_shoulder_or_trigger': 1 << 16,
}
DEFAULT_BINDINGS = dict(reset='a', vmu='start', left='dpad_left', right='dpad_right')


@dataclass(frozen=True)
class InputMap:
    reset: int = PAD_A
    vmu: int = PAD_START
    left: int = PAD_LEFT
    right: int = PAD_RIGHT
    dead_zone: int = 16
    invert_axis: bool = False

    @classmethod
    def read(cls, path):
        with path.open('rb') as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            raise ValueError('The preview input map exceeds 4 KiB.')
        data = json.loads(raw.decode('utf-8-sig'))
        if (not isinstance(data, dict) or data.keys() - {'version', 'bindings', 'dead_zone', 'invert_axis'}
                or type(data.get('version')) is not int or data['version'] != 1):
            raise ValueError('Expected a version 1 preview input map.')
        bindings = data.get('bindings', {})
        if not isinstance(bindings, dict) or bindings.keys() - DEFAULT_BINDINGS.keys():
            raise ValueError('Preview bindings may specify reset, vmu, left and right.')
        mapped = DEFAULT_BINDINGS | bindings
        for action, button in mapped.items():
            if not isinstance(button, str) or button not in BUTTONS:
                raise ValueError(f'Unknown preview button for {action}. Choose from {", ".join(BUTTONS)}.')
        if len(set(mapped.values())) != len(mapped):
            raise ValueError('Use a different preview button for each action.')
        dead_zone = data.get('dead_zone', 16)
        invert_axis = data.get('invert_axis', False)
        if type(dead_zone) is not int or not 0 <= dead_zone <= 127 or type(invert_axis) is not bool:
            raise ValueError('Use a dead_zone integer from 0 to 127 and an invert_axis boolean.')
        return cls(**{action: BUTTONS[button] for action, button in mapped.items()},
                   dead_zone=dead_zone, invert_axis=invert_axis)

    def horizontal(self, pad):
        directions = pad.on & (self.left | self.right)
        if directions:
            return 127 * (int(bool(directions & self.right)) - int(bool(directions & self.left)))
        if abs(pad.x1) <= self.dead_zone:
            return 0
        return -pad.x1 if self.invert_axis else pad.x1
