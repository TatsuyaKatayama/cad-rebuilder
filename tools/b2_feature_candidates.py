"""List measured inward cylindrical face candidates for B2 feature inspection."""

import argparse
import json
from pathlib import Path

from b2_faces import load_scene
from b2_sets import surface_reference


def hole_candidates(bundle, part):
    _, parts, _ = load_scene(bundle)
    if part not in parts:
        raise ValueError(f"Unknown placement {part!r}.")
    rows = (surface_reference([part, index], parts)
            for index in range(1, parts[part][1].Extent() + 1))
    return [row for row in rows
            if row["surface_type"] == "cylindrical" and row["normal_sense"] == "inward"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("part")
    args = parser.parse_args()
    print(json.dumps(hole_candidates(args.bundle, args.part), indent=2))


if __name__ == "__main__":
    main()
