"""Export side-by-side B2 views and sections for two placed CAD parts."""

import argparse
import json
from pathlib import Path

import cadquery as cq
import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
from OCP.TopoDS import TopoDS
from PIL import Image, ImageDraw

from b2_confirm import plan_revision
from b2_faces import load_scene

COLORS = {"keep": (74, 133, 196), "simplify": (137, 97, 198),
          "omit": (213, 72, 72), "contact": (22, 133, 123),
          "unclassified": (158, 172, 191)}
SIZE = 520
VIEWS = {
    "front": ((1, 0, 0), (0, 0, 1)),
    "top": ((1, 0, 0), (0, 1, 0)),
    "iso": ((1, -1, 0), (-1, -1, 2)),
}


def unit(vector):
    vector = np.asarray(vector, dtype=float)
    if vector.shape != (3,) or not np.isfinite(vector).all() or np.linalg.norm(vector) < 1e-12:
        raise ValueError("Expected a finite nonzero 3D direction.")
    return vector / np.linalg.norm(vector)


def datum_frame(description):
    origin = np.asarray(description["origin_mm"], dtype=float)
    if origin.shape != (3,) or not np.isfinite(origin).all():
        raise ValueError("Expected a finite 3D datum origin.")
    z = unit(description["z_direction"])
    x = np.asarray(description["x_direction"], dtype=float)
    if x.shape != (3,):
        raise ValueError("Expected a 3D X direction.")
    x = unit(x - np.dot(x, z) * z)
    return origin, np.column_stack((x, np.cross(z, x), z))


def read_decisions(path, part, digest, count):
    if path is None:
        return {}, None
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if "parts" in data:
        data = data["parts"][part]
    plan = data["plan"]
    if (plan["part_id"] != part or plan["manifest_sha256"] != digest
            or plan_revision(plan) != data["proposal_revision"]):
        raise ValueError("Color plan does not match this placement, geometry, or revision.")
    decisions = {}
    for row in plan["faces"]:
        placement, index = row["face"]
        decision = row["decision"]
        if (placement != part or type(index) is not int or not 1 <= index <= count
                or decision not in ("keep", "simplify", "omit") or index in decisions):
            raise ValueError("Invalid face decision in color plan.")
        decisions[index] = decision
    for contact in plan["contacts"]:
        if contact["decision"] == "accepted":
            for ref in contact["faces"]:
                if ref[0] == part and ref != contact.get("adjust_face"):
                    if ref[1] not in decisions:
                        raise ValueError("Contact face is missing from the color plan.")
                    decisions[ref[1]] = "contact"
    return decisions, data["proposal_revision"]


def meshes(face_map):
    result = []
    for index in range(1, face_map.Extent() + 1):
        face = cq.Shape.cast(TopoDS.Face_s(face_map.FindKey(index)))
        points, triangles = face.tessellate(0.08, 0.15)
        if triangles:
            result.append((index, np.asarray([point.toTuple() for point in points]),
                           np.asarray(triangles)))
    if not result:
        raise ValueError("Placement has no tessellatable faces.")
    return result


def transform(mesh, frame):
    origin, axes = frame
    return [(index, (vertices - origin) @ axes, triangles)
            for index, vertices, triangles in mesh]


def projectors(left, right):
    points = np.concatenate([vertices for mesh in (left, right) for _, vertices, _ in mesh])
    center = (points.min(axis=0) + points.max(axis=0)) / 2
    span = max(np.ptp(points, axis=0).max(), 1e-9)
    return center, (SIZE - 80) / (span * np.sqrt(3))


def viewport(points, center, scale, horizontal, vertical):
    h, v = unit(horizontal), unit(vertical)
    projected = (points - center) @ np.column_stack((h, v, np.cross(h, v)))
    projected[:, 0] = projected[:, 0] * scale + SIZE / 2
    projected[:, 1] = SIZE / 2 - projected[:, 1] * scale
    return projected


