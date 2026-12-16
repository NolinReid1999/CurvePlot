"""Order the scrollable cards inside each existing inspector page."""

import json

PROCESS_GROUPS = (
    ("描述统计", "描述统计"), ("基础数学", "基础数学"), ("平滑与校正", "平滑与校正"),
    ("交互区域分析", "交互区域分析"), ("信号分析", "信号分析"), ("包络", "包络"),
    ("重复测量", "重复测量"), ("处理", "处理结果"), ("详情", "详情"),
)
ADVANCED_GROUPS = (
    "高级绘图", "柱状图设置", "三维图设置", "组图设置", "子图布局", "字体与线条", "图形模板",
)

# The processing category selector lives in its fixed header. Move the
# categories' cards without altering which one the selector displays.
PAGES = {
    ("table", "导入与绘图"): ("导入与导出", "列操作", "单元格属性", "绘图", "公式与定位", "选区操作", "定位"),
    ("table", "处理"): PROCESS_GROUPS,
    ("table", "高级"): ADVANCED_GROUPS,
    ("plot", "图形"): ("曲线", "图例", "图形边距", "选择数据点", "添加标注", "局部放大", "位置与坐标"),
    ("plot", "坐标轴"): ("标题与轴线", "刻度格式", "高级刻度格式", "范围与比例", "网格",
                     "曲线所属坐标轴", "坐标类型与自定义刻度", "断轴"),
    ("plot", "计算"): ("点参考", "线参考", "线宽／斜率计算"),
    ("plot", "拟合"): ("拟合函数", "拟合范围", "参数与执行", "拟合结果", "置信带与预测带", "误差棒", "趋势线"),
    ("plot", "处理"): PROCESS_GROUPS,
    ("plot", "高级"): ADVANCED_GROUPS[1:],
    ("plot", "导出"): ("导出叠加图", "导出拟合结果", "导出数据", "保存工程"),
}
ORDER_KEY = "inspector/group_order"


def groups(scope, page):
    return dict(item if isinstance(item, tuple) else (item, item) for item in PAGES[(scope, page)])


def stored_orders():
    from tailor.app_preferences import preferences

    try:
        value = json.loads(preferences().get(ORDER_KEY))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def order_for(scope, page, *, defaults=False):
    available = groups(scope, page)
    data = stored_orders()
    stored = data.get(f"{scope}/{page}")
    if (scope, page) == ("table", "导入与绘图"):
        old_columns = data.get("table/列偏好")
        if isinstance(old_columns, list) or (isinstance(stored, list) and
                all(item in ("导入与导出", "绘图") for item in stored)):
            order = list(available)
            for old_order, family in (
                (stored, ("导入与导出", "绘图")),
                (old_columns, ("列操作", "单元格属性", "定位")),
            ):
                if not isinstance(old_order, list):
                    continue
                arranged = iter(dict.fromkeys([item for item in old_order if item in family] + list(family)))
                order = [next(arranged) if item in family else item for item in order]
            return order
    if not isinstance(stored, list):
        return list(available) if defaults else []
    return list(dict.fromkeys([item for item in stored if isinstance(item, str) and item in available]
                              + list(available)))


def save_order(scope, page, order=None):
    from tailor.app_preferences import preferences

    data = stored_orders()
    key = f"{scope}/{page}"
    if key == "table/导入与绘图":
        data.pop("table/列偏好", None)
    if order is None:
        data.pop(key, None)
    else:
        data[key] = list(order)
    preferences().set(ORDER_KEY, json.dumps(data, ensure_ascii=False))
