"""Hardware-enabled 0.7.1 test build. Keep the production instance lock."""
from main import main

if __name__ == "__main__":
    raise SystemExit(main(switch_demo=True))
