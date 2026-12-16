"""Model-specific settings shared by the fit editor, previews and workers."""

import math

import numpy as np


def selected_rows(frame, rows):
    if rows:
        first, last = rows
        if first < 1 or (last is not None and last < first):
            raise ValueError("拟合行范围无效。")
        mask = frame.index >= first - 1
        if last is not None:
            mask &= frame.index < last
        return frame.loc[mask]
    return frame


def weights_for(options, has_y_error, y_error, supplied=None):
    mode = options.get("weight", "auto")
    if mode == "none" or (mode == "auto" and not has_y_error):
        return None
    if mode == "direct":
        if supplied is None or np.any(~np.isfinite(supplied)) or np.any(supplied < 0):
            raise ValueError("直接权重列必须包含有限的非负值。")
        if not np.any(supplied > 0):
            raise ValueError("直接权重列至少要有一个正值。")
        return np.sqrt(supplied)
    if mode not in {"auto", "instrumental", "xy"}:
        raise ValueError("未知的拟合权重模式。")
    if mode == "xy" and not has_y_error:
        raise ValueError("X/Y 误差拟合需要同时指定 X 和 Y 误差列。")
    if not has_y_error or np.any(y_error <= 0):
        raise ValueError("仪器加权需要 Y 误差列，且拟合范围内的误差必须全部为正。")
    with np.errstate(over="ignore", divide="ignore"):
        weights = 1 / y_error
    if not np.isfinite(weights).all():
        raise ValueError("Y 误差过小，权重超出数值范围。")
    return weights


def polynomial_constraints(params, preset, conditions):
    """Eliminate unconstrained coefficients to impose exact value/slope equalities."""
    if not conditions:
        return
    names = ["c", "b", "a"] if preset == "quadratic" else sorted(
        (name for name in params if name.startswith("c")), key=lambda name: int(name[1:])
    )
    rows, targets = [], []
    for kind, x, target in conditions:
        if kind not in {"point", "slope"} or not np.isfinite((x, target)).all():
            raise ValueError("请为多项式约束输入有限的 X 和目标值。")
        rows.append([(degree * x**(degree - 1) if degree else 0) if kind == "slope"
                     else x**degree for degree in range(len(names))])
        targets.append(target)
    matrix, rhs = np.asarray(rows, dtype=float), np.asarray(targets, dtype=float)
    if not np.isfinite(matrix).all():
        raise ValueError("约束坐标超出多项式数值范围。")
    free = []
    for j, name in enumerate(names):
        if params[name].vary:
            free.append(j)
        else:
            rhs -= matrix[:, j] * params[name].value
    pivots = [j for j in free if not (math.isfinite(params[names[j]].min) or
                                      math.isfinite(params[names[j]].max))]
    reduced = matrix[:, free]
    if not free:
        if not np.allclose(rhs, 0, atol=1e-10, rtol=0):
            raise ValueError("固定系数与多项式等式约束冲突。")
        return
    scale = np.max(np.abs(reduced), axis=1)
    scale[scale == 0] = 1
    rhs /= scale
    matrix /= scale[:, None]
    reduced = matrix[:, free]
    rank = np.linalg.matrix_rank(reduced)
    if np.linalg.matrix_rank(np.column_stack((reduced, rhs))) > rank:
        raise ValueError("多项式等式约束互相冲突。")
    if rank == 0:
        return
    selected = []
    for j in pivots:
        if np.linalg.matrix_rank(matrix[:, [*selected, j]]) > len(selected):
            selected.append(j)
        if len(selected) == rank:
            break
    if len(selected) != rank:
        raise ValueError("请为每个独立等式保留一个可变且无上下界的系数。")
    remaining = [j for j in free if j not in selected]
    solution = np.linalg.lstsq(matrix[:, selected],
                               np.column_stack((rhs, -matrix[:, remaining])), rcond=None)[0]
    for j, values in zip(selected, solution):
        expr = " + ".join([repr(float(values[0])), *(
            f"({float(value)!r})*{names[k]}" for k, value in zip(remaining, values[1:])
        )])
        params[names[j]].set(expr=expr)


def peak_expression(preset, options):
    mode = options.get("baseline", "constant")
    if mode == "linear":
        return preset.expression + "+baseline_slope*x"
    return preset.expression


