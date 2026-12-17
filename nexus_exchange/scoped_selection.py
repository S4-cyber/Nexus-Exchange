"""Read-only preflight around modal local file selectors; never grants authority."""
import re


def select_scoped_inputs(preflight, choose_left, choose_right=None):
    """Return paths only after each dialog preserves the initial contract pin."""
    def checked_pin():
        pin = preflight()
        if type(pin) is not str or re.fullmatch(r"[0-9a-f]{64}", pin) is None:
            raise ValueError("INVALID_SCOPED_PREFLIGHT_PIN")
        return pin

    expected = checked_pin()
    left = choose_left()
    if not left:
        return None
    if checked_pin() != expected:
        raise ValueError("SCOPED_SELECTION_CHANGED")
    right = None
    if choose_right is not None:
        right = choose_right()
        if not right:
            return None
        if checked_pin() != expected:
            raise ValueError("SCOPED_SELECTION_CHANGED")
    return left, right
