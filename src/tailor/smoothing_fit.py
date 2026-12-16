"""SciPy smoothing splines adapted to the existing fit/result/worker interface."""
import lmfit
import numpy as np
import warnings
from scipy.interpolate import BSpline, make_smoothing_spline, make_splrep, splrep


class SplineResult:
    def __init__(self, payload, x_name, x, y, smooth, weights=None):
        self.spline_data = payload
        self.x_name = x_name
        self.params = lmfit.Parameters()
        self.params.add('smooth', value=smooth, min=0, max=1e6, vary=False)
        self.ndata = len(x)
        # A smoothing control is not an estimated physical model parameter.
        # Keep descriptive residual statistics; no fabricated covariance/errors.
        self.nvarys = 0
        self.nfree = self.ndata
        self.var_names = []
        self.best_fit = self.eval(**{x_name:x})
        residual = np.asarray(y) - self.best_fit
        self.residual = -residual
        self.weights = weights
        self.chisqr = float(np.sum((residual if weights is None else residual*weights)**2))
        self.redchi = self.chisqr / max(1, len(x))
        self.nfev = 1
        self.errorbars = False
        self.covar = None
        self.success = True
        self.message = 'SciPy 平滑样条；smooth 为平滑控制量，不估计参数置信区间。'
        self.iter_cb = None

    def eval(self, **kwargs):
        return evaluate(self.spline_data, kwargs[self.x_name])


def evaluate(payload, x):
    spline = BSpline(payload['t'], payload['c'], payload['k'], extrapolate=False)
    return spline((np.asarray(x)-payload['x0'])/payload['xs'])*payload['ys']+payload['y0']


def fit_spline(model, *, preview=False):
    x, y, _, err = model.get_data_in_fit_domain()
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    degree = int(model.fit_preset_key.rsplit('_',1)[1])
    smooth = float(model._parameters['smooth'].value)
    if not np.isfinite(smooth) or smooth < 0:raise ValueError('平滑强度必须为非负有限数值。')
    if len(x) < max(5,degree+1):raise ValueError(f'{degree}次平滑样条至少需要{max(5,degree+1)}个有效点。')
    if model.fit_options.get("weight") == "xy":
        raise ValueError("平滑样条只支持 Y 方向权重。")
    raw_weights = model.fit_weights(err)
    if raw_weights is not None and np.any(raw_weights <= 0):
        raise ValueError("样条的每个权重必须为正。")
    order = np.argsort(x,kind='stable')
    sx, sy = x[order], y[order]
    if not np.all(np.isfinite(sx)) or not np.all(np.isfinite(sy)) or np.any(np.diff(sx)<=0):
        raise ValueError('平滑样条需要互异的有限 X；请先处理重复 X。')
    if preview and len(x)>1000:
        sample=np.linspace(0,len(x)-1,1000,dtype=int)
        x,y=sx[sample],sy[sample]
        if raw_weights is not None:raw_weights=raw_weights[order][sample]
        order=np.arange(len(x));sx,sy=x,y
    x0, xs = float(sx[0]), float(sx[-1]-sx[0])
    y0, ys = float(np.mean(sy)), float(np.std(sy)) or 1.
    nx, ny = (sx-x0)/xs, (sy-y0)/ys
    weights = None if raw_weights is None else ys * raw_weights[order]
    if degree == 3:
        spline = make_smoothing_spline(nx,ny,w=None if weights is None else weights**2,lam=smooth)
    else:
        tolerance=smooth*len(x)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',RuntimeWarning)
                spline = make_splrep(nx,ny,w=weights,k=degree,s=tolerance)
        except RuntimeWarning:
            # SciPy's new implementation can fail its root iteration for even
            # degrees. FITPACK solves the same residual-bound spline problem.
            tck,fp,status,message=splrep(nx,ny,w=weights,k=degree,s=tolerance,full_output=True)
            if status>0 or fp>tolerance*1.001+1e-12:raise ValueError(f'样条平滑未收敛：{message}')
            spline=BSpline(*tck)
    payload = dict(t=spline.t.tolist(),c=spline.c.tolist(),k=int(spline.k),x0=x0,xs=xs,y0=y0,ys=ys)
    result = SplineResult(payload,model.x_col,x,y,smooth,raw_weights)
    if not np.all(np.isfinite(result.best_fit)):raise ValueError('平滑样条产生无效结果，请调整强度或数据。')
    return result
