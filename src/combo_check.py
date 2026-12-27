"""The editor's checks of an image combination group (moved out of
quick_input_ui, T83): judging logic with no dialog, so the condition page can
use it without importing the dialogs (they import the page: a cycle).
"""
import core
from combo_watch import ComboWatch, _desktop



SCOPE_KEYS = ('roi', 'roi_rel', 'monitor', 'scope_auto', 'window_scope', 'scope_explicit', 'window')


def limited_hold(evaluation):
    """True when a 'hold' comes from a full search stopped by its candidate
    limit (busy screen), which a narrower search area resolves."""
    from gate import code_of
    return any(code_of(r) == 'budget' for r in evaluation['results'].values())


def test_combo_now(project, conditions, capture=None, area=None, match='all', min_count=1):
    """Judge a group once on a fresh screen read, no input (the editor's
    test). Uses a dry Runner so the search is exactly the run's search, in
    the group's own search area (area: a dict with SCOPE_KEYS)."""
    runner = core.Runner(project, lambda *a: None, capture, output=lambda *a: None)
    group = core.step('combo')
    group.update(conditions=conditions, name='시험', match=match, min_count=min_count)
    if area:
        group.update({k: area.get(k) for k in SCOPE_KEYS if k in area})
    watch = ComboWatch(runner, group)
    image = _desktop(runner) if runner.native_capture else runner.capture(None)
    return watch.evaluate(image, 1)
