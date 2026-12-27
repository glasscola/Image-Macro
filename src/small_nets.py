"""Runs the small networks in models/ with the OpenCV that is in the program.

A network of OpenCV 5.0 that has seen a small picture ends the whole program
when a larger one follows (12-24, found with words_read.onnx). So a network
here only ever sees one size: each size has its own, and a few are kept.
"""
import os
import sys
import threading
from collections import OrderedDict

import cv2
import numpy as np

KEPT = 6
ONCE = 'cutout.onnx'        # needs some 300 MB while it is loaded: only the last size of it is kept
_nets, _lock = OrderedDict(), threading.Lock()


def path(name):
    here = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, 'models', name)


def usable(name):
    return os.path.exists(path(name))


def run(name, data):
    """The network's answer to `data` (1 x C x H x W floats). OSError when the
    file is missing, cv2.error when it cannot be used."""
    data = np.ascontiguousarray(data, np.float32)
    key = (name, data.shape)
    with _lock:
        net = _nets.get(key)
        if net is None:
            if name == ONCE:
                for old in [k for k in _nets if k[0] == ONCE]:
                    del _nets[old]
            with open(path(name), 'rb') as f:       # OpenCV itself does not open a path with Korean letters
                net = _nets[key] = cv2.dnn.readNetFromONNX(np.frombuffer(f.read(), np.uint8))
            while len(_nets) > KEPT:
                _nets.popitem(last=False)
        _nets.move_to_end(key)
        net.setInput(data)
        return np.array(net.forward())


def forget():
    """The memory back, when the page that needed them is closed. One at work
    is left alone: the window never waits for it."""
    if _lock.acquire(blocking=False):
        try:
            _nets.clear()
        finally:
            _lock.release()
