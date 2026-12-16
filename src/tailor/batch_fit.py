"""Multi-curve coordination over the native fit models and lmfit solver."""

from copy import copy, deepcopy

import lmfit
import numpy as np

from tailor.cst_names import rename_variables
from tailor.fit_setup import result_from_parameters


def fit_snapshot_for(source, template):
    """Copy the chosen setup while keeping each curve's own X/Y/error columns."""
    draft = copy(source)
    draft._parameters = {}
    draft.fit_preset_key = template.fit_preset_key
    draft.fit_options = deepcopy(template.fit_options)
    draft.fit_solver = dict(template.fit_solver)
    draft.linear_point = template.linear_point
    draft.linear_intercept = template.linear_intercept
    draft.linear_slope = template.linear_slope
    draft._fit_domain = template._fit_domain
    draft._use_fit_domain = template._use_fit_domain
    expression = rename_variables(template._model_expression, {template.x_col: source.x_col})
    draft._model = None
    draft._model_expression = ""
    if not draft.update_model_expression(expression, use_column_ids=True):
        raise ValueError("无法将所选模型用于该曲线。")
    draft._parameters = deepcopy(template._parameters)
    frame = draft.get_fit_frame()
    snapshot = draft.fit_snapshot(frame)
    if draft.fit_options.get("weight") == "direct":
        from tailor.fit_results import source_hash

        snapshot._fit_direct_digest = source_hash(draft, frame)
    return snapshot


def project_result(model, params, result, index, *, covariance, names, weights):
    x, y, *_ = model.get_data_in_fit_domain()
    params.update_constraints()
    if (model.fit_preset_key == "linear" and model.linear_intercept
            and model.linear_intercept[0] == "x" and params["slope"].value == 0):
        raise ValueError("直线斜率为零，没有唯一的横轴截距。")
    if covariance is not None:
        for i, name in enumerate(names):
            params[name].stderr = float(np.sqrt(max(0, covariance[i, i])))
    row = result_from_parameters(
        model, params, x, y, weights, names=names, covariance=covariance,
        evaluations=result.nfev, message=f"{index}：{result.message}",
    )
    if not np.isfinite(row.best_fit).all():
        raise ValueError("模型在某条曲线的拟合范围内产生无效数值。")
    return row


def concatenate(snapshots, callback):
    combined = copy(snapshots[0])
    data = [model.get_data_in_fit_domain() for model in snapshots]
    combined._fit_input = tuple(np.concatenate(columns) for columns in zip(*data, strict=True))
    if combined.fit_options.get("weight") == "direct":
        combined._fit_weight_input = np.concatenate([m._fit_weight_input for m in snapshots])
    combined.perform_fit(iter_cb=callback)
    fit = combined.best_fit
    return [
        project_result(model, fit.params.copy(), fit, "合并数据拟合", covariance=fit.covar,
                       names=fit.var_names, weights=model.fit_weights(values[3]))
        for model, values in zip(snapshots, data, strict=True)
    ]


