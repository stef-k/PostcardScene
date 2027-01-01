"""Expected additions to a populated legacy graph after explicit upgrade."""


def rich_defaults(connection, before):
    for table in ("scene", "widget"):
        token = connection.exec_driver_sql(f"SELECT instance FROM {table}").scalar_one()
        assert len(bytes.fromhex(token)) == 32
        before[table] = [
            (*row, *(("legacy", None) if table == "scene" else ()), token)
            for row in before[table]
        ]
    before["scene_placement"] = [
        (*row, *([None] * 6)) for row in before["scene_placement"]
    ]
    if "operating_window" in before:
        before["operating_window"] = [
            (*row, "presentation") for row in before["operating_window"]
        ]
