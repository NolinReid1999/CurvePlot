"""Move an occupied worksheet key without moving the data bound to it."""

import json

from tailor.cst_names import get_variable_names, rename_variables


class ColumnKeyChange:
    def __init__(self, sheet, old, new):
        self.sheet = sheet
        self.old, self.new = old, new
        self.mapping = {old: new}

    def key(self, value):
        return self.new if value == self.old else value

    def expression(self, value):
        if not value or self.old not in value:
            return value
        try:
            return rename_variables(value, self.mapping) if self.old in get_variable_names(value) else value
        except SyntaxError:
            # Preserve invalid draft text without binding it to the new column.
            import re
            return re.sub(rf"\b{self.old}\b", self.new, value)

    def payload(self, value, context=None, field=""):
        """Remap typed column references, leaving names and result text intact."""
        if isinstance(value, dict):
            context = value.get("data_sheet_id", value.get("sheet", context))
            return {(self.key(k) if field == "error_sources" and context == self.sheet.id else k):
                    self.payload(v, context, k if field != "error_sources" else "column")
                    for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            if len(value) >= 2 and type(value[0]) is int and value[0] == self.sheet.id and value[1] == self.old:
                return type(value)((value[0], self.new, *(self.payload(v, context, field) for v in value[2:])))
            return type(value)(self.payload(v, context, field) for v in value)
        if context != self.sheet.id or not isinstance(value, str):
            return value
        if field in {"x", "y", "x_col", "y_col", "x_err_col", "y_err_col", "column_id", "column",
                     "key", "xkey", "reference_x", "weight_column", "result_x", "columns", "sources", "results"}:
            return self.key(value)
        if field == "slot" and value.startswith(f"{self.sheet.id}:{self.old}:"):
            return value.replace(f"{self.sheet.id}:{self.old}:", f"{self.sheet.id}:{self.new}:", 1)
        return value

    def worksheet(self):
        model = self.sheet.model
        data = model.data_model
        data._data.columns = [self.key(key) for key in data._data.columns]
        for name in ("_col_names", "_is_calculated_column_valid", "_excluded"):
            before = getattr(data, name)
            setattr(data, name, {self.key(k): v for k, v in before.items()})
        data._calculated_column_expression = {
            self.key(k): self.expression(v) for k, v in data._calculated_column_expression.items()
        }
        formulas = {}
        for address, formula in data._cell_formulas.items():
            key, row = address.rsplit(":", 1)
            refs = {symbol: [self.key(ref[0]), ref[1]] for symbol, ref in formula["refs"].items()}
            formulas[f"{self.key(key)}:{row}"] = dict(formula, refs=refs)
        data._cell_formulas = formulas
        model._metadata = {self.key(k): self.metadata(v) for k, v in model._metadata.items()}
        data.recalculate_all_columns()

    def metadata(self, metadata):
        source = metadata.get("source")
        if not isinstance(source, str) or self.old not in source:
            return metadata
        try:
            payload = json.loads(source)
        except ValueError:
            return metadata
        if not isinstance(payload, dict):
            return metadata
        updated = self.payload(payload, self.sheet.id)
        if updated == payload:
            return metadata
        return dict(metadata, source=json.dumps(updated, ensure_ascii=False))

    def plots(self):
        from tailor.axis_transform import graphs
        from tailor.document_names import sources
        from tailor.fit_results import StoredFit

        owner = self.sheet.main_window
        operations = getattr(self.sheet, "worksheet_operations", None)
        if operations is not None and operations.rules:
            operations.rules = [(self.key(key), op, value, join) for key, op, value, join in operations.rules]
            operations.schedule_filter()
        documents = graphs(owner)
        live = list(dict.fromkeys([*owner.get_plots(), *(p for graph in documents for p in sources(graph))]))
        for plot in live:
            if plot.data_sheet is not self.sheet:
                continue
            model = plot.model
            x_changed = model.x_col == self.old
            previous_fit = model.best_fit
            for field in ("x_col", "y_col", "x_err_col", "y_err_col"):
                setattr(model, field, self.key(getattr(model, field)))
            if model.worksheet_filters:
                model.worksheet_filters = tuple(
                    (self.key(key), op, value, join) for key, op, value, join in model.worksheet_filters
                )
                plot.presentation.extra_settings["worksheet_filters"] = list(model.worksheet_filters)
            if x_changed and model._model_expression:
                previous = model._parameters
                model.update_model_expression(self.expression(model._model_expression), use_column_ids=True)
                model._parameters = previous
            model.fit_options = self.payload(model.fit_options, self.sheet.id)
            for record in plot.fit_records:
                settings = record["settings"]
                expression = settings["expression"]
                record["settings"] = self.payload(settings, self.sheet.id)
                if settings["columns"][0] == self.old:
                    record["settings"]["expression"] = self.expression(expression)
                record["column_id"] = self.key(record.get("column_id"))
                for component in record.get("components", []):
                    component["column_id"] = self.key(component.get("column_id"))
            if isinstance(previous_fit, StoredFit):
                model.best_fit = StoredFit(previous_fit.record, model)
            elif x_changed and previous_fit is not None:
                # Native lmfit and spline results without a stored wrapper
                # are recovered from their existing result, without refitting.
                record = next((r for r in plot.fit_records if r["id"] == plot.active_fit_id), None)
                model.best_fit = StoredFit(record, model) if record is not None else None
            if x_changed and hasattr(plot, "preset_controls"):
                plot.preset_controls.live_fit.clear()

        for document in dict.fromkeys([*documents, *live]):
            if not hasattr(document, "data_sheet"):
                continue
            context = document.data_sheet.id
            presentation = document.presentation
            for axis in presentation.axes.values():
                if "display_transform" in axis:
                    axis["display_transform"] = self.payload(axis["display_transform"], context)
            settings = presentation.extra_settings
            if "fit_options" in settings:
                settings["fit_options"] = self.payload(settings["fit_options"], context)
            for record in presentation.trend_sources:
                record.update(self.payload(record, context))
            config = settings.get("advanced")
            if isinstance(config, dict):
                config.update(self.payload(config, context))
            control = getattr(document, "processing_controls", None)
            if control is not None:
                control.targets = self.payload(control.targets)
                control.sync_objects_text()

        picker = self.sheet.plot_type_picker
        if picker._axis_y_keys is not None:
            picker._axis_y_keys = [self.key(key) for key in picker._axis_y_keys]
        if hasattr(self.sheet, "_last_imported_keys"):
            self.sheet._last_imported_keys = [self.key(k) for k in self.sheet._last_imported_keys]
