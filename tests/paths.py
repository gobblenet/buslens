from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = str(FIXTURES / "sample.dbc")
CONFLICT = str(FIXTURES / "conflict.dbc")
SAMPLE_BYTES = (FIXTURES / "sample.dbc").read_bytes()
