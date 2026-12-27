"""Read-only, local JSON adapter for the optional Rust geometry component."""

import json
from pathlib import Path
import sys

if __package__:
    from . import scope_kernel
else:
    import scope_kernel


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("duplicate keys")
    return obj


def run(payload):
    if (
        not isinstance(payload, dict)
        or not {"points", "regions"} <= payload.keys()
        or payload.keys() - {"points", "regions", "pairs"}
    ):
        raise ValueError("supply points, regions and optional pairs")
    regions = payload["regions"]
    if not isinstance(regions, list) or any(
        not isinstance(r, dict) or set(r) != {"mode", "polygon"} for r in regions
    ):
        raise ValueError("expected mode and polygon")
    return {
        "engine": "rust-wasm-v1",
        "status": scope_kernel.classify(payload["points"], regions),
        "edges": scope_kernel.check_edges(payload.get("pairs", [])),
    }


def main(args):
    try:
        if len(args) != 1:
            raise ValueError("expected a JSON file")
        with Path(args[0]).open("rb") as source:
            raw = source.read(8_388_609)
        if len(raw) > 8_388_608:
            raise ValueError("input exceeds 8 MiB")
        output = run(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
    except (OSError, ValueError, RecursionError):
        print(json.dumps({"error": "invalid_input"}))
        return 2
    except RuntimeError:
        print(json.dumps({"error": "kernel_unavailable"}))
        return 3
    print(json.dumps(output, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
