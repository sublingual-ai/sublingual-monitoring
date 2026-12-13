import os
from ipaddress import IPv4Address


LOOPBACK = IPv4Address("127.0.0.1")
PASSWORD_ENV = "SUBL_DASHBOARD_PASSWORD"


def add_network_options(parser):
    parser.add_argument(
        "--host",
        type=IPv4Address,
        default=LOOPBACK,
        help="IPv4 address to listen on (default: 127.0.0.1)",
    )
    parser.add_argument("--tls-cert", help="PEM certificate for HTTPS")
    parser.add_argument("--tls-key", help="PEM private key for HTTPS")


def dashboard_password(args, *, debug):
    """Validate the listening configuration before starting the server."""
    if bool(args.tls_cert) != bool(args.tls_key):
        raise ValueError("Specify --tls-cert and --tls-key together.")
    if args.host.is_loopback:
        return None
    if debug:
        raise ValueError("Flask debug mode requires a loopback host.")
    password = os.environ.get(PASSWORD_ENV, "")
    if not password.strip() or not args.tls_cert:
        raise ValueError(
            f"A non-loopback host requires {PASSWORD_ENV}, --tls-cert, and --tls-key."
        )
    return password
