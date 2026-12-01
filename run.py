import argparse

from booking import create_app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local campus booking application")
    parser.add_argument("--port", type=int, default=5050)
    args = parser.parse_args()
    create_app().run(host="127.0.0.1", port=args.port, debug=False)
