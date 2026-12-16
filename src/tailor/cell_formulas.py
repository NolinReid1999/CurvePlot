"""Small Excel-style arithmetic grammar; references bind to stable column IDs.

The evaluator accepts only arithmetic and the explicitly supported functions.
"""
import ast
import copy
import math
import operator
import re
from collections import defaultdict, deque
from decimal import Decimal, ROUND_HALF_UP, localcontext
from numbers import Real

import numpy as np

CELL = r'(\$?)([A-Za-z]+)(\$?)([1-9][0-9]*)'
ADDRESS = re.compile(rf'(?<![\w.]){CELL}(?![\w.])')
REFERENCE = re.compile(rf'(?<![\w.]){CELL}(?:\s*:\s*{CELL})?(?![\w.])')
TOKEN = re.compile(r'\b_(?:r|a)\d+\b')
FUNCTIONS = ("SUM", "AVERAGE", "MIN", "MAX", "COUNT", "ROUND", "ABS")
BINARY = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul,
          ast.Div:operator.truediv, ast.Pow:operator.pow, ast.Mod:operator.mod}


def compile_formula(text, data):
    text = str(text).strip()
    if len(text)>512 or not text.startswith('='):raise ValueError('公式必须以 = 开头且不超过512字符。')
    refs, anchors, ranges = {}, {}, {}

    def address(column_anchor, letters, row_anchor, digits):
        column=0
        for letter in letters.upper():column=column*26+ord(letter)-64
        row = int(digits)
        name=f'_r{len(refs)}'
        refs[name]=[data.get_column_label(column-1) if column <= data.num_columns() else "", row-1]
        if column_anchor or row_anchor:
            anchors[name] = column_anchor + ":" + row_anchor
        return name

    def reference(match):
        if text[1:][match.end():].lstrip().startswith("("):
            return match[0]
        first = address(*match.groups()[:4])
        if match[5] is None:
            return first
        name = f"_a{len(ranges)}"
        ranges[name] = [first, address(*match.groups()[4:])]
        return name

    expression = REFERENCE.sub(reference, text[1:]).strip().replace('^','**')
    expression = re.sub(r'\b([A-Za-z]+)(?=\s*\()', lambda match: match[0].upper(), expression)
    record={'expression':expression,'refs':refs}
    if anchors:
        record["anchors"] = anchors
    if ranges:
        record["ranges"] = ranges
    validate_record(record)
    return record


def validate_record(record):
    if not isinstance(record,dict) or set(record)-{'expression','refs','anchors','ranges'} or not {'expression','refs'} <= record.keys():
        raise ValueError('无效的单元格公式记录。')
    expression,refs=record['expression'],record['refs']
    if not isinstance(expression,str) or len(expression)>2048 or not isinstance(refs,dict) or len(refs)>128:raise ValueError('公式过于复杂。')
    for name,ref in refs.items():
        if not re.fullmatch(r'_r\d+',name) or not isinstance(ref,list) or len(ref)!=2 or not isinstance(ref[0],str) or type(ref[1]) is not int:raise ValueError('无效的公式引用。')
    anchors, ranges = record.get("anchors", {}), record.get("ranges", {})
    if (not isinstance(anchors, dict) or not isinstance(ranges, dict)
        or any(name not in refs or not isinstance(flags, str) or flags not in {"$:", ":$", "$:$"}
               for name, flags in anchors.items())
        or any(not re.fullmatch(r"_a\d+", name) or not isinstance(ends, list)
               or len(ends) != 2 or any(not isinstance(end, str) or end not in refs for end in ends)
               for name, ends in ranges.items())):
        raise ValueError("无效的公式选区。")
    try:tree=ast.parse(expression,mode='eval')
    except (SyntaxError,RecursionError) as error:raise ValueError('无效的公式语法。') from error
    if sum(1 for _ in ast.walk(tree))>128:raise ValueError('公式过于复杂。')
    allowed=(ast.Expression,ast.BinOp,ast.UnaryOp,ast.Constant,ast.Name,ast.Load,ast.Call,
             ast.UAdd,ast.USub,*BINARY)
    names = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    for node in ast.walk(tree):
        if not isinstance(node,allowed):raise ValueError('仅支持单元格引用、数字、括号及 + - * / ^ % 运算。')
        if isinstance(node,ast.Constant) and (type(node.value) not in (int,float) or not math.isfinite(float(node.value))):raise ValueError('公式只能使用有限数值。')
        if isinstance(node, ast.Call) and (
            not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords
        ):
            raise ValueError("不支持此函数。")
        if isinstance(node,ast.Name) and node.id not in refs and node.id not in ranges and id(node) not in names:
            raise ValueError('无效的单元格引用。')
    return record


