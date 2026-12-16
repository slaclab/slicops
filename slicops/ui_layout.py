"""Display layout

:copyright: Copyright (c) 2025 The Board of Trustees of the Leland Stanford Junior University, through SLAC National Accelerator Laboratory (subject to receipt of any required approvals from the U.S. Dept. of Energy).  All Rights Reserved.
:license: http://github.com/slaclab/slicops/LICENSE
"""

from pykern.pkcollections import PKDict
from pykern.pkdebug import pkdc, pkdlog, pkdp, pkdexc
import copy


class UILayout:

    def __init__(self, rows, ctx):
        self._errors = []
        self._path = []
        self._ctx = ctx
        r = self._recurse("row", rows, True)
        if self._errors:
            raise ValueError("\n".join(self._errors))
        # TODO(robnagler) this is irregular. Each level should have a layout to
        # dispatch from. rows should have an attributed rows
        self.rows = r
        delattr(self, "_ctx")
        delattr(self, "_errors")
        delattr(self, "_path")

    def _error(self, msg):
        def _path():
            for p in self._path:
                rv = p.op
                if p.index is not None:
                    rv += str(p.index)
                yield rv

        if v := self._path[-1].value:
            if isinstance(v, dict):
                v = "keys=" + " ".join(v.keys())
            else:
                v = str(v)
            # can be long so truncate
            v = " value=" + v[:50]
        else:
            v = ""
        self._errors.append(".".join(_path()) + v + " " + msg)
        return None

    def _op_cell(self, value):
        if value not in self._ctx.fields:
            return self._error("field not found")
        return PKDict(field=value, layout="cell")

    def _op_col(self, value):
        if c := value.pkdel("css"):
            c = self._recurse("css", c)
        else:
            self._error("no css")
        if r := value.pkdel("rows"):
            r = self._recurse("row", r, True)
        if value:
            self._error("expecting css or rows")
        return PKDict(css=c, rows=r, layout="col")

    def _op_css(self, value):
        # TODO(robnagler) validate
        return value

    def _op_label(self, value):
        return value

    def _op_row(self, value):
        def _row(layout, values):
            if layout == "section":
                return self._op_section(values)
            if layout == "cell_group":
                op = "cell"
            elif layout == "cols":
                op = "col"
            else:
                return None
            return PKDict({f"{op}s": self._recurse(op, values, True), "layout": layout})

        if isinstance(value, str):
            # Different here, because don't have the container layout
            return self._recurse("cell", value)
        if not isinstance(value, dict):
            return self._error("must be a field name, cols, cell_group, or section")
        k = tuple(value.keys())
        if len(k) == 1 and (rv := _row(k[0], value[k[0]])):
            return rv
        return self._error("must be cols, cell_group, or section")

    def _op_section(self, value):
        if not isinstance(value, dict):
            return self._error("section must be a dict with label and rows")
        value = PKDict(value)
        if l := value.pkdel("label"):
            l = self._recurse("label", l)
        else:
            self._error("section has no label")
        if r := value.pkdel("rows"):
            r = self._recurse("row", r, True)
        else:
            self._error("section has no rows")
        if value:
            self._error("section expecting only label and rows")
        return PKDict(label=l, layout="section", rows=r)

    def _recurse(self, op, value, is_list=False):
        self._path.append(PKDict(op=op, value=value, index=None))
        try:
            o = getattr(self, f"_op_{op}")
            if not is_list:
                if not isinstance(value, str):
                    return self._error("must be a string")
                v = " ".join(value.split())
                if len(v) == 0:
                    return self._error("may not be empty")
                return o(v)
            if not isinstance(value, (tuple, list)):
                return self._error("expecting a list")
            if not value:
                return self._error(f"at least one {op}")
            return tuple(o(v) for self._path[-1].index, v in enumerate(value))
        finally:
            self._path.pop()
