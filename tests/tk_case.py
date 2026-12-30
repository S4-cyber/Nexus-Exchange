"""Lifetime boundary between native-widget tests and worker-thread tests."""
import gc
import unittest


class NativeTkCase(unittest.TestCase):
    """Collect discarded widget graphs on the thread that created their Tcl interpreters."""

    @classmethod
    def tearDownClass(cls):
        # Individual tests already destroy their roots. Their own bound
        # callbacks and mock arguments can still form Python reference cycles.
        # At class exit unittest has released the completed cases, so these
        # objects can be finalized here before a later worker triggers GC.
        gc.collect()
        super().tearDownClass()
