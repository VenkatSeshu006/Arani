"""Compatibility import. New code uses tools.external.scout."""
import sys
from tools.external import scout

sys.modules[__name__] = scout
