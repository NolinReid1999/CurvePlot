"""Keep marker stride independent of pyqtgraph's line clipping/downsampling."""
from types import MethodType
import numpy as np


def configure_line_display(item, x, *, auto=True):
    # PG's clip-to-view uses bisection and requires increasing X. Closed bar
    # geometry, NaN separators, descending sweeps and loops must keep their
    # original order and full path; never sort scientific data to speed paint.
    x = np.asarray(x)
    ordered = bool(np.isfinite(x).all() and np.all(x[1:] >= x[:-1]))
    item._curve_ordered_x = ordered
    item._curve_break_clip = ordered
    item.setClipToView(ordered)
    item.setDownsampling(auto=bool(auto and ordered),method='peak')


def set_marker_step(item, step):
    item._curve_marker_step = step
    if step > 1 and not hasattr(item, '_curve_update_items'):
        item._curve_update_items = item.updateItems
        item.updateItems = MethodType(update_items, item)


def update_items(item, styleUpdate=True):
    step = item._curve_marker_step
    symbol = item.opts['symbol']
    if step <= 1 or symbol is None:
        item._curve_marker_cache = None
        return item._curve_update_items(styleUpdate)
    # Qt's line dataset may be clipped/downsampled. Passing an original-length
    # symbol array into that dataset is invalid. Let the existing line pipeline
    # run, then draw strided markers from its cached mapped (e.g. log) data.
    item.opts['symbol'] = None
    try:item._curve_update_items(styleUpdate)
    finally:item.opts['symbol'] = symbol
    dataset = item._datasetMapped
    if dataset is None:return
    x, y = dataset.x, dataset.y
    if item.opts.get('stepMode') == 'center':x = (x[:-1]+x[1:])/2
    x, y = x[::step], y[::step]
    settings = getattr(item,'_curve_break_settings', ())
    break_token = None
    if settings and any(c.get('break_enabled') for c in settings):
        from tailor.axis_extensions import map_break
        x,y = map_break(x,settings[0]),map_break(y,settings[1])
        break_token = tuple(tuple(c.get(k) for k in ('break_enabled','break_low','break_high',
                            'break_ratio','break_reference_span','log')) for c in settings)
    valid = np.isfinite(x) & np.isfinite(y)
    box = item.getViewBox()
    bounds = None
    if box is not None and item.opts.get('clipToView') and not box.state['autoRange'][0]:
        bounds = tuple(box.viewRange()[0])
        valid &= (x >= bounds[0]) & (x <= bounds[1])
    options = {target:item.opts[source] for source,target in (
        ('symbolPen','pen'),('symbolBrush','brush'),('symbolSize','size'),
        ('pxMode','pxMode'),('antialias','antialias'),('useCache','useCache'))}
    options['symbol'] = symbol
    cache = getattr(item, '_curve_marker_cache', None)
    data = item.opts.get('data')
    if (cache is None or cache[0] is not dataset or cache[1:3] != (step,bounds)
            or cache[3] != options or cache[4] != break_token or data is not None):
        if data is not None:options['data'] = np.asarray(data)[::step][valid]
        item.scatter.setData(x=x[valid],y=y[valid],**options)
        item._curve_marker_cache = (dataset,step,bounds,dict(options),break_token)
    item.scatter.show()
