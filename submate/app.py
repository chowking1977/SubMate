"""Flask 应用工厂：初始化数据库、注册蓝图、统一响应头与 404。"""
from __future__ import annotations

from pathlib import Path

from flask import Flask, request, send_from_directory

from .config import APP_NAME, VERSION
from .core import db
from .routes import register_all
from .routes.common import error

PKG_DIR = Path(__file__).resolve().parent


def create_app(testing: bool = False) -> Flask:
    app = Flask(
        APP_NAME.lower(),
        static_folder=str(PKG_DIR / "static"),
        template_folder=str(PKG_DIR / "templates"),
        static_url_path="/static",
    )
    app.config["JSON_AS_ASCII"] = False
    app.config["TESTING"] = testing
    app.json.ensure_ascii = False

    db.init_db()
    register_all(app)

    @app.after_request
    def _no_store(resp):
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(404)
    def _not_found(_exc):
        if request.path.startswith("/api/"):
            return error("接口不存在", 404)
        return send_from_directory(str(PKG_DIR / "templates"), "index.html")

    @app.get("/api/version")
    def _version():
        from flask import jsonify
        return jsonify({"app": APP_NAME, "version": VERSION})

    return app
