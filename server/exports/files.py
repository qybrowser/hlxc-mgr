"""One raw JSON array per business table, from a single authorized database snapshot."""

import json
from zipfile import ZIP_DEFLATED, ZipFile

from server.record_pages import authorized_rows


def build(target, db, device, key):
    table = db.outputs[key]
    primary = authorized_rows(table, device)
    queries = {table: primary}
    related = getattr(db.handlers.get(key), "export_related", None)
    if related:
        queries.update(related(device, primary))

    total = 0
    with db.begin() as conn, ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for source, query in queries.items():
            stmt = query.order_by(source.c.id).execution_options(yield_per=250)
            with (
                archive.open(source.name + ".json", "w", force_zip64=True) as stream,
                conn.execute(stmt) as rows,
            ):
                stream.write(b"[")
                for index, row in enumerate(rows.mappings()):
                    total += 1
                    if index:
                        stream.write(b",\n")
                    stream.write(
                        json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    )
                stream.write(b"]\n")
    return total
