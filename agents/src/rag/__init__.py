import os

# ONNX Runtime reports usage to Microsoft unless this is set before it loads. Our questions and
# hosts are nobody else's business. The containers have no internet access either.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
