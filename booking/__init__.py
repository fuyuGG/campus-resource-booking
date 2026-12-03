import hmac
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

from . import db as store
from .operations import daily_places_used
from .rules import DAILY_PLACE_LIMIT, REASONS, RuleError, availability, hours


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(DATABASE=str(Path(app.instance_path)/"campus.sqlite3"),
                            CLOCK=lambda: datetime.now(timezone.utc), TRUSTED_HOSTS=["localhost","127.0.0.1","[::1]"],
                            SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=256*1024)
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        folder = Path(app.instance_path)
        folder.mkdir(parents=True,exist_ok=True)
        keyfile = folder/"session.key"
        try:
            with keyfile.open("xb") as f:
                f.write(secrets.token_bytes(32))
        except FileExistsError:
            pass
        app.secret_key = keyfile.read_bytes()
        if len(app.secret_key) != 32:
            raise RuntimeError("Local session key is incomplete. Restart the application.")
    app.teardown_appcontext(store.close)
    from .seed import seed
    from .web import bp
    app.register_blueprint(bp)
    with app.app_context():
        store.init()
        seed()

    @app.before_request
    def protect():
        if request.remote_addr not in ("127.0.0.1","::1"):
            abort(403)
        g.user = store.one("SELECT * FROM users WHERE id=? AND is_active=1",(session.get("uid"),))
        if request.method=="POST":
            expected = session.get("csrf")
            if not expected or not hmac.compare_digest(expected.encode(),request.form.get("csrf","").encode()):
                raise RuleError("The form has expired. Open the page again and retry.",400)
        if request.endpoint not in ("static","web.entry") and not g.user:
            if request.method=="POST":
                abort(403)
            return redirect(url_for("web.entry"))

    @app.context_processor
    def common():
        session.setdefault("csrf",secrets.token_urlsafe(32))
        user = g.get("user")
        today = store.now().date().isoformat()
        return dict(user=user,csrf=session["csrf"],hours=hours,availability=availability,reasons=REASONS,
                    today=today,daily_used=daily_places_used(user["id"], today) if user else 0,
                    daily_limit=DAILY_PLACE_LIMIT)

    def render_error(message, status):
        return render_template("error.html",message=message,status=status),status

    @app.errorhandler(RuleError)
    def rule_error(error):
        return render_error(str(error),error.status)

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(_error):
        return render_error("That code or reservation already exists, or a referenced record has changed.",409)

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(error):
        if getattr(error,"sqlite_errorcode",None) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
            return render_error("The database is busy. Please retry your action.",503)
        app.logger.exception("Database operation failed")
        return render_error("The database operation could not be completed.",500)

    @app.errorhandler(HTTPException)
    def http_error(error):
        return render_error(error.description,error.code)
    return app