def shared_fit(snapshots, shared, callback):
    if not shared:
        raise ValueError("请选择至少一个共享参数。")
    data = [model.get_data_in_fit_domain() for model in snapshots]
    local = [model.fit_parameters() for model in snapshots]
    weights = [model.fit_inputs(params, values, require_local_dof=False)[1]
               for model, params, values in zip(snapshots, local, data, strict=True)]
    total = lmfit.Parameters()
    mapping = [dict() for _ in snapshots]
    for name in shared:
        peers = [params.get(name) for params in local]
        if any(p is None or p.expr for p in peers):
            raise ValueError(f"不能共享约束派生的参数 {name}。")
        lower, upper = max(p.min for p in peers), min(p.max for p in peers)
        fixed = {p.value for p in peers if not p.vary}
        if lower >= upper or len(fixed) > 1 or any(not lower <= v <= upper for v in fixed):
            raise ValueError(f"共享参数 {name} 的固定值或上下界互相冲突。")
        value = next(iter(fixed)) if fixed else float(np.clip(peers[0].value, lower, upper))
        key = f"shared_{name}"
        total.add(key, value=value, min=lower, max=upper, vary=not fixed)
        for links in mapping:
            links[name] = key
    for i, (params, links) in enumerate(zip(local, mapping, strict=True)):
        for name, p in params.items():
            if name in links or not p.vary or p.expr:
                continue
            key = f"p{i}_{name}"
            total.add(key, value=p.value, min=p.min, max=p.max)
            links[name] = key

    def assign(params, links, joint):
        for name, key in links.items():
            parameter = joint[key]
            params[name].value = parameter.value
            params[name].vary = parameter.vary
        params.update_constraints()

    def objective(joint):
        chunks = []
        for model, params, links, values, weight in zip(
                snapshots, local, mapping, data, weights, strict=True):
            x, y, *_ = values
            assign(params, links, joint)
            residual = y - model._model.eval(params=params, **{model.x_col: x})
            chunks.append(residual if weight is None else residual * weight)
        return np.concatenate(chunks)

    count = sum(len(values[0]) if weight is None else np.count_nonzero(weight)
                for values, weight in zip(data, weights, strict=True))
    nvars = sum(p.vary for p in total.values())
    if count < max(1, nvars):
        raise ValueError("有效点不足以进行共享参数拟合。")
    if nvars:
        solver = snapshots[0].fit_solver
        limit = solver.get("max_evaluations")
        tolerance = solver.get("tolerance")
        options = {key: tolerance for key in ("ftol", "xtol", "gtol")} if tolerance else {}
        result = lmfit.minimize(objective, total, iter_cb=callback, max_nfev=limit, **options)
        if not result.success or not np.isfinite(result.chisqr):
            raise ValueError(f"共享参数拟合未成功收敛：{result.message}")
    else:
        from types import SimpleNamespace
        result = SimpleNamespace(params=total, var_names=[], covar=None, nfev=0,
                                 message="参数已由设置确定")
    fitted = []
    for model, params, links, weight in zip(snapshots, local, mapping, weights, strict=True):
        assign(params, links, result.params)
        names = [name for name, key in links.items() if key in result.var_names]
        indices = [result.var_names.index(links[name]) for name in names]
        covar = result.covar[np.ix_(indices, indices)] if result.covar is not None else None
        fitted.append(project_result(model, params, result, "共享参数拟合", covariance=covar,
                                     names=names, weights=weight))
    return fitted


def execute(snapshots, mode, shared=(), callback=None, *, reseed=False):
    if len(snapshots) < 2:
        raise ValueError("请至少选择两条曲线。")
    if mode == "independent":
        results = []
        for model in snapshots:
            if callback is not None and callback(None, -1, None):
                return []
            if reseed and model.fit_preset_key:
                from tailor.fit_presets import guess_parameters
                x, y, *_ = model.get_data_in_fit_domain()
                guesses = guess_parameters(model.fit_preset_key, x, y)
                for name, (value, _, _) in guesses.items():
                    p = model._parameters.get(name)
                    if p is not None and p.vary and not p.manual:
                        p.value = float(np.clip(value, p.min, p.max))
            model.perform_fit(iter_cb=callback)
            model.best_fit.iter_cb = None
            results.append(model.best_fit)
        return results
    if (snapshots[0].fit_preset_key or "").startswith("smoothing_spline_"):
        raise ValueError("平滑样条只支持独立拟合。")
    modes = {m.fit_options.get("weight", "auto") for m in snapshots}
    if "xy" in modes:
        raise ValueError("X/Y 误差正交距离回归只支持独立拟合。")
    if modes == {"auto"} and len({bool(m.y_err_col) for m in snapshots}) > 1:
        raise ValueError("部分曲线未关联 Y 误差列。请统一关联误差列或选择不加权。")
    if mode == "concatenate":
        return concatenate(snapshots, callback)
    if mode == "shared":
        return shared_fit(snapshots, shared, callback)
    raise ValueError("未知的多曲线拟合方式。")
