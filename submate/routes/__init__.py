"""蓝图注册入口。"""
from __future__ import annotations

from flask import Flask

from . import batch, editor, exporting, jobs, projects, system, translation


def register_all(app: Flask) -> None:
    app.register_blueprint(system.bp)
    app.register_blueprint(projects.bp)
    app.register_blueprint(jobs.bp)
    app.register_blueprint(editor.bp)
    app.register_blueprint(exporting.bp)
    app.register_blueprint(batch.bp)
    app.register_blueprint(translation.bp)
