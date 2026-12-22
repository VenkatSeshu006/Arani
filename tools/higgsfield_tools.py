"""Compatibility import. New code uses tools.external.higgsfield."""
import sys
from tools.external import higgsfield

sys.modules[__name__] = higgsfield
