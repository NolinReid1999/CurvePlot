"""Derive Windows artwork from the original brand without Mac icon gutters."""
from functools import lru_cache
from pathlib import Path

from PySide6 import QtCore,QtGui


@lru_cache(maxsize=4)
def cropped_image(path):
    import numpy as np
    image=QtGui.QImage(str(path)).convertToFormat(QtGui.QImage.Format_RGBA8888)
    if image.isNull():
        raise ValueError(f'Missing application artwork: {path}')
    pixels=np.frombuffer(image.constBits(),dtype=np.uint8).reshape(image.height(),image.bytesPerLine())
    alpha=pixels[:,:image.width()*4].reshape(image.height(),image.width(),4)[:,:,3]
    y,x=np.nonzero(alpha)
    if len(x):
        image=image.copy(int(x.min()),int(y.min()),int(x.max()-x.min()+1),int(y.max()-y.min()+1))
    return image


def write_windows_ico(source,destination):
    """Write all native icon sizes as lossless PNG entries in an ICO container."""
    import struct
    image=cropped_image(str(source))
    sizes=(16,20,24,32,40,48,64,128,256)
    payloads=[]
    for size in sizes:
        scaled=image.scaled(size,size,QtCore.Qt.KeepAspectRatio,QtCore.Qt.SmoothTransformation)
        payload=QtCore.QByteArray()
        buffer=QtCore.QBuffer(payload);buffer.open(QtCore.QIODevice.WriteOnly)
        if not scaled.save(buffer,'PNG'):raise RuntimeError('Could not encode Windows icon')
        buffer.close();payloads.append(bytes(payload))
    offset=6+16*len(sizes);entries=[]
    for size,payload in zip(sizes,payloads):
        entries.append(struct.pack('<BBBBHHII',size if size<256 else 0,size if size<256 else 0,0,0,1,32,len(payload),offset))
        offset+=len(payload)
    Path(destination).write_bytes(struct.pack('<HHH',0,1,len(sizes))+b''.join(entries)+b''.join(payloads))
