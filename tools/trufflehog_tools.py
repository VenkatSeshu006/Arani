"""Compatibility import. New code uses tools.external.trufflehog."""
import sys
from tools.external import trufflehog

sys.modules[__name__] = trufflehog
