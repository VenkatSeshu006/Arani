import os, sys, traceback

os.environ["ARANI_NO_MEMORY"] = "1"
from core.gateway import AraniGatewayHub

try:
    print(AraniGatewayHub().handle_request(sys.argv[1], mode="agent"))
except Exception:
    traceback.print_exc()
