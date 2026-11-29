"""python -m july [cli|telegram|voice]"""
import sys


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "cli").lower()
    if mode == "cli":
        from .interfaces.cli import run
    elif mode == "telegram":
        from .interfaces.telegram_bot import run
    elif mode == "voice":
        from .interfaces.voice import run
    elif mode in ("web", "hud"):
        from .interfaces.web import run
    else:
        raise SystemExit("usage: python -m july [web|cli|telegram|voice]")
    run()


if __name__ == "__main__":
    main()
