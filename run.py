import argparse
import webbrowser
from urllib.error import URLError
from urllib.request import urlopen

from werkzeug.serving import make_server

from booking import create_app


def open_local_app(port):
    url = f"http://127.0.0.1:{port}/"
    try:
        with urlopen(url, timeout=2) as response:
            existing = b"Campus Reserve</title>" in response.read(8192)
    except (URLError, OSError):
        existing = False

    if existing:
        print(f"Campus Reserve is already running at {url}")
        webbrowser.open(url)
        return

    with make_server("127.0.0.1", port, create_app(), threaded=True) as server:
        print(f"Campus Reserve is running at {url}. Press Ctrl+C to stop.", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local campus booking application")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--open-browser", action="store_true", help="Open the local app in the default browser.")
    args = parser.parse_args()
    if args.open_browser:
        open_local_app(args.port)
    else:
        create_app().run(host="127.0.0.1", port=args.port, debug=False)
