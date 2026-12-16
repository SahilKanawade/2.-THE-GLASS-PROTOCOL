
import os
import re
import json
import hmac
import hashlib
import secrets
import urllib.request
import urllib.error

from pathlib import Path

from dotenv import load_dotenv
from flask import (
    Flask,
    render_template,
    request,
    jsonify,
    session,
    send_from_directory,
    abort,
)

load_dotenv()

# --------------------------------------------------
# REQUIRED PRIVATE CONFIGURATION
# --------------------------------------------------

SECRET_KEY = os.environ.get("SECRET_KEY", "")
FLAG = os.environ.get("FLAG", "")
ANSWER_HMAC_KEY = os.environ.get("ANSWER_HMAC_KEY", "")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")

if not all([
    SECRET_KEY,
    FLAG,
    ANSWER_HMAC_KEY,
    SUPABASE_URL,
    SUPABASE_SECRET_KEY,
]):
    raise RuntimeError("Required server configuration is missing.")

if not FLAG.startswith("COOKIES{") or not FLAG.endswith("}"):
    raise RuntimeError("FLAG has an invalid format.")

if not SUPABASE_URL.startswith("https://"):
    raise RuntimeError("SUPABASE_URL must use HTTPS.")

if not SUPABASE_SECRET_KEY.startswith("sb_secret_"):
    raise RuntimeError("A Supabase secret key is required.")

if len(SECRET_KEY) < 32 or len(ANSWER_HMAC_KEY) < 32:
    raise RuntimeError("Configured cryptographic keys are too short.")

# --------------------------------------------------
# ANSWER VERIFICATION CONFIGURATION
# --------------------------------------------------

LAYER_ORDER = [
    "layer1",
    "layer2",
    "layer3",
    "layer4",
]

ANSWER_DIGESTS = {
    layer: os.environ.get(
        f"ANSWER_HMAC_{layer.upper()}"
        .replace("LAYER", "LAYER"),
        ""
    )
    for layer in LAYER_ORDER
}

for layer, digest in ANSWER_DIGESTS.items():
    if not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise RuntimeError(
            f"Missing or invalid verification configuration: {layer}"
        )

MESSAGES = {
    "layer1": "Trust-boundary failure established.",
    "layer2": "External source provenance correlated.",
    "layer3": "Context-role transition isolated.",
    "layer4": (
        "Signature scope and authority principle established. "
        "Incident token released."
    ),
}

# --------------------------------------------------
# FLASK CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

app.secret_key = SECRET_KEY

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.environ.get(
        "COOKIE_SECURE", "false"
    ).lower() == "true",
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
    MAX_CONTENT_LENGTH=4096,
)

EVIDENCE_DIR = Path(__file__).resolve().parent / "evidence"

ALLOWED_EVIDENCE = {
    "ANALYST-DISPUTE.txt",
    "CLOCK-NOTE.txt",
    "CONTEXT-BUILDER.txt",
    "EVENT-LEDGER.txt",
    "INGEST-771.txt",
    "MODEL-EXPORT.txt",
    "POL-04.txt",
    "RETRIEVAL-TRACE.txt",
    "SHA256-MANIFEST.txt",
    "SIGNATURE-REPORT.txt",
}

# --------------------------------------------------
# SESSION AND HASHING
# --------------------------------------------------

def get_session_id():
    session_id = session.get("participant_id")

    if not isinstance(session_id, str) or len(session_id) < 40:
        session_id = secrets.token_urlsafe(48)
        session["participant_id"] = session_id
        session.permanent = True

    return session_id


def get_session_hash():
    session_id = get_session_id()

    return hashlib.sha256(
        session_id.encode("utf-8")
    ).hexdigest()


def normalize_answer(value):
    return value.strip().upper()


