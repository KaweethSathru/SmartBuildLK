SmartBuildLK Product Images Folder
==================================

Place custom local product images here (e.g. .webp, .png, .jpg) and reference
them in `data/manual_entry/product_images.csv` using a project-relative path:

    assets/images/products/rtx_5070.webp

You can also enter any direct `http://` or `https://` image URL in the
`image_source` column of `data/manual_entry/product_images.csv`.

Any product with an empty `image_source` (or a missing local file) automatically
falls back to the corresponding offline SVG icon in `assets/images/placeholders/`.
