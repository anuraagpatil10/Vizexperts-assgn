"""Inspect the supplied CAD/photo pairs and produce a local HTML report."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from inspection_report import write_report


PRESENT = "Present"
ABSENT = "Absent"
UNCERTAIN = "Uncertain"
NOT_VISIBLE = "Not visible"
MIN_VISIBLE_PIXELS = 100


@dataclass
class Part:
    stencil: int
    name: str
    box: tuple[int, int, int, int] | None = None
    mask: np.ndarray | None = None


@dataclass
class Result:
    part: Part
    status: str
    reason: str


def resize_mask(mask, radius, *, expand):
    """Grow or shrink a binary mask by a square neighborhood."""
    combine = np.logical_or if expand else np.logical_and
    for axis in (0, 1):
        pads = [(0, 0), (0, 0)]
        pads[axis] = (radius, radius)
        padded = np.pad(mask, pads)
        windows = np.lib.stride_tricks.sliding_window_view(
            padded, radius * 2 + 1, axis=axis
        )
        mask = combine.reduce(windows, axis=-1)
    return mask


def read_parts(folder, size):
    mapping = json.loads((folder / "0000.json").read_text(encoding="utf-8-sig"))
    # TestCase2 has one mapping under its original export filename.
    entries = mapping.get("Mask_00_00.bmp")
    if entries is None and len(mapping) == 1:
        entries = next(iter(mapping.values()))
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{folder.name} has no unambiguous stencil mapping")

    with Image.open(folder / "Mask_00_00.bmp") as image:
        if image.size != size:
            raise ValueError(f"{folder.name} CAD and mask dimensions differ")
        stencils = np.asarray(image.convert("RGB").getchannel("R"))

    ids = [entry["StencilValue"] for entry in entries]
    if len(set(ids)) != len(ids) or any(stencil <= 0 for stencil in ids):
        raise ValueError(f"{folder.name} has duplicate or invalid stencil IDs")
    mask_ids = np.bincount(stencils.ravel(), minlength=256)
    unknown_ids = set(np.flatnonzero(mask_ids)) - set(ids) - {0}
    if unknown_ids:
        raise ValueError(f"{folder.name} has unmapped stencil IDs {sorted(unknown_ids)}")

    parts = []
    for entry in entries:
        stencil = entry["StencilValue"]
        part = Part(stencil, entry["Name"])
        parts.append(part)
        if stencil >= len(mask_ids) or mask_ids[stencil] == 0:
            continue

        raw = stencils == stencil
        rows = np.flatnonzero(raw.any(axis=1))
        cols = np.flatnonzero(raw.any(axis=0))
        left, top = int(cols[0]), int(rows[0])
        right, bottom = int(cols[-1]) + 1, int(rows[-1]) + 1
        # Erode then dilate to remove isolated pixels and thin stencil fringes.
        crop = raw[top:bottom, left:right]
        clean = resize_mask(resize_mask(crop, 2, expand=False), 2, expand=True)
        if clean.sum() < MIN_VISIBLE_PIXELS:
            continue
        rows = np.flatnonzero(clean.any(axis=1))
        cols = np.flatnonzero(clean.any(axis=0))
        y_slice = slice(int(rows[0]), int(rows[-1]) + 1)
        x_slice = slice(int(cols[0]), int(cols[-1]) + 1)
        part.box = (left + x_slice.start, top + y_slice.start,
                    left + x_slice.stop, top + y_slice.stop)
        part.mask = clean[y_slice, x_slice].copy()
    return parts, set(np.flatnonzero(mask_ids)), stencils


def gray(image):
    return np.asarray(image.convert("L"), dtype=np.float32)


def edge_strength(padded_patch):
    """Compute brightness gradients over four pixels in each direction."""
    horizontal = (padded_patch[2:-2, 4:] - padded_patch[2:-2, :-4]) / 4
    vertical = (padded_patch[4:, 2:-2] - padded_patch[:-4, 2:-2]) / 4
    return np.hypot(horizontal, vertical)


def inspect_against_reference(part, photo, reference):
    left, top, right, bottom = part.box
    region = np.s_[top:bottom, left:right]
    difference = np.abs(photo[region][part.mask] - reference[region][part.mask])
    changed = np.mean(difference > 15)
    if changed < 0.20:
        return PRESENT, f"{changed:.0%} of footprint pixels changed from the reference."

    # Pad at the image boundary as well so the gradient keeps the mask shape.
    paired_patches = []
    for image in (photo, reference):
        height, width = image.shape
        patch = image[max(0, top - 2):bottom + 2, max(0, left - 2):right + 2]
        patch = np.pad(
            patch,
            ((max(0, 2 - top), max(0, bottom + 2 - height)),
             (max(0, 2 - left), max(0, right + 2 - width))),
            mode="edge",
        )
        paired_patches.append(edge_strength(patch)[part.mask].mean())

    actual_edges, reference_edges = paired_patches
    if reference_edges < 1:
        return UNCERTAIN, f"{changed:.0%} changed and the reference has weak edges."
    retained = actual_edges / reference_edges
    evidence = f"{changed:.0%} changed; {retained:.0%} of reference edge strength."
    if retained < 0.25:
        return ABSENT, evidence + " The original detail is nearly gone."
    if 0.75 <= retained <= 1.35:
        return PRESENT, evidence + " The region still has comparable detail."
    return UNCERTAIN, evidence + " Review the changed appearance."


def boundary_support(part, photo):
    """Find nearby photo edges along the outside of a box or cover."""
    left, top, right, bottom = part.box
    height, width = photo.shape
    offsets = np.arange(-24, 25)
    support = []
    for along_rows in (True, False):
        mask = part.mask if along_rows else part.mask.T
        image = photo if along_rows else photo.T
        start = top if along_rows else left
        cross_start = left if along_rows else top
        cross_size = width if along_rows else height
        lines = np.flatnonzero(mask.any(axis=1))[::12]
        for line in lines:
            positions = np.flatnonzero(mask[line])
            for expected in (positions[0], positions[-1]):
                search = np.clip(cross_start + expected + offsets, 2, cross_size - 3)
                pixels = image[start + line]
                support.append(np.max(np.abs(pixels[search + 2] - pixels[search - 2])) > 16)
    return float(np.mean(support))


def inspect_without_reference(part, photo, stencils):
    name = part.name.lower()
    if name in {"box", "side cover-1"}:
        support = boundary_support(part, photo)
        status = PRESENT if support >= 0.60 else UNCERTAIN
        return status, f"Photo edges near {support:.0%} of sampled outline points."
    if not name.startswith("bolts_m8_"):
        return UNCERTAIN, "This view has no validated appearance check for this part type."

    left, top, right, bottom = part.box
    pad = 12
    # The plate-bolt footprints in this view all have room for a local background ring.
    if min(left, top, photo.shape[1] - right, photo.shape[0] - bottom) < pad:
        return UNCERTAIN, "Too close to the image edge for a local plate comparison."
    patch = photo[top - pad:bottom + pad, left - pad:right + pad]
    center = np.pad(part.mask, pad)
    outline = resize_mask(center, 10, expand=True) & ~center
    local_ids = stencils[top - pad:bottom + pad, left - pad:right + pad]
    plate_ids = np.flatnonzero(np.bincount(local_ids[outline]))
    plate_ids = plate_ids[(plate_ids != 0) & (plate_ids != part.stencil)]
    if not plate_ids.size:
        return UNCERTAIN, "The surrounding plate could not be sampled."
    counts = np.bincount(local_ids[outline])
    plate = outline & (local_ids == plate_ids[np.argmax(counts[plate_ids])])
    contrast = np.percentile(patch[center], 80) - np.median(patch[plate])
    sharp = np.mean(edge_strength(patch)[center[2:-2, 2:-2]] > 8)
    evidence = f"Bright-end contrast {contrast:.0f}/255 above the plate; {sharp:.0%} strong edges."
    if contrast >= 14 and sharp >= 0.10:
        return PRESENT, evidence + " A raised fastener head is visible."
    if contrast <= 8 and sharp <= 0.08:
        return ABSENT, evidence + " The site looks like an empty hole."
    return UNCERTAIN, evidence + " The two measurements do not agree clearly."


def inspect_photo(parts, raw_ids, photo, reference, stencils):
    if reference is not None:
        # Same-camera comparison is only valid when most of the frame still matches.
        stable = np.mean(np.abs(photo[::8, ::8] - reference[::8, ::8]) <= 15) >= 0.90
    results = []
    for part in parts:
        if part.stencil not in raw_ids:
            status, reason = NOT_VISIBLE, "This stencil ID has no pixels in the CAD view."
        elif part.mask is None:
            status, reason = UNCERTAIN, "The stencil has too little coherent visible area."
        elif reference is None:
            status, reason = inspect_without_reference(part, photo, stencils)
        elif not stable:
            status, reason = UNCERTAIN, "The photograph and reference framing or lighting differ."
        else:
            status, reason = inspect_against_reference(part, photo, reference)
        results.append(Result(part, status, reason))
    return results


def load_rgb(path):
    with Image.open(path) as image:
        return image.convert("RGB")


def inspect_case(folder, *, use_reference):
    cad = load_rgb(folder / "FG_00.png")
    parts, raw_ids, stencils = read_parts(folder, cad.size)
    photos = [folder / "BG_00.png"]
    if use_reference:
        photos.extend(sorted(folder.glob("BG_00_TestImage*.png")))
    reference = gray(load_rgb(photos[0])) if use_reference else None
    for path in photos:
        photo = load_rgb(path)
        if photo.size != cad.size:
            raise ValueError(f"{path.name} and CAD dimensions differ in {folder.name}")
        results = inspect_photo(parts, raw_ids, gray(photo), reference, stencils)
        yield path.name, cad, photo, results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="Download folder containing FG_00.png")
    parser.add_argument("--output", type=Path, default=Path("inspection_report.html"))
    args = parser.parse_args()
    folder = args.data
    if folder is None:
        candidates = sorted(Path(__file__).resolve().parent.glob("*/FG_00.png"))
        if len(candidates) != 1:
            parser.error("pass --data with the path to the supplied download folder")
        folder = candidates[0].parent

    scenes = (
        ("Case 1" if use_reference else "TestCase2", name, cad, photo, results)
        for case, use_reference in ((folder, True), (folder / "TestCase2", False))
        for name, cad, photo, results in inspect_case(case, use_reference=use_reference)
    )
    try:
        write_report(args.output, scenes)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Inspection failed: {exc}\n")
    print(f"Report saved to {args.output.resolve()}")


if __name__ == "__main__":
    main()
