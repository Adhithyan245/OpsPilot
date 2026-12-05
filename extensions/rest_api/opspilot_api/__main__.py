"""python -m opspilot_api   (with the repo's src/ and extensions/rest_api importable; see README.md)."""
import logging

from .app import make_server


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("opspilot_api")
    server = make_server()
    host, port = server.server_address[:2]
    log.info("OpsPilot verification API on http://%s:%s (dev cases only; Ctrl+C to stop)", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