def render_mesh(mesh, decisions, center, scale, view):
    pixels = np.full((SIZE, SIZE, 3), (249, 250, 252), dtype=np.uint8)
    depth = np.full((SIZE, SIZE), -np.inf)
    owners = np.zeros((SIZE, SIZE), dtype=np.int32)
    for index, vertices, triangles in mesh:
        projected = viewport(vertices, center, scale, *view)
        color = np.array(COLORS[decisions.get(index, "unclassified")])
        for indices in triangles:
            a, b, c = projected[indices]
            lower = np.maximum(np.floor(np.min((a, b, c), axis=0)[:2]).astype(int), 0)
            upper = np.minimum(np.ceil(np.max((a, b, c), axis=0)[:2]).astype(int), SIZE - 1)
            x0, y0 = lower
            x1, y1 = upper + 1
            if x0 >= x1 or y0 >= y1:
                continue
            ab, ac = b - a, c - a
            det = ab[0] * ac[1] - ab[1] * ac[0]
            if abs(det) < 1e-9:
                continue
            y, x = np.ogrid[y0:y1, x0:x1]
            u = ((x - a[0]) * ac[1] - (y - a[1]) * ac[0]) / det
            v = (ab[0] * (y - a[1]) - ab[1] * (x - a[0])) / det
            z = a[2] + u * ab[2] + v * ac[2]
            depth_slice = depth[y0:y1, x0:x1]
            mask = (u >= 0) & (v >= 0) & (u + v <= 1) & (z > depth_slice)
            depth_slice[mask] = z[mask]
            owners[y0:y1, x0:x1][mask] = index
            normal = np.cross(vertices[indices[1]] - vertices[indices[0]],
                              vertices[indices[2]] - vertices[indices[0]])
            norm = np.linalg.norm(normal)
            lighting = 0.8 + 0.2 * abs(np.dot(normal / norm, (0.36, 0.48, 0.8))) if norm else 0.8
            pixels[y0:y1, x0:x1][mask] = color * lighting
    image = Image.fromarray(pixels)
    draw = ImageDraw.Draw(image)
    for index in np.unique(owners):
        if not index:
            continue
        y, x = np.where(owners == index)
        if len(x) >= 110:
            middle = np.argmin((x - np.median(x)) ** 2 + (y - np.median(y)) ** 2)
            draw.text((x[middle], y[middle]), str(index), fill="white",
                      stroke_width=2, stroke_fill="#25334b", anchor="mm")
    return image


