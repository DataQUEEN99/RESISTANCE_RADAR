"""RESISTANCE_RADAR Flask application."""

from collections import defaultdict, deque
from functools import wraps
from typing import Any, Callable

from flask import Flask, jsonify, render_template, request

from db import DatabaseError, fetch_all, get_schema, quote_identifier

app = Flask(__name__)

GENE_ID_COLUMNS = ("gene_family_id", "family_id", "resistance_gene_id", "gene_id", "id")
GENE_SYMBOL_COLUMNS = (
    "gene_symbol",
    "symbol",
    "gene_family",
    "family_name",
    "gene_name",
    "name",
    "locus_tag",
    "accession",
)
GENE_NAME_COLUMNS = ("gene_name", "family_name", "name", "product", "description")
MECHANISM_COLUMNS = ("resistance_mechanism", "mechanism", "mechanism_of_resistance")
CLASS_ID_COLUMNS = ("resistance_class_id", "class_id", "antibiotic_class_id", "antibiotic_id", "id")
CLASS_NAME_COLUMNS = (
    "resistance_class",
    "class_name",
    "antibiotic_class",
    "antibiotic_name",
    "class",
    "name",
)
EVIDENCE_COLUMNS = (
    "evidence_description",
    "evidence",
    "evidence_text",
    "source_description",
    "description",
    "reference",
)


def _api(view: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any):
        try:
            return view(*args, **kwargs)
        except DatabaseError as exc:
            return jsonify({"error": str(exc)}), 503

    return wrapped


def _table(schema: dict[str, Any], *names: str) -> dict[str, Any] | None:
    for name in names:
        found = schema["tables"].get(name.casefold())
        if found:
            return found
    return None


def _column(table: dict[str, Any] | None, candidates: tuple[str, ...]) -> str | None:
    if table is None:
        return None
    columns = table["columns"]
    for candidate in candidates:
        if candidate.casefold() in columns:
            return columns[candidate.casefold()]
    return None


def _field(table: dict[str, Any], candidates: tuple[str, ...]) -> str | None:
    return _column(table, candidates)


def _catalog(schema: dict[str, Any]) -> dict[str, Any]:
    families = _table(schema, "resistance_gene_families")
    genes = _table(schema, "resistance_genes")
    classes = _table(schema, "antibiotics")
    links = _table(schema, "gene_antibiotic_links")

    def has_gene_label(table: dict[str, Any] | None) -> bool:
        return bool(_field(table, GENE_SYMBOL_COLUMNS))

    genes_have_details = bool(
        has_gene_label(genes)
        and (_field(genes, GENE_NAME_COLUMNS) or _field(genes, MECHANISM_COLUMNS))
    )
    gene = genes if genes_have_details else families if has_gene_label(families) else genes or families
    gene_id = _field(gene, GENE_ID_COLUMNS)
    gene_symbol = _field(gene, GENE_SYMBOL_COLUMNS)
    gene_name = _field(gene, GENE_NAME_COLUMNS)
    class_id = _field(classes, CLASS_ID_COLUMNS)
    class_name = _field(classes, CLASS_NAME_COLUMNS)

    return {
        "schema": schema,
        "families": families,
        "genes": genes,
        "gene": gene,
        "gene_id": gene_id,
        "gene_symbol": gene_symbol,
        "gene_name": gene_name,
        "mechanism": _field(gene, MECHANISM_COLUMNS),
        "classes": classes,
        "class_id": class_id,
        "class_name": class_name,
        "links": links,
        "evidence": _field(links, EVIDENCE_COLUMNS),
    }


def _alias(alias: str, column: str) -> str:
    return f"{quote_identifier(alias)}.{quote_identifier(column)}"


def _find_fk_path(
    schema: dict[str, Any], start_table: dict[str, Any], target_table: dict[str, Any]
) -> list[dict[str, str]] | None:
    start = start_table["name"].casefold()
    target = target_table["name"].casefold()
    if start == target:
        return []

    adjacency: dict[str, list[dict[str, str]]] = defaultdict(list)
    for foreign_key in schema["foreign_keys"]:
        child = foreign_key["table"]
        parent = foreign_key["referenced_table"]
        adjacency[child.casefold()].append(
            {
                "next_table": parent,
                "left_table": child,
                "left_column": foreign_key["column"],
                "right_table": parent,
                "right_column": foreign_key["referenced_column"],
            }
        )
        adjacency[parent.casefold()].append(
            {
                "next_table": child,
                "left_table": parent,
                "left_column": foreign_key["referenced_column"],
                "right_table": child,
                "right_column": foreign_key["column"],
            }
        )

    queue: deque[tuple[str, list[dict[str, str]]]] = deque([(start, [])])
    visited = {start}
    while queue:
        current, path = queue.popleft()
        for edge in adjacency[current]:
            next_key = edge["next_table"].casefold()
            next_path = path + [edge]
            if next_key == target:
                return next_path
            if next_key not in visited and len(next_path) <= 4:
                visited.add(next_key)
                queue.append((next_key, next_path))
    return None


