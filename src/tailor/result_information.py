"""Selectable result information, rendered through Qt into existing image annotations."""
import base64
import json
import math
import weakref

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets


class ResultViewBox(pg.ViewBox):
    def wheelEvent(self, event, axis=None):
        event.ignore()


def result_plot():
    return pg.PlotWidget(viewBox=ResultViewBox())


def arrange_result_columns(panel, information, main, *secondary):
    """Match the fit and processing result layouts within one scroll area."""
    information.setColumnWidth(0, 138)
    information.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
    columns = QtWidgets.QHBoxLayout()
    columns.setSpacing(12)
    right = QtWidgets.QVBoxLayout()
    right.setSpacing(8)
    for section in (main, *secondary):
        panel.open_layout.removeWidget(section)
        section.setMinimumWidth(0)
        section.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    columns.addWidget(main, 3, QtCore.Qt.AlignTop)
    for section in secondary:
        right.addWidget(section)
    right.addStretch()
    columns.addLayout(right, 5)
    panel.open_layout.setSizeConstraint(QtWidgets.QLayout.SetMinimumSize)
    panel.open_layout.insertLayout(0, columns)


def value_text(value):
    if value is None:
        return '—'
    if isinstance(value, (float, int)):
        return f'{value:.7g}' if math.isfinite(value) else '—'
    return str(value)


def _core_fit_fields(record, features):
    preset = record['settings']['preset'] or ''
    parameters = record['parameters']
    stats = record['statistics']
    fields = {'model'}
    if value_text(stats.get('r2')) != '—':
        fields.add('r2')
    elif value_text(stats.get('rmse')) != '—':
        fields.add('rmse')
    if record['stale']:
        fields.add('status')

    peak_widths = [name for name in features if name.endswith('_fwhm')]
    if 'fwhm' in features:
        fields.update(('parameter:center', 'feature:fwhm'))
        return fields
    if peak_widths:
        # Keep a two-peak summary symmetric. For larger fits let the user
        # choose the peaks to show rather than silently picking a subset.
        if len(peak_widths) <= 2:
            for name in peak_widths:
                fields.update(('feature:' + name, 'parameter:' + name.removesuffix('fwhm') + 'center'))
        elif value_text(stats.get('rmse')) != '—':
            fields.add('rmse')
        return fields

    if preset in {'sine', 'damped_sine'}:
        fields.add('feature:frequency_cycles' if 'frequency_cycles' in features else 'parameter:frequency')
        names = ('amplitude', 'decay') if preset == 'damped_sine' else ('amplitude',)
    elif preset in {'exponential', 'exp_growth', 'exp_delayed'} or preset.startswith('exp_decay_'):
        names = [name for name in parameters if name.startswith('decay')]
    else:
        names = {
            'linear': ('slope', 'intercept'),
            'logistic': ('midpoint', 'hill'),
            'dose_response': ('midpoint', 'hill'),
            'boltzmann': ('midpoint', 'width'),
            'trend_power': ('exponent',),
            'trend_exp': ('rate',),
            'trend_piece2': ('slope', 'breakpoint'),
            'trend_piece3': ('slope', 'breakpoint', 'breakpoint2'),
        }.get(preset, tuple(parameters) if len(parameters) <= 3 else ())
        if not preset or (not names and not preset.startswith('smoothing_spline_')):
            fields.add('equation')
    fields.update('parameter:' + name for name in names if name in parameters)
    return fields


