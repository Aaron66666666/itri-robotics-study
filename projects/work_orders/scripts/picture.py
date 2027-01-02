"""The map of a site as a picture for the page: walls dark, free floor transparent, everything else light grey"""
import struct
import zlib

import numpy as np

from site_data import load_map


def map_picture(site):
    """(bytes of a PNG, {x, y, width, height} in metres; x and y are its lower left corner)"""
    img, meta = load_map(site.map)
    grey = np.where(img < 100, 70, 150).astype(np.uint8)
    alpha = np.where(img < 100, 255, np.where(img > 250, 0, 60)).astype(np.uint8)
    h, w = img.shape
    rows = np.concatenate([np.zeros((h, 1), np.uint8), np.stack([grey, alpha], -1).reshape(h, 2 * w)], 1)          # 0: no filter

    def part(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    png = b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 4, 0, 0, 0)) + part(b'IDAT', zlib.compress(rows.tobytes(), 9)) + part(b'IEND', b'')
    size, (x, y, _) = meta['resolution'], meta['origin']
    return png, {'x': x, 'y': y, 'width': w * size, 'height': h * size}