def _inferred_path(
    link: dict[str, Any],
    target: dict[str, Any],
    link_candidates: tuple[str, ...],
    target_id: str | None,
) -> list[dict[str, str]] | None:
    if target_id is None:
        return None
    target_columns = target["columns"]
    if target_id.casefold() not in target_columns:
        return None
    for link_column in link_candidates:
        actual = link["columns"].get(link_column.casefold())
        if actual and actual.casefold() == target_id.casefold():
            return [
                {
                    "next_table": target["name"],
                    "left_table": link["name"],
                    "left_column": actual,
                    "right_table": target["name"],
                    "right_column": target_id,
                }
            ]
    return None


def _relationship(catalog: dict[str, Any]) -> dict[str, Any] | None:
    link = catalog["links"]
    gene = catalog["gene"]
    classes = catalog["classes"]
    if not all((link, gene, classes, catalog["gene_id"], catalog["class_id"], catalog["class_name"])):
        return None

    schema = catalog["schema"]
    gene_path = _find_fk_path(schema, link, gene)
    if gene_path is None:
        gene_path = _inferred_path(link, gene, ("gene_family_id", "family_id", "resistance_gene_id", "gene_id"), catalog["gene_id"])
    class_path = _find_fk_path(schema, link, classes)
    if class_path is None:
        class_path = _inferred_path(link, classes, ("resistance_class_id", "class_id", "antibiotic_class_id", "antibiotic_id"), catalog["class_id"])
    if gene_path is None or class_path is None:
        return None

    aliases = {link["name"].casefold(): "l"}
    joins: list[str] = []
    extra_conditions: list[str] = []
    next_alias = 0
    for path in (gene_path, class_path):
        for step in path:
            left_key = step["left_table"].casefold()
            right_key = step["right_table"].casefold()
            if left_key not in aliases:
                return None
            left_alias = aliases[left_key]
            if right_key in aliases:
                extra_conditions.append(
                    f"{_alias(left_alias, step['left_column'])} = "
                    f"{_alias(aliases[right_key], step['right_column'])}"
                )
                continue
            right_alias = f"t{next_alias}"
            next_alias += 1
            aliases[right_key] = right_alias
            joins.append(
                f"JOIN {quote_identifier(step['right_table'])} AS {quote_identifier(right_alias)} "
                f"ON {_alias(left_alias, step['left_column'])} = "
                f"{_alias(right_alias, step['right_column'])}"
            )

    gene_alias = aliases.get(gene["name"].casefold())
    class_alias = aliases.get(classes["name"].casefold())
    if not gene_alias or not class_alias:
        return None
    link_alias = "l"
    gene_symbol = catalog["gene_symbol"]
    gene_name = catalog["gene_name"]
    mechanism = catalog["mechanism"]
    evidence = catalog["evidence"]
    optional_fields = (
        (gene_alias, gene_symbol, "gene_symbol"),
        (gene_alias, gene_name, "gene_name"),
        (gene_alias, mechanism, "mechanism"),
        (link_alias, evidence, "evidence"),
    )
    projections = [
        f"{_alias(gene_alias, catalog['gene_id'])} AS gene_id",
        f"{_alias(class_alias, catalog['class_id'])} AS resistance_class_id",
        f"{_alias(class_alias, catalog['class_name'])} AS resistance_class",
    ]
    for source_alias, column, output_name in optional_fields:
        projections.append(
            f"{_alias(source_alias, column)} AS {quote_identifier(output_name)}"
            if column
            else f"NULL AS {quote_identifier(output_name)}"
        )
    from_sql = (
        f"FROM {quote_identifier(link['name'])} AS {quote_identifier(link_alias)} "
        + " ".join(joins)
    )
    return {
        "aliases": aliases,
        "base_conditions": extra_conditions,
        "select": ", ".join(projections),
        "from": from_sql,
        "gene_alias": gene_alias,
        "class_alias": class_alias,
    }


def _relationship_query(
    catalog: dict[str, Any], conditions: list[str] | None = None, params: tuple[Any, ...] = ()
) -> tuple[str, tuple[Any, ...]] | None:
    relationship = _relationship(catalog)
    if relationship is None:
        return None
    where = relationship["base_conditions"] + (conditions or [])
    sql = f"SELECT DISTINCT {relationship['select']} {relationship['from']}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return sql, params