def fit_rows(record,language='zh'):
    from tailor.fit_results import parameter_label, record_features, record_weight_mode
    from tailor.analysis_units import parameter_unit
    from tailor.text_layout import plain_text
    cfg, stats = record['settings'], record['statistics']
    domain = '全部有效数据' if not cfg['use_domain'] else f"{value_text(cfg['domain'][0])} ≤ X ≤ {value_text(cfg['domain'][1])}"
    constrained = cfg.get("linear_intercept") is not None and not stats["nvarys"]
    status = '直线已由约束确定' if constrained else '拟合完成'
    rows = [
        ('model','拟合模型',record['title']),
        ('equation','拟合方程',plain_text(record['expression'])),
        ('source','数据来源',f"{record['x_name']} → {record['y_name']}"),
        ('range','拟合范围',domain),
        ('status','结果状态','源数据已改变，需重新拟合' if record['stale'] else status),
        ('created','完成时间',record['created']),
        ('n','有效点数',value_text(stats['ndata'])),
    ]
    if cfg.get("linear_point") is not None:
        x, y = cfg["linear_point"]
        rows.append(("linear_point", "强制过点", f"({value_text(x)}, {value_text(y)})"))
    if cfg.get("linear_intercept") is not None:
        axis, value = cfg["linear_intercept"]
        rows.append(("linear_intercept_" + axis,
                     "固定横轴截距" if axis == "x" else "固定纵轴截距", value_text(value)))
    if cfg.get("linear_slope") is not None:
        rows.append(("linear_slope", "固定斜率", value_text(cfg["linear_slope"])))
    for key, parameter in record['parameters'].items():
        unit = parameter.get('unit',parameter_unit(cfg['preset'],key,record['units']))
        value = f"{value_text(parameter['value'])} ± {value_text(parameter['stderr'])}"
        if unit:
            value += ' ' + unit
        if parameter.get('expr'):
            value += '（约束派生）'
        elif not parameter['vary']:
            value += '（固定）'
        label = parameter_label(key, cfg['preset'])
        if key == 'amplitude' and cfg['preset'] in {'sine', 'damped_sine'}:
            label = '拟合' + label
        rows.append(('parameter:'+key,label,value))
    for key,label in [('r2','R²'),('adjusted_r2','调整 R²'),('rmse','RMSE'),('sse','残差平方和'),('nvarys','自由参数')]:
        unit = record['units'].get('y') if key == 'rmse' else None
        value = value_text(stats.get(key))
        rows.append((key,label,value + (' '+unit if unit else '')))
    weight_mode = record_weight_mode(record)
    weighted = weight_mode != 'none'
    variance=value_text(record['redchi'])
    if not weighted and record['units'].get('y'):
        variance+=' '+record['units']['y']+'²'
    rows += [('weight','拟合权重', {
                 'instrumental': '使用 Y 误差加权', 'direct': '直接权重列',
                 'xy': 'X/Y 误差正交距离回归', 'none': '未加权',
             }[weight_mode]),
             ('dof','自由度',value_text(stats['ndata']-stats['nvarys'])),
             ('redchi','约化 χ²' if weighted else '残差方差',variance),
             ('evaluations','评估次数',value_text(record['nfev'])),
             ('message','收敛信息',str(record.get('message','—')))]
    if record.get('x_extent'):
        low, high = record['x_extent']
        unit = record['units'].get('x')
        rows.append(('x_extent', '实际参与拟合的 X', f'{value_text(low)}–{value_text(high)}'
                     + (f' {unit}' if unit else '')))
    if record.get('source_rows') is not None:
        rows.append(('source_rows', '工作表行数', value_text(record['source_rows'])))
    options = cfg.get('fit_options', {})
    if options.get('rows'):
        first, last = options['rows']
        rows.append(('selected_rows', '按行筛选', f'{first}–{last}' if last is not None else f'≥ {first}'))
    if options.get('batch_mode'):
        rows.append(('batch_mode', '批量拟合方式',
                     {'independent': '独立拟合', 'shared': '共享参数', 'concatenate': '合并数据'}
                     .get(options['batch_mode'], options['batch_mode'])))
    features = record_features(record)
    for key,value in features.items():
        unit=parameter_unit(cfg['preset'],key,record['units'])
        rows.append(('feature:'+key,parameter_label(key),value_text(value)+(' '+unit if unit else '')))
    priorities = {key: i for i, key in enumerate(
        ("model", "equation", "source", "status", "n", "x_extent", "r2", "rmse",
         "parameter:amplitude", "feature:peak_to_peak", "feature:envelope_span_at_origin")
    )}
    rows.sort(key=lambda row: priorities.get(row[0], len(priorities)))
    checked = _core_fit_fields(record, features)
    rows = [(key, label, value, key in checked) for key, label, value in rows]
    if language=='en':
        from tailor.result_language import fit_rows_english
        return fit_rows_english(rows,record)
    return rows