def render_section(face_map, frame, offset, decisions, center, scale):
    image = Image.new("RGB", (SIZE, SIZE), "#f9fafc")
    draw = ImageDraw.Draw(image)
    origin, axes = frame
    plane = gp_Pln(gp_Pnt(*(origin + offset * axes[:, 1])), gp_Dir(*axes[:, 1]))
    segments = 0
    for index in range(1, face_map.Extent() + 1):
        section = BRepAlgoAPI_Section(face_map.FindKey(index), plane, False)
        section.Build()
        if not section.IsDone():
            raise RuntimeError(f"Section failed for face {index}.")
        for edge in cq.Shape.cast(section.Shape()).Edges():
            coords = np.array([point.toTuple() for point in edge.positions(np.linspace(0, 1, 48))])
            projected = viewport((coords - origin) @ axes, center, scale, *VIEWS["front"])
            points = [(x, y) for x, y, _ in projected]
            draw.line(points, fill=COLORS[decisions.get(index, "unclassified")], width=3)
            draw.text(points[len(points) // 2], str(index), fill="#25334b", anchor="ms")
            segments += 1
    if not segments:
        draw.text((SIZE / 2, SIZE / 2), "No section at this datum offset", fill="#25334b", anchor="mm")
    return image, segments


def save_pair(path, left, right, title, labels):
    canvas = Image.new("RGB", (2 * SIZE, SIZE + 78), "white")
    draw = ImageDraw.Draw(canvas)
    draw.text((12, 8), title, fill="#25334b")
    for index, (image, label) in enumerate(zip((left, right), labels)):
        draw.text((index * SIZE + 12, 29), label, fill="#25334b")
        canvas.paste(image, (index * SIZE, 49))
    for index, (label, color) in enumerate(COLORS.items()):
        x = 12 + 130 * index
        draw.rectangle((x, SIZE + 57, x + 12, SIZE + 69), fill=color)
        draw.text((x + 18, SIZE + 56), label, fill="#25334b")
    canvas.save(path)


def compare(bundle, reference, target, output, *, alignment=None, reference_plan=None, target_plan=None,
            sections=()):
    if reference == target:
        raise ValueError("Select two different placements.")
    if sections and alignment is None:
        raise ValueError("Section offsets require explicit reference and target datums.")
    digest, parts, nodes = load_scene(bundle)
    names = {node["id"]: node["name"] for node in nodes}
    ids = (reference, target)
    if any(part not in parts for part in ids):
        raise ValueError("Unknown placement.")
    faces = [parts[part][1] for part in ids]
    plans = [read_decisions(path, part, digest, face_map.Extent())
             for path, part, face_map in zip((reference_plan, target_plan), ids, faces)]
    decisions, revisions = zip(*plans)
    labels = [f"{role}: {names[part]} [{part}]" for role, part in zip(("Reference", "Target"), ids)]
    source_meshes = [meshes(face_map) for face_map in faces]
    frames = [datum_frame(alignment[key]) for key in ("reference", "target")] if alignment else None
    section_evidence = []
    images = []
    output.mkdir(parents=True)
    modes = [("assembly", source_meshes)]
    if frames:
        modes.append(("aligned", [transform(mesh, frame) for mesh, frame in zip(source_meshes, frames)]))
    for name, pair in modes:
        center, scale = projectors(*pair)
        for view, axes in VIEWS.items():
            path = output / f"{name}-{view}.png"
            rendered = [render_mesh(mesh, colors, center, scale, axes)
                        for mesh, colors in zip(pair, decisions)]
            save_pair(path, *rendered, f"{name} / {view} (common scale)", labels)
            images.append(path.name)
    if frames:
        for number, offset in enumerate(sections, 1):
            path = output / f"aligned-section-{number:02}.png"
            rendered = [render_section(face_map, frame, offset, colors, center, scale)
                        for face_map, frame, colors in zip(faces, frames, decisions)]
            save_pair(path, rendered[0][0], rendered[1][0],
                      f"Aligned section / local Y = {offset:g} mm (common scale)", labels)
            images.append(path.name)
            section_evidence.append(dict(image=path.name, y_mm=offset,
                                         edge_counts=[item[1] for item in rendered]))
    report = dict(manifest_sha256=digest, placements=list(ids), alignment=alignment,
                  plan_paths=[str(path.resolve()) if path else None for path in (reference_plan, target_plan)],
                  plan_revisions=list(revisions), images=images, sections=section_evidence)
    (output / "comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("reference")
    parser.add_argument("target")
    parser.add_argument("output", type=Path)
    parser.add_argument("--alignment", type=Path)
    parser.add_argument("--reference-plan", type=Path)
    parser.add_argument("--target-plan", type=Path)
    parser.add_argument("--section-y-mm", type=float, action="append", default=[])
    args = parser.parse_args()
    try:
        if not all(np.isfinite(args.section_y_mm)):
            raise ValueError("Section offsets must be finite.")
        alignment = json.loads(args.alignment.read_text(encoding="utf-8-sig")) if args.alignment else None
        compare(args.bundle, args.reference, args.target, args.output, alignment=alignment,
                reference_plan=args.reference_plan, target_plan=args.target_plan, sections=args.section_y_mm)
        print((args.output / "comparison.json").resolve())
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        parser.exit(1, f"B2 comparison failed: {error}\n")


if __name__ == "__main__":
    main()
