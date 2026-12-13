import argparse
import logging
import re
from hmac import compare_digest

from flask import Flask, abort, request, send_from_directory
from flask_cors import CORS

import config
from api_routes import router, initialize_metrics
from evaluations.evaluation import initialize_client
from network import LOOPBACK, add_network_options, dashboard_password


DEV_ORIGINS = (
    "http://localhost:5361",
    "http://127.0.0.1:5361",
    "http://[::1]:5361",
)


def create_app(host=LOOPBACK, password=None):
    app = Flask(__name__)
    local = host.is_loopback
    if not local and not password:
        raise ValueError("A non-loopback dashboard requires authentication.")

    dev_origins = DEV_ORIGINS if local else ()
    if local:
        CORS(
            app,
            resources={
                r"/api/.*": {"origins": [re.compile(rf"\A{re.escape(origin)}\Z") for origin in dev_origins]},
            },
            methods=("GET", "POST"),
            allow_headers=("Content-Type",),
            always_send=False,
        )
    else:
        @app.after_request
        def prevent_shared_caching(response):
            response.headers["Cache-Control"] = "no-store"
            return response

    @app.before_request
    def check_dashboard_access():
        if local:
            if request.host.partition(":")[0].lower() not in {"localhost", str(host)}:
                abort(400)
        else:
            if not request.is_secure:
                abort(403)
            auth = request.authorization
            if (
                auth is None
                or auth.type != "basic"
                or auth.username != "subl"
                or not compare_digest((auth.password or "").encode(), password.encode())
            ):
                return "Authentication required.", 401, {
                    "WWW-Authenticate": 'Basic realm="Sublingual Dashboard", charset="UTF-8"',
                }

        origin = request.headers.get("Origin")
        if request.path.startswith("/api/") and origin is not None:
            if origin != request.host_url.rstrip("/") and origin not in dev_origins:
                abort(403)

    app.register_blueprint(router, url_prefix="/api")

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def serve_static(path):
        if path == "":
            return send_from_directory("frontend_build", "index.html")
        try:
            return send_from_directory("frontend_build", path)
        except FileNotFoundError:
            return send_from_directory("frontend_build", "index.html")

    return app


def main():
    parser = argparse.ArgumentParser(
        description="Run the Flask server with custom options."
    )
    parser.add_argument(
        "--port", type=int, default=5360, help="Port number for the Flask server"
    )
    parser.add_argument(
        "--project-dir",
        type=str,
        default=".sublingual",
        help="Directory containing the Sublingual project files",
    )
    parser.add_argument(
        "--env",
        type=str,
        default=".env",
        help="Path to the environment file containing the OpenAI API key",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Run the Flask server in debug mode",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Run the Flask server in verbose mode",
    )
    add_network_options(parser)
    args = parser.parse_args()
    try:
        password = dashboard_password(args, debug=args.debug)
    except ValueError as error:
        parser.error(str(error))
    app = create_app(args.host, password)

    # Set up the project directory in config
    config.set_project_dir(args.project_dir)
    
    # Initialize metrics configuration
    initialize_metrics()
    
    # Initialize the OpenAI client
    initialize_client(args.env)

    # If not verbose, disable Flask's logging
    if not args.verbose:
        logging.getLogger("werkzeug").setLevel(logging.ERROR)

    tls = (args.tls_cert, args.tls_key) if args.tls_cert else None
    app.run(debug=args.debug, host=str(args.host), port=args.port, ssl_context=tls)


if __name__ == "__main__":
    main()
else:
    app = create_app()