def processing_rows(tab,language='zh'):
    from tailor.column_analysis import STATISTICS
    from tailor.column_titles import display
    rows=[]
    for line in tab.details.text().splitlines():
        if '：' in line:
            label,value=line.split('：',1)
            chosen=label!='状态' and (label!='方法' or value!=tab.record['recipe']['title'])
            rows.append(('context:'+label,label,value or '—',chosen))
    metric_names=set(STATISTICS.values())|{'积分','斜率','截距','R²','斜率标准误','起点X','终点X','有效点数'}
    for sheet,key,slot,*_ in tab.record['outputs']:
        metadata=sheet.model.column_metadata(list(sheet.model.columnLabels()).index(key))
        source=json.loads(metadata.get('source') or '{}')
        label=slot.split(':',2)[-1]
        scalar=source.get('scalar',source.get('type')=='statistics' or label in metric_names)
        title=display(sheet.model,key)
        unit=metadata.get('unit','')
        values=sheet.model.data_model.get_column(key)
        text=value_text(values[0] if len(values) else None) if scalar else title
        if scalar and unit:
            text+=' '+unit
        rows.append(('output:'+key,title if scalar else '结果列',text,scalar))
        counts=source.get('counts',{})
        if counts:
            text='；'.join(label+' '+str(counts.get(k,'—')) for k,label in [('valid','有效'),('missing','缺失'),('excluded','排除')])
            rows.append(('counts:'+key,title+' · 计数',text,False))
    if language=='en':
        from tailor.result_language import processing_rows_english
        return processing_rows_english(rows,tab)
    return rows


def processing_method_title(method):
    from tailor.column_analysis import PREPROCESS,MATHEMATICS,SIGNALS,REGIONS
    from tailor.envelope_analysis import ENVELOPES
    names={key:title for title,key in [*PREPROCESS,*MATHEMATICS,*SIGNALS,*REGIONS,*ENVELOPES]}
    names.update(statistics='描述统计',replicate='重复测量',replicates='重复测量')
    return names.get(method,method)