def _gene_select(catalog: dict[str, Any]) -> str:
    gene = catalog["gene"]
    if gene is None or catalog["gene_id"] is None:
        return ""
    fields = [
        f"{_alias('g', catalog['gene_id'])} AS gene_id",
        (
            f"{_alias('g', catalog['gene_symbol'])} AS gene_symbol"
            if catalog["gene_symbol"]
            else "NULL AS gene_symbol"
        ),
        (
            f"{_alias('g', catalog['gene_name'])} AS gene_name"
            if catalog["gene_name"]
            else "NULL AS gene_name"
        ),
        (
            f"{_alias('g', catalog['mechanism'])} AS mechanism"
            if catalog["mechanism"]
            else "NULL AS mechanism"
        ),
    ]
    return ", ".join(fields)


def _gene_rows(
    catalog: dict[str, Any],
    conditions: list[str] | None = None,
    params: tuple[Any, ...] = (),
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    gene = catalog["gene"]
    if gene is None or catalog["gene_id"] is None:
        return []
    sql = (
        f"SELECT {_gene_select(catalog)} "
        f"FROM {quote_identifier(gene['name'])} AS {quote_identifier('g')}"
    )
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    symbol_col = catalog["gene_symbol"] or catalog["gene_id"]
    sql += f" ORDER BY {_alias('g', symbol_col)}"
    query_params = params
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        query_params += (limit, offset)
    return fetch_all(sql, query_params)


def _class_rows(catalog: dict[str, Any], search: str | None = None) -> list[dict[str, Any]]:
    table = catalog["classes"]
    class_id = catalog["class_id"]
    class_name = catalog["class_name"]
    if table is None or class_id is None or class_name is None:
        return []
    sql = (
        f"SELECT {_alias('c', class_id)} AS resistance_class_id, "
        f"{_alias('c', class_name)} AS resistance_class "
        f"FROM {quote_identifier(table['name'])} AS {quote_identifier('c')}"
    )
    params: tuple[Any, ...] = ()
    if search is not None:
        sql += f" WHERE {_alias('c', class_name)} LIKE %s"
        params = (f"%{search}%",)
    sql += f" ORDER BY {_alias('c', class_name)}"
    return fetch_all(sql, params)


def _enrich_classes(catalog: dict[str, Any], classes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not classes:
        return classes
    relationship_query = _relationship_query(catalog)
    if relationship_query is None:
        for item in classes:
            item["gene_family_count"] = None
        return classes

    associations = fetch_all(*relationship_query)
    families_by_class: dict[str, set[str]] = defaultdict(set)
    for association in associations:
        families_by_class[str(association["resistance_class_id"])].add(str(association["gene_id"]))
    for item in classes:
        item["gene_family_count"] = len(families_by_class[str(item["resistance_class_id"])])
    return classes


def _enrich_genes(catalog: dict[str, Any], genes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    relationship = _relationship(catalog)
    if not genes or relationship is None:
        for gene in genes:
            gene["resistance_classes"] = []
            gene["association_schema_available"] = relationship is not None
        return genes

    ids = [gene["gene_id"] for gene in genes]
    placeholders = ", ".join(["%s"] * len(ids))
    gene_id_expr = _alias(relationship["gene_alias"], catalog["gene_id"])
    query = _relationship_query(catalog, [f"{gene_id_expr} IN ({placeholders})"], tuple(ids))
    rows = fetch_all(*query) if query else []
    by_id: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        label = row.get("resistance_class")
        if label is not None and str(label) not in by_id[str(row["gene_id"])]:
            by_id[str(row["gene_id"])].append(str(label))
    for gene in genes:
        gene["resistance_classes"] = by_id[str(gene["gene_id"])]
        gene["association_schema_available"] = True
    return genes


def _positive_int(value: str | None, default: int, maximum: int) -> int:
    if value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"Expected a whole number between 1 and {maximum}.") from None
    if not 1 <= parsed <= maximum:
        raise ValueError(f"Expected a whole number between 1 and {maximum}.")
    return parsed


@app.errorhandler(ValueError)
def _bad_input(error: ValueError):
    return jsonify({"error": str(error)}), 400


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/stats")
@_api
def stats():
    schema = get_schema()
    sources = {
        "total_reference_records": _table(schema, "amr_reference_catalog_raw"),
        "total_resistance_gene_families": _table(schema, "resistance_gene_families"),
        "total_resistance_classes": _table(schema, "antibiotics"),
        "total_gene_class_relationships": _table(schema, "gene_antibiotic_links"),
    }
    if sources["total_gene_class_relationships"] is None:
        sources["total_gene_class_relationships"] = _table(schema, "v_gene_antibiotic_details")

    counts: dict[str, int | None] = {}
    for key, table in sources.items():
        if table is None:
            counts[key] = None
        else:
            result = fetch_all(f"SELECT COUNT(*) AS row_count FROM {quote_identifier(table['name'])}")
            counts[key] = int(result[0]["row_count"])
    return jsonify(counts)


@app.get("/api/genes")
@_api
def genes():
    page = _positive_int(request.args.get("page"), 1, 1_000_000)
    per_page = _positive_int(request.args.get("per_page"), 25, 100)
    query = request.args.get("q", "").strip()
    if len(query) > 120:
        raise ValueError("Search text must be 120 characters or fewer.")
    class_id = request.args.get("class_id")
    if class_id and len(class_id) > 128:
        raise ValueError("Resistance class identifier is too long.")

    schema = get_schema()
    catalog = _catalog(schema)
    if catalog["gene"] is None or catalog["gene_id"] is None:
        return jsonify(
            {
                "genes": [],
                "page": page,
                "per_page": per_page,
                "total": 0,
                "association_schema_available": _relationship(catalog) is not None,
            }
        )

    conditions: list[str] = []
    params: tuple[Any, ...] = ()
    if class_id:
        relationship = _relationship(catalog)
        if relationship is None:
            return jsonify(
                {"error": "Gene-class relationships could not be resolved from the discovered schema."}
            ), 503
        class_expr = _alias(relationship["class_alias"], catalog["class_id"])
        association_query = _relationship_query(catalog, [f"{class_expr} = %s"], (class_id,))
        matching_ids = list(
            dict.fromkeys(row["gene_id"] for row in fetch_all(*association_query))
        ) if association_query else []
        if not matching_ids:
            return jsonify(
                {
                    "genes": [],
                    "page": page,
                    "per_page": per_page,
                    "total": 0,
                    "association_schema_available": True,
                }
            )
        placeholders = ", ".join(["%s"] * len(matching_ids))
        conditions.append(f"{_alias('g', catalog['gene_id'])} IN ({placeholders})")
        params += tuple(matching_ids)
    if query:
        searchable = [
            column
            for column in (catalog["gene_symbol"], catalog["gene_name"])
            if column
        ]
        if searchable:
            conditions.append(
                "(" + " OR ".join(f"{_alias('g', column)} LIKE %s" for column in searchable) + ")"
            )
            params += tuple(f"%{query}%" for _ in searchable)

    count_sql = (
        f"SELECT COUNT(*) AS total FROM {quote_identifier(catalog['gene']['name'])} "
        f"AS {quote_identifier('g')}"
    )
    if conditions:
        count_sql += " WHERE " + " AND ".join(conditions)
    total = int(fetch_all(count_sql, params)[0]["total"])
    rows = _gene_rows(catalog, conditions, params, per_page, (page - 1) * per_page)
    return jsonify(
        {
            "genes": _enrich_genes(catalog, rows),
            "page": page,
            "per_page": per_page,
            "total": total,
            "association_schema_available": _relationship(catalog) is not None,
        }
    )


@app.get("/api/classes")
@_api
def classes():
    schema = get_schema()
    catalog = _catalog(schema)
    return jsonify(
        {
            "classes": _enrich_classes(catalog, _class_rows(catalog)),
            "association_schema_available": _relationship(catalog) is not None,
        }
    )


@app.get("/api/search")
@_api
def search():
    query = request.args.get("q", "").strip()
    kind = request.args.get("kind", "all").strip().casefold()
    if not query:
        raise ValueError("Enter a gene symbol, gene name, or resistance class to search.")
    if len(query) > 120:
        raise ValueError("Search text must be 120 characters or fewer.")
    if kind not in {"all", "gene", "class"}:
        raise ValueError("Search kind must be all, gene, or class.")

    catalog = _catalog(get_schema())
    matched_genes: list[dict[str, Any]] = []
    if kind in {"all", "gene"} and catalog["gene"] and catalog["gene_id"]:
        searchable = [
            column
            for column in (catalog["gene_symbol"], catalog["gene_name"])
            if column
        ]
        if searchable:
            conditions = [
                "(" + " OR ".join(f"{_alias('g', column)} LIKE %s" for column in searchable) + ")"
            ]
            params = tuple(f"%{query}%" for _ in searchable)
            matched_genes.extend(_gene_rows(catalog, conditions, params, 50))

    if kind in {"all", "class"}:
        class_rows = _enrich_classes(catalog, _class_rows(catalog, query))
    else:
        class_rows = []

    if kind in {"all", "class"} and _relationship(catalog):
        relationship = _relationship(catalog)
        class_expr = _alias(relationship["class_alias"], catalog["class_name"])
        association_query = _relationship_query(
            catalog, [f"{class_expr} LIKE %s"], (f"%{query}%",)
        )
        if association_query:
            associated_ids = list(
                dict.fromkeys(row["gene_id"] for row in fetch_all(*association_query))
            )
            if associated_ids:
                already = {str(row["gene_id"]) for row in matched_genes}
                new_ids = [value for value in associated_ids if str(value) not in already]
                if new_ids:
                    condition = f"{_alias('g', catalog['gene_id'])} IN ({', '.join(['%s'] * len(new_ids))})"
                    matched_genes.extend(_gene_rows(catalog, [condition], tuple(new_ids), 50))

    matched_genes = _enrich_genes(catalog, matched_genes[:50])
    return jsonify(
        {
            "query": query,
            "genes": matched_genes,
            "classes": class_rows,
            "association_schema_available": _relationship(catalog) is not None,
        }
    )


@app.get("/api/gene/<gene_id>")
@_api
def gene_detail(gene_id: str):
    if not gene_id or len(gene_id) > 128:
        raise ValueError("Gene identifier must be between 1 and 128 characters.")
    catalog = _catalog(get_schema())
    if catalog["gene"] is None or catalog["gene_id"] is None:
        return jsonify({"error": "The gene-family table or identifier is unavailable."}), 503
    rows = _gene_rows(
        catalog,
        [f"{_alias('g', catalog['gene_id'])} = %s"],
        (gene_id,),
        1,
    )
    if not rows:
        return jsonify({"error": "No gene family was found for that identifier."}), 404

    relationship = _relationship(catalog)
    associations: list[dict[str, Any]] = []
    if relationship:
        gene_expr = _alias(relationship["gene_alias"], catalog["gene_id"])
        association_query = _relationship_query(catalog, [f"{gene_expr} = %s"], (gene_id,))
        if association_query:
            associations = fetch_all(*association_query)
    classes_by_id: dict[str, dict[str, Any]] = {}
    for row in associations:
        key = str(row["resistance_class_id"])
        item = classes_by_id.setdefault(
            key,
            {
                "resistance_class_id": row["resistance_class_id"],
                "resistance_class": row["resistance_class"],
                "evidence_descriptions": [],
            },
        )
        evidence = row.get("evidence")
        if evidence and evidence not in item["evidence_descriptions"]:
            item["evidence_descriptions"].append(evidence)
    detail = rows[0]
    detail["resistance_classes"] = list(classes_by_id.values())
    detail["association_schema_available"] = relationship is not None
    return jsonify(detail)


@app.get("/api/analytics")
@_api
def analytics():
    catalog = _catalog(get_schema())
    query = _relationship_query(catalog)
    if query is None:
        return jsonify(
            {
                "gene_families_by_class": [],
                "top_gene_families": [],
                "relationship_distribution": [],
                "available": False,
            }
        )

    association_sql, params = query
    by_class = fetch_all(
        f"""
        SELECT resistance_class_id, resistance_class,
               COUNT(DISTINCT gene_id) AS gene_family_count
        FROM ({association_sql}) AS associations
        GROUP BY resistance_class_id, resistance_class
        ORDER BY gene_family_count DESC, resistance_class
        LIMIT 20
        """,
        params,
    )
    top_genes = fetch_all(
        f"""
        SELECT gene_id, COALESCE(gene_symbol, gene_name, CAST(gene_id AS CHAR)) AS gene_label,
               COUNT(DISTINCT resistance_class_id) AS resistance_class_count
        FROM ({association_sql}) AS associations
        GROUP BY gene_id, gene_symbol, gene_name
        ORDER BY resistance_class_count DESC, gene_label
        LIMIT 12
        """,
        params,
    )
    distribution_rows = fetch_all(
        f"""
        SELECT resistance_class_count, COUNT(*) AS gene_family_count
        FROM (
            SELECT gene_id, COUNT(DISTINCT resistance_class_id) AS resistance_class_count
            FROM ({association_sql}) AS associations
            GROUP BY gene_id
        ) AS per_gene
        GROUP BY resistance_class_count
        ORDER BY resistance_class_count
        """,
        params,
    )
    return jsonify(
        {
            "gene_families_by_class": by_class,
            "top_gene_families": top_genes,
            "relationship_distribution": distribution_rows,
            "available": True,
        }
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
