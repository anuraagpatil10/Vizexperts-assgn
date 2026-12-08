# CAD part presence inspection

This Python sample answers Problem Statement 1 for the supplied enclosure images. It marks individual CAD-listed parts as **Present**, **Absent**, **Uncertain**, or **Not visible** and shows the image evidence beside each result.

## Run the demo

Open `inspection_report.html` in a browser. The report contains its images and works offline. Select a photo at the top, choose **Absent** in the table filter, and click a part name to see the CAD and real close-ups. Green outlines mark present parts. A red outline on the CAD and a dashed red box on the real photo show where an absent part belongs. Amber outlines indicate a region that needs review.

To regenerate the report, use Python 3.10 or later from this project folder.

```powershell
python -m pip install -r requirements.txt
python inspect_parts.py
```

The script finds the single download folder beside it. You can also pass a folder and output path explicitly.

```powershell
python inspect_parts.py --data ".\drive-download-20261208T132554Z-1-001" --output inspection_report.html
```

## How the inspection works

1. **Load the CAD, photo, mask and parts list.** The supplied names are `FG_00.png` for CAD, `BG_00*.png` for photos, `Mask_00_00.bmp` for the stencil image, and `0000.json` for the parts list. The BMP stores the IDs in the red channel. For example, the pixels with red value 10 belong to `large_washer_1` in Case 1. IDs are local to each case. The second JSON uses the original export name as its key, so the loader accepts its single mapping and checks the actual bitmap IDs against it.
2. **Turn each stencil into a usable inspection region.** Make a binary image for that ID by selecting its pixels. Shrink each region by two pixels, then grow it by two pixels to remove tiny islands and very thin fringes. The code keeps the cleaned mask and its bounding box. An ID with zero raw pixels is **Not visible**. A stencil with fewer than 100 usable pixels after cleanup is **Uncertain**.
3. **Use the expected CAD location to find evidence in the photo.** The supplied CAD and photos have the same dimensions and their enclosure corners and inspection sites line up closely enough to use the same pixel coordinates. In Case 1, the code also checks that at least 90% of sampled photo pixels are within 15 levels of the reference. A larger overall change sends inspectable regions to **Uncertain** because a pose or lighting change can affect many parts at once.
4. **Compare Case 1 against the complete-looking reference.** Measure the fraction of raw brightness values inside each cleaned footprint that differ from the reference by more than 15 on the 0–255 scale. If fewer than 20% differ, the part looks like its reference. Otherwise, compare average edge strength, which measures how quickly brightness changes over nearby pixels. Below 25% of the reference edge strength, the site is nearly flat and the part is marked **Absent**. Between 75% and 135%, the region still has comparable detail and is marked **Present** for this demo. Intermediate or unusual readings are **Uncertain**.
5. **Use visible shape cues in TestCase2.** There is no complete real reference in this folder. For the four front-facing M8 bolts, the code measures how bright the upper end of the expected head region is compared with the nearby plate, and how much strong edge detail is inside it. On these photos, the two installed heads are brighter and have more internal detail than the two empty holes. The box and side cover use nearby photo edges along their CAD outlines. The side-facing bolts have a different viewing angle and get **Uncertain** under this method.
6. **Render the inspection report.** Each of the 32 JSON entries gets a named row and a reason for its status. For inspectable regions, the report also provides linked CAD and photo crops. The report draws an absent part at its expected location so the viewer can inspect the site directly.

## What the sample found

| Case and photo | Present | Absent | Uncertain | Not visible | What to show |
| --- | ---: | ---: | ---: | ---: | --- |
| Case 1 · `BG_00.png` | 14 | 0 | 15 | 3 | Reference photo and aligned regions |
| Case 1 · `BG_00_TestImage.png` | 12 | 2 | 15 | 3 | The upper-right washer (ID 10) and hex nut ending in `.021` (ID 24) are absent |
| Case 1 · `BG_00_TestImage2.png` | 14 | 0 | 15 | 3 | The top-right washer and nut still look present after their appearance and position change |
| Case 1 · `BG_00_TestImage3.png` | 13 | 0 | 16 | 3 | The upper-left washer (ID 7) remains present. The edited center head (ID 25) needs review |
| TestCase2 · `BG_00.png` | 4 | 2 | 16 | 10 | The upper `Bolts_M8_2` and `Bolts_M8_1` sites are empty. Both lower M8 bolts are present |

The table reports the five supplied photos. The thresholds were chosen after inspecting these images, and the examples were checked by visual review. An independent set of photos and removal cases would be needed to measure accuracy.

## Challenges and how we handled them

| Challenge | How we handled it |
| --- | --- |
| CAD shading differs from real metal and room lighting | Use the CAD mask for geometry. Use real-photo evidence for presence, with a same-camera reference in Case 1 and a local plate comparison in TestCase2. |
| Several stencils include stray pixels or only a thin visible sliver | Clean the mask before scoring, keep the coherent regions, and mark thin remnants **Uncertain**. Parts with zero stencil pixels are **Not visible**. |
| A nut and its washer share the same mounting site | Score their individual masks. A change to the center head can leave most of the surrounding washer unchanged. |
| A fastener can move, rotate, or look different and still be present | First compare the footprint with its reference. If it changes substantially, check whether the edge detail disappeared, stayed comparable, or falls between those cases. |
| TestCase2 has empty holes and no complete photo of that view | Compare each head site with the adjacent plate and use both brightness and edge evidence. Apply that check only to the front-facing M8 bolts. |

## How to present it

Start with `BG_00_TestImage.png`. Select either red row and show the CAD shape and the matching empty site. Switch to `BG_00_TestImage2.png` to show that visible hardware can still pass the presence check after a change in appearance. Then show `BG_00_TestImage3.png` to explain why the washer and edited head got different statuses. Finish with TestCase2 and point out the two empty holes above the two installed bolts.

The sample is scoped to the supplied, already aligned views. The thresholds describe these images, and general use would require controlled capture, alignment checks, and validation on labeled examples. A **Present** result is a presence judgment for that region. The sample performs no dimensional or position measurement.

## Code map

- `inspect_parts.py` loads the data, cleans the masks, scores each region, and runs both cases.
- `inspection_report.py` draws the overlays and creates the offline report.
- `requirements.txt` lists the two Python dependencies, NumPy and Pillow.
