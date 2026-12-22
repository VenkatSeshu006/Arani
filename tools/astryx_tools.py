"""Compatibility import. New code uses tools.external.astryx."""
import sys
from tools.external import astryx

sys.modules[__name__] = astryx
