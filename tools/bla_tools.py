"""Compatibility import. New code uses tools.external.bla."""
import sys
from tools.external import bla

sys.modules[__name__] = bla
