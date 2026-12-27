"""Python's own clearing-up, on the window's thread only (12-27).

By itself Python clears up in whichever thread happens to make the next object.
A picture or a variable of the window that is cleared up in a searching thread
has to ask the window's thread, and waits for it: with that thread waiting for
the same lock both would stand still. So the clearing-up is switched off there
and done from the program's own regular turn (App.poll)."""
import gc
import time

ENOUGH = 2000               # new objects before the young ones are looked through, as Python itself has it
FULL_EVERY = 20.            # seconds at least between two looks through everything


class Tidy:
    def __init__(self):
        self.turns, self.full = 0, time.monotonic()
        gc.disable()

    def turn(self):
        """Cheap when there is nothing to do; asked 33 times a second."""
        if gc.get_count()[0] < ENOUGH:
            return
        self.turns += 1
        if self.turns >= 100 and time.monotonic() - self.full >= FULL_EVERY:
            self.turns = 0
            gc.collect()
            self.full = time.monotonic()
        else:
            gc.collect(1 if self.turns % 10 == 0 else 0)

    def end(self):
        gc.enable()