def _compact_fit_image(rows, language):
    width, padding, row_top, row_height = 346, 14, 39, 23
    body = QtGui.QFont(QtWidgets.QApplication.font())
    body.setPixelSize(16)
    body.setWeight(QtGui.QFont.Weight.Normal)
    value_font = QtGui.QFont(body)
    value_font.setWeight(QtGui.QFont.Weight.DemiBold)
    title = QtGui.QFont(value_font)
    title.setPixelSize(19)
    title.setBold(True)
    metrics = QtGui.QFontMetricsF(body)
    label_width = min(142, max(104, math.ceil(max(metrics.horizontalAdvance(label) for label, _ in rows)) + 10))
    columns = (padding, padding + label_width)
    widths = (label_width - 10, width - columns[1] - padding)
    documents = []
    for row in rows:
        docs = []
        for text, font, column_width in zip(row, (body, value_font), widths, strict=True):
            doc = QtGui.QTextDocument()
            doc.setDocumentMargin(0)
            doc.setDefaultFont(font)
            doc.setPlainText(text)
            doc.setTextWidth(column_width)
            docs.append(doc)
        height = max(row_height, math.ceil(max(doc.size().height() for doc in docs)) + 2)
        documents.append((docs, height))
    height = row_top + sum(h for _, h in documents) + 8
    if height > 10000:
        raise ValueError('所选信息过长，请减少勾选项后分次添加。')

    chart = QtGui.QImage(width * 2, height * 2, QtGui.QImage.Format_ARGB32_Premultiplied)
    chart.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(chart)
    painter.scale(2, 2)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtGui.QColor('#d2dce7'))
    painter.setBrush(QtGui.QColor('#ffffff'))
    painter.drawRoundedRect(QtCore.QRectF(.5, .5, width - 1, height - 1), 8, 8)
    painter.drawLine(QtCore.QLineF(12, 35, width - 12, 35))
    painter.setFont(title)
    painter.setPen(QtGui.QColor('#236399'))
    painter.drawText(QtCore.QRectF(padding, 3, width - 2 * padding, 31), QtCore.Qt.AlignVCenter,
                     'Fit results' if language == 'en' else '拟合结果')
    contexts = []
    for color in ('#4d6177', '#192d41'):
        context = QtGui.QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QtGui.QPalette.Text, QtGui.QColor(color))
        contexts.append(context)
    y = row_top
    for index, (docs, h) in enumerate(documents):
        if index % 2 == 0:
            painter.fillRect(QtCore.QRectF(8, y, width - 16, h), QtGui.QColor('#f3f7fb'))
        for doc, x, context in zip(docs, columns, contexts, strict=True):
            painter.save()
            painter.translate(x, y + (h - doc.size().height()) / 2)
            doc.documentLayout().draw(painter, context)
            painter.restore()
        y += h
    painter.end()
    return chart