def formula_text(record, data):
    from tailor.column_titles import letters
    columns = {label: index for index, label in enumerate(data._data.columns)}
    ranges = record.get("ranges", {})
    anchors = record.get("anchors", {})

    def address(name):
        label, row = record["refs"][name]
        if label not in columns or not 0 <= row < len(data._data):
            return "#REF!"
        locked_column, locked_row = anchors.get(name, ":").split(":")
        return f"{locked_column}{letters(columns[label])}{locked_row}{row+1}"

    def replace(match):
        name = match[0]
        return ":".join(map(address, ranges[name])) if name in ranges else address(name)

    return '='+TOKEN.sub(replace,record['expression']).replace('**','^')


def shifted_formula(record, data, rows, columns):
    result = copy.deepcopy(record)
    positions = {label: index for index, label in enumerate(data._data.columns)}
    anchors = record.get("anchors", {})
    for name, ref in result["refs"].items():
        label, row = ref
        lock_column, lock_row = anchors.get(name, ":").split(":")
        if label in positions and not lock_column:
            position = positions[label] + columns
            ref[0] = data.get_column_label(position) if 0 <= position < data.num_columns() else ""
        if row >= 0 and not lock_row:
            ref[1] = row + rows
    return result


ERROR_DETAILS = {
    "#DIV/0!": "除数为 0", "#REF!": "引用地址无效",
    "#CYCLE!": "循环引用", "#NUM!": "结果超出数值范围",
    "#VALUE!": "输入值或函数参数有误",
}


def key(label,row):return f'{label}:{row}'


def clear_block(data,row,col,height,width):
    labels=set(data._data.columns[col:col+width])
    for identity in list(data._cell_formulas):
        label,r=identity.rsplit(':',1)
        if label in labels and row<=int(r)<row+height:del data._cell_formulas[identity]


def remap_rows(data,mapping):
    records={}
    for identity,value in data._cell_formulas.items():
        label,r=identity.rsplit(':',1)
        if int(r) not in mapping:continue
        record=copy.deepcopy(value)
        for ref in record['refs'].values():ref[1]=mapping.get(ref[1],-1)
        records[key(label,mapping[int(r)])]=record
    data._cell_formulas=records


def affected_cells(data, changed, positions):
    top, left, height, width = changed
    affected = set()
    dependents = defaultdict(list)
    for identity, record in data._cell_formulas.items():
        column, row = identity.rsplit(":", 1)
        row, column = int(row), positions[column]
        if top <= row < top+height and left <= column < left+width:
            affected.add(identity)
        refs = record["refs"]
        rectangles = []
        range_names = set()
        for first, last in record.get("ranges", {}).values():
            range_names.update((first, last))
            a, r = refs[first]
            b, s = refs[last]
            if a in positions and b in positions:
                lo, hi = sorted((positions[a], positions[b]))
                rectangles.append((lo, hi, min(r, s), max(r, s)))
        rectangles.extend((positions[label], positions[label], r, r)
                          for name, (label, r) in refs.items()
                          if name not in range_names and label in positions)
        for low, high, first, last in rectangles:
            if low < left+width and high >= left and first < top+height and last >= top:
                affected.add(identity)
            for position in range(low, high+1):
                dependents[position].append((first, last, identity))
    queue = deque(affected)
    while queue:
        column, row = queue.popleft().rsplit(":", 1)
        for first, last, identity in dependents[positions[column]]:
            if identity not in affected and first <= int(row) <= last:
                affected.add(identity)
                queue.append(identity)
    return affected