def constrain_peaks(params, options):
    baseline = options.get("baseline")
    if baseline == "zero":
        params["offset"].set(value=0, vary=False)
    direction = options.get("peak_direction", "auto")
    if direction != "auto":
        positive = direction == "positive"
        for name in params:
            if name.endswith("amplitude"):
                p = params[name]
                low, high = (max(0, p.min), p.max) if positive else (p.min, min(0, p.max))
                if low >= high or (not p.vary and not low <= p.value <= high):
                    raise ValueError("峰方向与已设定的面积或上下界冲突。")
                value = abs(p.value) if positive else -abs(p.value)
                p.set(min=low, max=high, value=float(np.clip(value, low, high)))
    if options.get("share_peak_width"):
        widths = [p for name, p in params.items() if name.endswith("_sigma")]
        if len(widths) < 2:
            return
        low, high = max(p.min for p in widths), min(p.max for p in widths)
        fixed = {p.value for p in widths if not p.vary}
        if low >= high or len(fixed) > 1 or any(not low <= v <= high for v in fixed):
            raise ValueError("共享峰宽与各峰的固定值或上下界冲突。")
        root, *others = widths
        value = next(iter(fixed)) if fixed else float(np.clip(root.value, low, high))
        root.set(min=low, max=high, value=value, vary=not fixed)
        for p in others:
            if fixed:
                p.set(value=value, vary=False)
            else:
                p.set(expr=root.name)


def result_from_parameters(model, params, x, y, weights, *, names, covariance,
                           evaluations, message, chisqr=None, nfree=None):
    from types import SimpleNamespace

    expression = model._model
    x_col = model.x_col

    def evaluate(**kwargs):
        return expression.eval(params=params, **kwargs)

    predicted = np.asarray(evaluate(**{x_col: x}), dtype=float)
    residual = y - predicted
    if chisqr is None:
        weighted = residual if weights is None else residual * weights
        chisqr = float(np.dot(weighted, weighted))
    nfree = len(x) - len(names) if nfree is None else nfree
    return SimpleNamespace(params=params, best_fit=predicted, eval=evaluate,
                           success=True, message=message, nvarys=len(names),
                           ndata=len(x), nfree=nfree, nfev=evaluations,
                           chisqr=chisqr, redchi=chisqr/max(1, nfree),
                           errorbars=covariance is not None, covar=covariance,
                           var_names=list(names), iter_cb=None)


def fit_xy_errors(model, params, x, y, sx, sy, callback):
    """Run SciPy's orthogonal-distance solver using lmfit parameter bounds."""
    from scipy import odr

    if model.x_err_col is None or np.any(sx <= 0):
        raise ValueError("X/Y 误差拟合要求 X 和 Y 误差列的数值全部为正。")
    names = [name for name, p in params.items() if p.vary and p.expr is None]
    beta0 = [params[name].setup_bounds() for name in names]
    calls = 0

    def predict(beta, coordinates):
        nonlocal calls
        calls += 1
        if callback is not None and callback(params, calls, None):
            raise odr.OdrStop()
        for name, value in zip(names, beta):
            p = params[name]
            p.value = p.from_internal(value)
        params.update_constraints()
        return model._model.eval(params=params, **{model.x_col: coordinates})

    tolerance = model.fit_solver.get("tolerance")
    solver = odr.ODR(odr.RealData(x, y, sx=sx, sy=sy), odr.Model(predict),
                     beta0=beta0, maxit=model.fit_solver.get("max_evaluations"),
                     sstol=tolerance, partol=tolerance)
    result = solver.run()
    if result.info not in (1, 2, 3):
        raise ValueError("正交距离回归未收敛：" + "，".join(result.stopreason))
    for name, value in zip(names, result.beta):
        params[name].value = params[name].from_internal(value)
    params.update_constraints()
    scale = [params[name].scale_gradient(value) for name, value in zip(names, result.beta)]
    covariance = np.asarray(result.cov_beta) * result.res_var * np.outer(scale, scale)
    if np.isfinite(covariance).all():
        for i, name in enumerate(names):
            params[name].stderr = float(np.sqrt(max(0., covariance[i, i])))
    else:
        covariance = None
    return result_from_parameters(
        model, params, x, y, None, names=names, covariance=covariance, evaluations=calls,
        message="X/Y 误差正交距离回归已收敛", chisqr=float(result.sum_square),
    )
