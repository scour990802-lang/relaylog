"""Start RelayLog with a temporary demo database; never touches work data."""
import json
import tempfile
import webbrowser
from pathlib import Path
from relaylog import _serve, append_many

def ready(url):
    print(f"Demo: {url} (Ctrl+C to quit)", flush=True)
    try:
        webbrowser.open(url)
    except webbrowser.Error:
        pass

def main():
    source = Path(__file__).parent / "examples" / "demo.ndjson"
    with tempfile.TemporaryDirectory(prefix="relaylog-demo-") as folder:
        db = Path(folder) / "demo.sqlite"
        with source.open(encoding="utf-8") as f:
            append_many(db, (json.loads(line) for line in f if line.strip()))
        try:
            _serve(db, 0, ready)
        except KeyboardInterrupt:
            pass

if __name__ == "__main__":
    main()
