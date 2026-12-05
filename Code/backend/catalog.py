"""Category / parameter / manufacturer dictionary loaded from the 12-table schema."""
import re

from flask import Blueprint, g

from .auth import login_required
from .common import ok, body, text, APIError
from .db import get_db, log

bp = Blueprint("catalog", __name__, url_prefix="/api")


class Catalog:
    def __init__(self, parameters, aliases, categories, manufacturers):
        self.parameters = parameters
        self.by_alias = {}
        self.categories = categories
        self.manufacturers = manufacturers
        self.category_by_name = {}
        self.aliases_by_param = {}
        for item in parameters:
            for key in (item["canonical_name"], item["display_name"]):
                self.by_alias.setdefault(key.casefold(), item)
        for alias, parameter_id in aliases:
            self.aliases_by_param.setdefault(parameter_id, []).append(alias)
            item = next((p for p in parameters if p["parameter_id"] == parameter_id), None)
            if item is not None:
                self.by_alias.setdefault(alias.casefold(), item)
        for item in categories:
            for alias in self._tokens(item["name"], item["description"]):
                self.category_by_name.setdefault(alias.casefold(), item)

    @staticmethod
    def _tokens(*values):
        for value in values:
            for token in re.split(r"[|,;/]", str(value or "")):
                token = token.strip()
                if token:
                    yield token

    def parameter(self, name):
        if name is None:
            return None
        return self.by_alias.get(str(name).strip().casefold())

    def category(self, name):
        if name is None:
            return None
        return self.category_by_name.get(str(name).strip().casefold())

    def manufacturer(self, value):
        """Return the manufacturer whose DB name/alias occurs in value."""
        text_value = str(value or "").casefold()
        if not text_value:
            return None
        best = None
        best_length = 0
        for item in self.manufacturers:
            for token in self._tokens(item["name"], item["short_name"]):
                token_key = token.casefold()
                if len(token_key) < 2:
                    continue
                if token_key.isascii():
                    # Digit continuation is allowed (AD8232, STM32F103), but a
                    # following letter is not (ADC must not match AD).
                    matched = re.search(
                        r"(?<![a-z0-9])" + re.escape(token_key) + r"(?![a-z])",
                        text_value,
                    )
                else:
                    matched = token_key in text_value
                if matched and len(token_key) > best_length:
                    best = item
                    best_length = len(token_key)
        return best

    def parameter_aliases(self, parameter_id):
        return sorted(self.aliases_by_param.get(parameter_id, []))


def load_catalog(db=None):
    db = db or get_db()
    parameters = [
        dict(row)
        for row in db.execute(
            "SELECT parameter_id,canonical_name,display_name,unit,data_type,category_id,description "
            "FROM parameter_def ORDER BY parameter_id"
        )
    ]
    aliases = [
        (row["alias"], row["parameter_id"])
        for row in db.execute("SELECT alias,parameter_id FROM parameter_alias ORDER BY alias_id")
    ]
    categories = [
        dict(row)
        for row in db.execute(
            "SELECT category_id,name,description FROM category ORDER BY category_id"
        )
    ]
    manufacturers = [
        dict(row)
        for row in db.execute(
            "SELECT manufacturer_id,name,short_name,website FROM manufacturer ORDER BY manufacturer_id"
        )
    ]
    return Catalog(parameters, aliases, categories, manufacturers)


@bp.get("/categories")
@login_required()
def categories():
    catalog = load_catalog()
    return ok({"items": catalog.categories})


@bp.get("/parameters")
@login_required()
def parameters():
    catalog = load_catalog()
    items = []
    for item in catalog.parameters:
        item = dict(item)
        item["aliases"] = [a for a in catalog.parameter_aliases(item["parameter_id"]) if a.isascii()]
        items.append(item)
    return ok({"items": items})


@bp.post('/parameters')
@login_required('admin')
def create_parameter():
    data = body()
    name = text(data.get('canonical_name'), 'canonical_name', 150)
    if not name.isascii() or not any(c.isalpha() for c in name):
        raise APIError('Use an English parameter name')
    kind = data.get('data_type', 'text')
    if kind not in ('numeric', 'text', 'boolean'):
        raise APIError('Invalid data_type')
    unit = text(data.get('unit'), 'unit', 30, required=False)
    db = get_db()
    with db:
        pid = db.execute('INSERT INTO parameter_def(canonical_name,display_name,unit,data_type) VALUES(?,?,?,?)', (name,name,unit,kind)).lastrowid
        log(db, g.user['user_id'], 'create_parameter_definition', 'parameter', pid, {'name':name})
    return ok(dict(db.execute('SELECT * FROM parameter_def WHERE parameter_id=?', (pid,)).fetchone()), 201)
