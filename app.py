from flask import Flask, render_template, session
from config import Config
from database.db import db
from routes.admin_routes import admin_bp
from routes.auth_routes import auth_bp
from routes.verify_routes import verify_bp


def create_app():
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    app.register_blueprint(admin_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(verify_bp)

    @app.route("/")
    def index():
        return render_template("index.html", username=session.get("username"))

    with app.app_context():
        db.create_all()

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
