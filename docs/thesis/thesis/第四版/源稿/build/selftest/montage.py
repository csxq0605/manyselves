import sys, glob
from PIL import Image, ImageDraw
files = sys.argv[3:]; out = sys.argv[1]; cols = int(sys.argv[2])
ims = [Image.open(f).convert("RGB") for f in files]
w, h = ims[0].size
rows = (len(ims) + cols - 1) // cols
M = Image.new("RGB", (cols * (w + 10), rows * (h + 10)), (120, 120, 120))
for i, im in enumerate(ims):
    M.paste(im, ((i % cols) * (w + 10), (i // cols) * (h + 10)))
M.save(out)