def recalculate(data, *, changed=None):
    active = set()
    data._cell_formulas={k:v for k,v in data._cell_formulas.items() if k.rsplit(':',1)[0] in data._data.columns}
    positions = {label: index for index, label in enumerate(data._data.columns)}
    formula_columns = {identity.rsplit(":", 1)[0] for identity in data._cell_formulas}
    pending = (affected_cells(data, changed, positions)
               if changed is not None and not data._calculated_column_expression else set(data._cell_formulas))
    done = set(data._cell_formulas) - pending
    data._cell_errors = {identity: error for identity, error in data._cell_errors.items() if identity in done}

    def values_in_range(ends, refs):
        (left, first), (right, last) = (refs[end] for end in ends)
        if (left not in positions or right not in positions
            or min(first, last) < 0 or max(first, last) >= len(data._data)):
            raise ValueError("#REF!")
        low, high = sorted((positions[left], positions[right]))
        first, last = sorted((first, last))
        for label in data._data.columns[low:high+1]:
            source = data._data[label].iloc[first:last+1]
            if data.is_calculated_column(label) or label in formula_columns:
                for row in source.index:
                    value = cell(label, row, raw=True)
                    if isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value):
                        yield float(value)
            elif source.dtype.kind in "iuf":
                values = source.to_numpy(dtype=float, na_value=np.nan)
                yield from values[np.isfinite(values)]
            else:
                yield from (float(value) for value in source
                            if isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value))

    def evaluate(node, record):
        refs, ranges = record["refs"], record.get("ranges", {})
        if isinstance(node,ast.Expression):return evaluate(node.body,record)
        if isinstance(node,ast.Constant):return float(node.value)
        if isinstance(node,ast.Name):
            if node.id in ranges:
                raise ValueError("#VALUE!")
            label,row=refs[node.id]
            return cell(label,row)
        if isinstance(node,ast.UnaryOp):
            value=evaluate(node.operand,record)
            return -value if isinstance(node.op,ast.USub) else value
        if isinstance(node,ast.BinOp):
            a,b=evaluate(node.left,record),evaluate(node.right,record)
            if isinstance(node.op,ast.Pow) and abs(b)>100:raise ValueError('#NUM!')
            value=BINARY[type(node.op)](a,b)
            if isinstance(value,complex) or not math.isfinite(value):raise ValueError('#NUM!')
            return value
        if isinstance(node, ast.Call):
            name = node.func.id
            if name in {"ROUND", "ABS"}:
                if len(node.args) != (2 if name == "ROUND" else 1):
                    raise ValueError("#VALUE!")
                arguments = [evaluate(arg, record) for arg in node.args]
                if name == "ABS":
                    return abs(arguments[0])
                value, digits = arguments
                digits = int(digits)
                if abs(digits) > 308:
                    raise ValueError("#NUM!")
                with localcontext() as context:
                    context.prec = 650
                    return float(Decimal(str(value)).quantize(Decimal(f"1e{-digits}"), rounding=ROUND_HALF_UP))
            if not node.args:
                raise ValueError("#VALUE!")
            count, total, lowest, highest = 0, 0., None, None
            for argument in node.args:
                if isinstance(argument, ast.Name) and argument.id in ranges:
                    values = values_in_range(ranges[argument.id], refs)
                elif isinstance(argument, ast.Name):
                    value = cell(*refs[argument.id], raw=True)
                    values = [value] if isinstance(value, Real) and math.isfinite(value) else []
                else:
                    values = [evaluate(argument, record)]
                for value in values:
                    value = float(value)
                    count += 1
                    total += value
                    lowest = value if lowest is None else min(lowest, value)
                    highest = value if highest is None else max(highest, value)
            if name == "AVERAGE":
                return total / count
            return {"COUNT": count, "SUM": total, "MIN": lowest or 0., "MAX": highest or 0.}[name]
        raise ValueError('#VALUE!')
    def column(label):
        token=('column',label)
        if token in done:return
        if token in active:raise ValueError('#CYCLE!')
        active.add(token)
        try:
            from tailor.cst_names import get_variable_names
            for dependency in get_variable_names(data._calculated_column_expression[label]):
                if dependency not in data._data.columns:continue
                if data.is_calculated_column(dependency):column(dependency)
                for identity in data._cell_formulas:
                    col,row=identity.rsplit(':',1)
                    if col==dependency:cell(col,int(row))
            data.recalculate_column(label)
            done.add(token)
        finally:active.discard(token)
    def cell(label,row,raw=False):
        if label not in data._data.columns or not 0<=row<len(data._data):raise ValueError('#REF!')
        identity=key(label,row)
        if identity in data._cell_errors:raise ValueError(data._cell_errors[identity])
        if data.is_calculated_column(label):column(label)
        if identity in data._cell_formulas and identity not in done:
            if identity in active:raise ValueError('#CYCLE!')
            active.add(identity)
            try:
                record=data._cell_formulas[identity]
                result=evaluate(ast.parse(record['expression'],mode='eval'),record)
                if not math.isfinite(result):raise ValueError('#NUM!')
                data._data.at[row,label]=result
                done.add(identity)
            except (ValueError,TypeError,OverflowError,ZeroDivisionError,RecursionError) as error:
                message='#DIV/0!' if isinstance(error,ZeroDivisionError) else str(error) if str(error).startswith('#') else '#VALUE!'
                data._cell_errors[identity]=message
                data._data.at[row,label]=np.nan
                raise ValueError(message) from error
            finally:active.discard(identity)
        value=data._data.at[row,label]
        # Excel treats an empty numeric input as zero.
        return (value if raw else
                0. if value is None or (isinstance(value,(float,np.floating)) and np.isnan(value)) else float(value))
    for identity in pending:
        label,row=identity.rsplit(':',1)
        try:cell(label,int(row))
        except (ValueError,TypeError,RecursionError):pass
    for label in data._calculated_column_expression:
        try:column(label)
        except (ValueError,RecursionError):
            data._data[label]=np.nan;data._is_calculated_column_valid[label]=False