class ResultInformation(QtWidgets.QTableWidget):
    informationChanged=QtCore.Signal()
    def __init__(self, kind, parent=None):
        super().__init__(0,2,parent)
        self.kind=kind
        self.language='zh'
        self.provider=None
        self.choices={}
        self.rows=[]
        self.groups = ()
        self.open_groups = set()
        self.row_items = {}
        self.setHorizontalHeaderLabels(['图中信息','内容'])
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self.setWordWrap(True)
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(0,QtWidgets.QHeaderView.Interactive)
        self.horizontalHeader().setSectionResizeMode(1,QtWidgets.QHeaderView.Stretch)
        self.setColumnWidth(0,190)
        self.itemChanged.connect(self.changed)
        self.setMinimumHeight(240)

    def set_language(self,language):
        self.language='en' if language=='en' else 'zh'
        self.setHorizontalHeaderLabels(['Graph information','Value'] if self.language=='en' else ['图中信息','内容'])
        if self.provider is not None:self.set_rows(self.provider(self.language))

    def changed(self,item):
        if item.column() == 0 and item.data(QtCore.Qt.UserRole) is not None:
            before=dict(self.choices)
            self.choices[item.data(QtCore.Qt.UserRole)]=item.checkState()==QtCore.Qt.Checked
            owner=getattr(self,'owner',None)
            if owner is not None and before!=self.choices:
                from tailor.spreadsheet_model import Edit
                import shiboken6
                ref=weakref.ref(self)
                def apply(choices):
                    target=ref()
                    if target is not None and shiboken6.isValid(target):
                        target.choices=dict(choices);target.set_rows(target.rows)
                after=dict(self.choices)
                sheets=owner.get_data_sheets()
                if sheets:
                    sheets[0].model._record(Edit('结果信息选择',lambda:apply(before),lambda:apply(after),4096))
            self.informationChanged.emit()

    def set_rows(self, rows):
        rows = list(rows)
        if rows == self.rows and self.row_items:
            changed = False
            with QtCore.QSignalBlocker(self):
                for key, _, _, default in rows:
                    state = QtCore.Qt.Checked if self.choices.get(key, default) else QtCore.Qt.Unchecked
                    item = self.row_items[key]
                    if item.checkState() != state:
                        item.setCheckState(state)
                        changed = True
            if changed:
                self.informationChanged.emit()
            return
        self.rows = rows
        self.row_items.clear()
        groups = [[] for _ in self.groups]
        primary = []
        for row in rows:
            index = next((i for i, (_, _, includes) in enumerate(self.groups) if includes(row[0])), None)
            (primary if index is None else groups[index]).append(row)

        with QtCore.QSignalBlocker(self):
            self.clearSpans()
            self.setRowCount(0)
            self.setRowCount(len(rows) + sum(bool(group) for group in groups))

            def add_row(row, entry):
                key, label, value, default = entry
                name = QtWidgets.QTableWidgetItem(label)
                name.setData(QtCore.Qt.UserRole, key)
                name.setFlags(name.flags() | QtCore.Qt.ItemIsUserCheckable)
                name.setCheckState(QtCore.Qt.Checked if self.choices.get(key, default) else QtCore.Qt.Unchecked)
                content = QtWidgets.QTableWidgetItem(str(value))
                if self.kind == "拟合结果":
                    note = None
                    if key.startswith("parameter:"):
                        note = ("Fitted value ± standard error" if self.language == "en" else "拟合值 ± 标准误")
                    elif key == "feature:peak_to_peak":
                        note = ("Theoretical peak-to-peak equals 2 × |A|."
                                if self.language == "en" else "理论峰峰值等于 2 × |拟合振幅 A|。")
                    if note:
                        name.setToolTip(note)
                        content.setToolTip(note)
                self.setItem(row, 0, name)
                self.setItem(row, 1, content)
                self.row_items[key] = name

            row = 0
            for entry in primary:
                add_row(row, entry)
                row += 1
            for index, entries in enumerate(groups):
                if not entries:
                    continue
                zh, en, _ = self.groups[index]
                button = QtWidgets.QToolButton(self)
                button.setText(en if self.language == "en" else zh)
                button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
                self.setSpan(row, 0, 1, 2)
                self.setCellWidget(row, 0, button)
                row += 1
                first = row
                for entry in entries:
                    add_row(row, entry)
                    row += 1
                button.clicked.connect(
                    lambda checked=False, i=index, begin=first, end=row, b=button:
                    self.set_group_visibility(i, begin, end, b, i not in self.open_groups)
                )
                self.set_group_visibility(index, first, row, button, index in self.open_groups)
            self.resizeRowsToContents()
        self.fit_visible_rows()
        self.informationChanged.emit()

    def set_group_visibility(self, index, first, end, button, opened):
        if opened:
            self.open_groups.add(index)
        else:
            self.open_groups.discard(index)
        button.setArrowType(QtCore.Qt.DownArrow if opened else QtCore.Qt.RightArrow)
        for row in range(first, end):
            self.setRowHidden(row, not opened)
        if not self.signalsBlocked():
            self.resizeRowsToContents()
            self.fit_visible_rows()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width() and self.groups:
            self.resizeRowsToContents()
            self.fit_visible_rows()

    def fit_visible_rows(self):
        if self.groups:
            header = self.horizontalHeader().height()
            rows = self.verticalHeader().length()
            self.setFixedHeight(header + rows + 2 * self.frameWidth())

    def selected_rows(self):
        return [(label, str(value)) for key, label, value, _ in self.rows
                if self.row_items[key].checkState() == QtCore.Qt.Checked]

    def image(self):
        rows=self.selected_rows()
        if not rows:
            raise ValueError('请先勾选要添加到图中的信息。')
        if self.kind == '拟合结果':
            if self.language == 'zh':
                rows = [(label.removesuffix(' FWHM'), value) for label, value in rows]
            return _compact_fit_image(rows, self.language)
        width=640
        font=QtGui.QFont(QtWidgets.QApplication.font());font.setPointSize(12);font.setBold(False)
        documents=[]
        for label,value in rows:
            left,right=QtGui.QTextDocument(),QtGui.QTextDocument()
            for doc,text,w in [(left,label,175),(right,value,405)]:
                doc.setDefaultFont(font);doc.setDocumentMargin(0)
                doc.setPlainText(text);doc.setTextWidth(w)
            documents.append((left,right,max(32,int(max(left.size().height(),right.size().height()))+16)))
        height=74+sum(row[2] for row in documents)+16
        if height>10000:
            raise ValueError('所选信息过长，请减少勾选项后分次添加。')
        result=QtGui.QImage(width*2,height*2,QtGui.QImage.Format_ARGB32_Premultiplied)
        result.fill(QtCore.Qt.transparent)
        painter=QtGui.QPainter(result);painter.scale(2,2)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtGui.QPen(QtGui.QColor('#d5dfea'),1))
        painter.setBrush(QtGui.QColor('#ffffff'));painter.drawRoundedRect(QtCore.QRectF(.5,.5,width-1,height-1),14,14)
        painter.setPen(QtCore.Qt.NoPen);painter.setBrush(QtGui.QColor('#f3edfb'))
        painter.drawRoundedRect(QtCore.QRectF(12,12,width-24,46),9,9)
        title=QtGui.QFont(font);title.setPointSize(15);title.setBold(True)
        painter.setFont(title);painter.setPen(QtGui.QColor('#8b5ac5'))
        title_text='Processing results' if self.kind=='处理结果' and self.language=='en' else self.kind
        painter.drawText(QtCore.QRectF(28,12,width-56,46),QtCore.Qt.AlignVCenter,title_text)
        y=70
        for index,(left,right,h) in enumerate(documents):
            if index%2==0:
                painter.fillRect(QtCore.QRectF(16,y,width-32,h),QtGui.QColor('#f6f8fc'))
            for doc,x,foreground in [(left,28,'#596d87'),(right,215,'#27364a')]:
                painter.save();painter.translate(x,y+8)
                context=QtGui.QAbstractTextDocumentLayout.PaintContext()
                context.palette.setColor(QtGui.QPalette.Text,QtGui.QColor(foreground))
                doc.documentLayout().draw(painter,context);painter.restore()
            y+=h
        painter.end()
        return result


