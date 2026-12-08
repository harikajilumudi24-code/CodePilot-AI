from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _build_alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_alembic_upgrade_and_downgrade_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "migration_test.db"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _build_alembic_config(async_url)

    command.upgrade(cfg, "head")

    sync_engine = create_engine(sync_url)
    try:
        inspector = inspect(sync_engine)
        tables = set(inspector.get_table_names())
        execution_log_cols = {col["name"]: col for col in inspector.get_columns("execution_logs")}
    finally:
        sync_engine.dispose()

    expected_tables = {
        "projects",
        "agent_runs",
        "run_tasks",
        "project_files",
        "execution_logs",
        "test_results",
        "alembic_version",
    }
    assert expected_tables.issubset(tables)
    assert "project_id" in execution_log_cols
    assert execution_log_cols["project_id"]["nullable"] is False
    assert "runtime" in execution_log_cols
    assert execution_log_cols["run_id"]["nullable"] is True

    command.downgrade(cfg, "base")

    sync_engine = create_engine(sync_url)
    try:
        tables_after = set(inspect(sync_engine).get_table_names())
    finally:
        sync_engine.dispose()

    assert "projects" not in tables_after
    assert "agent_runs" not in tables_after


def test_alembic_offline_mysql_sql_generation() -> None:
    buffer = StringIO()
    cfg = _build_alembic_config(
        "mysql+aiomysql://codepilot:codepilot_pass@127.0.0.1:3306/codepilot",
    )
    with redirect_stdout(buffer):
        command.upgrade(cfg, "head", sql=True)
    ddl = buffer.getvalue()

    for table in (
        "CREATE TABLE projects",
        "CREATE TABLE agent_runs",
        "CREATE TABLE run_tasks",
        "CREATE TABLE project_files",
        "CREATE TABLE execution_logs",
        "CREATE TABLE test_results",
    ):
        assert table in ddl
    assert "LONGTEXT" in ddl
    assert "MEDIUMTEXT" in ddl
    assert "fk_execution_logs_project_id_projects" in ddl
    assert "ADD COLUMN runtime" in ddl
