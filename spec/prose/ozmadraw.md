# OzmaDraw

OzmaDraw is delivered as a separate application through the SDK delivery CLI. Bundle the example delivery and admit it with the `draw` capability:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery bundle IMAGE examples/delivery/draw.json
PYTHONPATH=python python3 -m ozma_sdk.delivery admit HOST IMAGE --pin PIN --app draw --user alice --capability draw
```

OzmaDraw uses the separate launcher and shares the Office shell for Save, Open, and creating a new JSON document. Storage is limited to 1 MiB total per user and app. Click **Rectangle** or **Diamond** to add a shape. Choose **Connect**, then click two shapes to connect them. Shapes can be dragged; the inspector edits Label, Fill, Width, and Height. **Pen** draws ink, **Pan** moves the view, and **Fit** fits the drawing to the view. **Export SVG** exports an SVG.

The `.drawio` interchange is limited to plain-label, uncompressed, single-page files. Import/export excludes ink. OzmaDraw does not provide collaboration.
