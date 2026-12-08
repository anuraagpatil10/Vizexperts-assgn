"""Draw the inspection overlays and write a self-contained HTML report."""

import base64
import io
from collections import Counter
from html import escape

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps


COLORS = {
    "Present": "#45df98",
    "Absent": "#ff655f",
    "Uncertain": "#ffd16b",
    "Not visible": "#a3adc2",
}


def image_tag(image, alt):
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f'<img alt="{escape(alt, quote=True)}" src="data:image/jpeg;base64,{encoded}">'


def draw_part(image, result, view, *, real):
    """Paint the boundary in display coordinates, keeping thin lines readable."""
    part = result.part
    if part.box is None:
        return
    left, top, right, bottom = view
    sx = image.width / (right - left)
    sy = image.height / (bottom - top)
    x1, y1, x2, y2 = part.box
    x1, y1 = round((x1 - left) * sx), round((y1 - top) * sy)
    x2, y2 = round((x2 - left) * sx), round((y2 - top) * sy)
    color = COLORS[result.status]
    if real and result.status == "Absent":
        # On the real photo the part is absent, so outline its expected site.
        draw = ImageDraw.Draw(image)
        for x in range(x1, x2, 12):
            for y in (y1, y2):
                draw.line((x, y, min(x + 7, x2), y), fill=color, width=3)
        for y in range(y1, y2, 12):
            for x in (x1, x2):
                draw.line((x, y, x, min(y + 7, y2)), fill=color, width=3)
        return

    mask = Image.fromarray(part.mask.astype(np.uint8) * 255).resize(
        (max(1, x2 - x1), max(1, y2 - y1)), Image.Resampling.BOX
    ).point(lambda value: 255 if value > 55 else 0)
    if part.name.lower() in {"box", "side cover-1"}:
        # Show the outer panel contour without outlining every fastener opening.
        pixels = np.asarray(mask) > 0
        from_left = np.logical_or.accumulate(pixels, axis=1)
        from_right = np.logical_or.accumulate(pixels[:, ::-1], axis=1)[:, ::-1]
        mask = Image.fromarray((from_left & from_right).astype(np.uint8) * 255)
    padded = ImageOps.expand(mask, border=2)
    outline = np.asarray(padded) > np.asarray(padded.filter(ImageFilter.MinFilter(5)))
    image.paste(color, (x1 - 2, y1 - 2), Image.fromarray(outline))


def expanded_view(box, image, padding):
    left, top, right, bottom = box
    return (max(0, left - padding), max(0, top - padding),
            min(image.width, right + padding), min(image.height, bottom + padding))


def paired_images(cad, photo, results, view, limit):
    panels = []
    for label, source, real in (("CAD", cad, False), ("Real photo", photo, True)):
        image = source.crop(view)
        image.thumbnail(limit)
        # Paint faults last, so a large green outline cannot hide a smaller red one.
        for result in sorted(results, key=lambda item: item.status == "Absent"):
            draw_part(image, result, view, real=real)
        panels.append(f"<figure>{image_tag(image, label)}<figcaption>{label}</figcaption></figure>")
    return '<div class="pictures">' + "".join(panels) + "</div>"