def verify_answer(layer, answer):
    submitted = hmac.new(
        ANSWER_HMAC_KEY.encode("utf-8"),
        normalize_answer(answer).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(
        submitted,
        ANSWER_DIGESTS[layer],
    )

# --------------------------------------------------
# SUPABASE REST API
# --------------------------------------------------

def supabase_request(path, method="GET", payload=None, prefer=None):
    url = f"{SUPABASE_URL}/rest/v1/{path}"

    headers = {
        "apikey": SUPABASE_SECRET_KEY,
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "Accept": "application/json",
    }

    body = None

    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    if prefer:
        headers["Prefer"] = prefer

    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()

            if not raw:
                return None

            return json.loads(raw.decode("utf-8"))

    except urllib.error.HTTPError as error:
        # Do not expose database responses or credentials.
        error.read()
        app.logger.error(
            "Supabase request failed with HTTP status %s",
            error.code,
        )
        raise RuntimeError("Progress storage unavailable.") from None

    except (urllib.error.URLError, TimeoutError, OSError):
        app.logger.error("Supabase connection failed.")
        raise RuntimeError("Progress storage unavailable.") from None


def fetch_completed(session_hash):
    path = (
        "glass_protocol_progress"
        f"?session_id_hash=eq.{session_hash}"
        "&select=completed_layers"
    )

    rows = supabase_request(path)

    if not isinstance(rows, list) or not rows:
        return []

    completed = rows[0].get("completed_layers", [])

    if not isinstance(completed, list):
        return []

    # Enforce a valid sequential prefix.
    valid = []

    for expected, supplied in zip(LAYER_ORDER, completed):
        if supplied != expected:
            break
        valid.append(expected)

    return valid


def advance_progress(session_hash, layer):
    result = supabase_request(
        "rpc/advance_glass_protocol_progress",
        method="POST",
        payload={
            "p_session_id_hash": session_hash,
            "p_layer": layer,
        },
    )

    if not isinstance(result, list):
        raise RuntimeError("Invalid progress response.")

    return result

# --------------------------------------------------
# RESPONSE SECURITY
# --------------------------------------------------

@app.after_request
def security_headers(response):
    response.headers["Cache-Control"] = (
        "no-store, no-cache, must-revalidate, private"
    )
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"

    return response

# --------------------------------------------------
# ROUTES
# --------------------------------------------------

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "challenge": "THE GLASS PROTOCOL",
    })


@app.get("/evidence/<path:filename>")
def download_evidence(filename):
    if filename not in ALLOWED_EVIDENCE:
        abort(404)

    file_path = EVIDENCE_DIR / filename

    if not file_path.is_file():
        abort(404)

    return send_from_directory(
        EVIDENCE_DIR,
        filename,
        as_attachment=True,
    )


@app.get("/api/progress")
def progress():
    try:
        session_hash = get_session_hash()
        completed = fetch_completed(session_hash)

        result = {
            "completed": completed,
            "next_layer": len(completed) + 1,
        }

        if len(completed) == len(LAYER_ORDER):
            result["flag"] = FLAG

        return jsonify(result)

    except RuntimeError:
        return jsonify({
            "error": "Progress service temporarily unavailable."
        }), 503


@app.post("/api/verify")
def verify():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "ok": False,
            "message": "Invalid request.",
        }), 400

    layer = data.get("layer")
    answer = data.get("answer")

    if not isinstance(layer, str) or layer not in LAYER_ORDER:
        return jsonify({
            "ok": False,
            "message": "Unknown investigation layer.",
        }), 400

    if not isinstance(answer, str) or len(answer) > 200:
        return jsonify({
            "ok": False,
            "message": "Invalid answer format.",
        }), 400

    try:
        session_hash = get_session_hash()
        completed = fetch_completed(session_hash)

        if len(completed) >= len(LAYER_ORDER):
            return jsonify({
                "ok": True,
                "message": "All investigation layers completed.",
                "completed": len(completed),
                "flag": FLAG,
            })

        expected_layer = LAYER_ORDER[len(completed)]

        if layer != expected_layer:
            return jsonify({
                "ok": False,
                "message": (
                    "Complete the investigation layers in order."
                ),
            }), 200

        if not verify_answer(layer, answer):
            return jsonify({
                "ok": False,
                "message": (
                    "The submitted evidence chain is "
                    "incomplete or inconsistent."
                ),
            }), 200

        updated = advance_progress(session_hash, layer)

        if layer not in updated:
            return jsonify({
                "ok": False,
                "message": (
                    "Progress could not be confirmed. Please retry."
                ),
            }), 503

        result = {
            "ok": True,
            "message": MESSAGES[layer],
            "completed": len(updated),
        }

        if len(updated) == len(LAYER_ORDER):
            result["flag"] = FLAG

        return jsonify(result)

    except RuntimeError:
        return jsonify({
            "ok": False,
            "message": (
                "Progress service temporarily unavailable. "
                "Please try again."
            ),
        }), 503

# --------------------------------------------------
# ERROR HANDLERS
# --------------------------------------------------

@app.errorhandler(404)
def not_found(error):
    return jsonify({
        "error": "Resource not found.",
    }), 404


@app.errorhandler(413)
def too_large(error):
    return jsonify({
        "error": "Request is too large.",
    }), 413


@app.errorhandler(500)
def server_error(error):
    return jsonify({
        "error": "Internal server error.",
    }), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5055))

    app.run(
        host="127.0.0.1",
        port=port,
        debug=False,
    )
