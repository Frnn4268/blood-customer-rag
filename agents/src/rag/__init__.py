import os

# ONNX Runtime reports usage to Microsoft unless this is set before it loads. Our questions and
# hosts are nobody else's business. The containers have no internet access either.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
# LangGraph brings LangSmith, which would send every question to a third party if someone turned it on.
for _name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
    os.environ[_name] = "false"