def render_scene(index, case, name, cad, photo, results):
    boxes = [item.part.box for item in results if item.part.box is not None]
    whole = (min(b[0] for b in boxes), min(b[1] for b in boxes),
             max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else (
                 0, 0, cad.width, cad.height)
    overview = paired_images(cad, photo, results, expanded_view(whole, cad, 95), (750, 620))
    totals = Counter(item.status for item in results)
    counts = "".join(f'<span style="--status:{color}">{totals[status]} {status.lower()}</span>'
                     for status, color in COLORS.items())
    first = min(results, key=lambda item: (
        item.part.box is None, item.status != "Absent", item.status != "Uncertain"
    ))
    rows, details = [], []
    for item in results:
        part = item.part
        row_id = f"case-{index}-part-{part.stencil}"
        label = escape(part.name)
        reason = escape(item.reason)
        color = COLORS[item.status]
        selected = str(item is first).lower()
        rows.append(
            f'<tr data-status="{item.status}"><td>{part.stencil}</td>'
            f'<td><button type="button" class="part" data-detail="{row_id}" '
            f'aria-controls="{row_id}" aria-pressed="{selected}">{label}</button></td>'
            f'<td class="status" style="--status:{color}">{item.status}</td><td>{reason}</td></tr>'
        )
        detail = ""
        if part.box is not None:
            left, top, right, bottom = part.box
            padding = max(22, round(min(right - left, bottom - top) * 0.24))
            view = expanded_view(part.box, cad, padding)
            detail = paired_images(cad, photo, [item], view, (380, 320))
        hidden = "" if item is first else " hidden"
        details.append(
            f'<section class="detail" id="{row_id}"{hidden}>'
            f'<h3>{label}</h3><p class="status" style="--status:{color}">{item.status}</p>'
            f'<p>{reason}</p>{detail}</section>'
        )
    hidden = "" if index == 0 else " hidden"
    return f"""
    <article id="scene-{index}"{hidden}>
      <div class="scene-heading"><h2>{escape(case)} · {escape(name)}</h2>
        <div class="counts">{counts}</div></div>
      {overview}
      <p class="caption">A dashed red outline on the photo marks the expected location of an absent part.</p>
      <div class="results">
        <div class="table-panel">
          <label class="filter">Show <select class="status-filter">
            <option>All parts</option><option>Present</option><option>Absent</option>
            <option>Uncertain</option><option>Not visible</option></select></label>
          <table><thead><tr><th>Stencil</th><th>CAD part</th><th>Status</th>
            <th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
        </div>
        <div class="details">{"".join(details)}</div>
      </div>
    </article>
    """


STYLE = """
  :root { color-scheme: dark; font-family: system-ui, sans-serif; background: #14181e;
          color: #eff3f7; }
  * { box-sizing: border-box; }
  body { margin: 0 auto; max-width: 1460px; padding: 28px clamp(12px, 3vw, 46px) 60px; }
  header { display: flex; align-items: end; justify-content: space-between; flex-wrap: wrap;
           gap: 16px; margin-bottom: 26px; }
  h1 { font-size: clamp(26px, 4vw, 42px); letter-spacing: -.035em; margin: 0; }
  h2 { font-size: 17px; margin: 0; overflow-wrap: anywhere; }
  h3 { font-size: 17px; margin: 0; overflow-wrap: anywhere; }
  select { font: inherit; background: #242a33; color: inherit; border: 1px solid #505b6b;
           border-radius: 7px; padding: 7px 10px; max-width: 100%; }
  .scene-heading { display: flex; justify-content: space-between; align-items: center;
                   flex-wrap: wrap; gap: 12px; margin-bottom: 12px; }
  .counts { display: flex; flex-wrap: wrap; gap: 8px; }
  .counts span { color: var(--status); background: #242a33; padding: 4px 8px;
                 border-radius: 5px; font-size: 13px; font-weight: 600; }
  .pictures { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  figure { margin: 0; border-radius: 9px; border: 1px solid #38414f; overflow: hidden;
           background: #1b2129; display: flex; flex-direction: column; align-items: center; }
  figure img { width: 100%; height: 100%; min-height: 0; object-fit: contain; }
  figcaption { padding: 6px 12px; font-size: 13px; }
  .caption, .filter { font-size: 13px; color: #b9c5d6; }
  .results { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr); gap: 16px;
             align-items: start; }
  .table-panel, .details { border: 1px solid #38414f; border-radius: 9px; background: #1b2129;
                            overflow: auto; }
  .filter { display: block; padding: 10px 12px; }
  .status-filter { padding: 4px 6px; margin-left: 4px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 8px 10px; border-top: 1px solid #38414f; }
  tr:has(.part[aria-pressed="true"]) { background: #293541; }
  .part { text-align: left; font: inherit; color: #b9dcff; text-decoration: underline;
          cursor: pointer; border: 0; background: transparent; padding: 3px 0;
          overflow-wrap: anywhere; }
  .status { color: var(--status); font-weight: 650; }
  .detail { padding: 14px; }
  .detail p { font-size: 13px; }
  @media (max-width: 830px) {
    .results { grid-template-columns: 1fr; }
    .details { grid-row: 1; }
    .detail .pictures { max-width: 530px; }
  }
"""


SCRIPT = """
  const picker = document.querySelector('#photo');
  const scenes = document.querySelectorAll('article');
  picker.onchange = () => scenes.forEach(scene => { scene.hidden = scene.id !== picker.value; });
  scenes.forEach(scene => {
    const details = scene.querySelectorAll('.detail');
    const buttons = scene.querySelectorAll('.part');
    const rows = [...scene.querySelectorAll('tbody tr')];
    buttons.forEach(button => button.onclick = () => {
      buttons.forEach(other => other.setAttribute('aria-pressed', other === button));
      details.forEach(detail => { detail.hidden = detail.id !== button.dataset.detail; });
    });
    scene.querySelector('.status-filter').onchange = event => {
      rows.forEach(row => { row.hidden = event.target.value !== 'All parts' &&
                                       row.dataset.status !== event.target.value; });
      const current = scene.querySelector('.part[aria-pressed="true"]');
      if (!current || current.closest('tr').hidden) {
        const first = rows.find(row => !row.hidden);
        if (first) {
          first.querySelector('.part').click();
        } else {
          details.forEach(detail => { detail.hidden = true; });
          if (current) current.setAttribute('aria-pressed', 'false');
        }
      }
    };
  });
"""


def write_report(output, scenes):
    options, articles = [], []
    for index, (case, name, cad, photo, results) in enumerate(scenes):
        options.append(f'<option value="scene-{index}">{escape(case)} · {escape(name)}</option>')
        articles.append(render_scene(index, case, name, cad, photo, results))
        counts = Counter(item.status for item in results)
        print(case, name, ", ".join(f"{status} {counts[status]}" for status in COLORS))
    output.write_text(f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CAD part inspection</title><style>{STYLE}</style></head>
<body><header><h1>CAD part inspection</h1>
<label>Inspection photo <select id="photo">{"".join(options)}</select></label></header>
{"".join(articles)}
<script>{SCRIPT}</script></body></html>
""", encoding="utf-8")