def graph_documents(owner):
    return [doc for doc in [owner.ui.tabWidget.widget(i) for i in range(owner.ui.tabWidget.count())]
            if hasattr(doc,'presentation') and not getattr(doc,'_hidden_curve_source',False)
            and not hasattr(doc,'_inset_parent')]


def add_image_to_graph(owner,graph,information):
    advanced=getattr(graph,'advanced_view',None)
    if advanced is not None and advanced.cfg.get('kind')=='3d':
        raise ValueError('当前三维图不支持图片标注，请选择普通图、柱状图或组图。')
    native=getattr(advanced,'native',None)
    target=native.current() if native is not None else graph
    if target is None:
        raise ValueError('请先显示目标图后再添加结果信息。')
    image=information.image()
    data=QtCore.QByteArray();buffer=QtCore.QBuffer(data);buffer.open(QtCore.QIODevice.WriteOnly)
    if not image.save(buffer,'PNG'):
        raise ValueError('无法生成结果信息图片。')
    buffer.close()
    annotations=target.annotations
    annotations._new_image_data=base64.b64encode(bytes(data)).decode('ascii')
    try:
        view=target.ui.plot_widget.viewport()
        aspect=image.height()/image.width()*max(1,view.width())/max(1,view.height())
        width=min(.42,.65/max(aspect,1e-9));height=width*aspect
        key=annotations.add('image','canvas',[.97-width,.97-height,.97,.97])
    finally:
        del annotations._new_image_data
    if hasattr(owner,'projects'):
        owner.projects.activate(owner)
    owner.ui.tabWidget.setCurrentWidget(graph)
    mode=getattr(owner,'window_mode',None)
    if mode and mode.enabled and not getattr(graph,'advanced_view',None):
        mode.show(graph)
    return key
