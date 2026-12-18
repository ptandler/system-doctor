import json
import sys
import time

from . import VERSION
from .checks import CHECKS, run_check
from .protocol import native_result_from_legacy, utc_now


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help"}:
        print("Usage: python3 -m systemdoctor.check <check-id>", file=sys.stderr)
        return 2
    check_id = argv[0]
    if check_id not in CHECKS:
        print(f"Unknown check: {check_id}", file=sys.stderr)
        return 2
    started = utc_now()
    t0 = time.monotonic()
    legacy = run_check(check_id)
    duration_ms = int((time.monotonic() - t0) * 1000)
    native = native_result_from_legacy(legacy, started_at=started, finished_at=utc_now(), duration_ms=duration_ms)
    native["check"]["version"] = VERSION
    json.dump(native, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
