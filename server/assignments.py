"""Who reviews whose applications: the evaluator and the bank/reviewer the server picks for each borrower.

The rules live in SQLite and are edited on admin.html with the admin password, so changing them needs no .env edit or
API restart. Row borrower='*' is the default for every borrower without a row of its own; an empty field falls back
to the default, and an empty default picks at random among the registered role holders (chain._select).

The .env settings (IPLOAN_ASSIGNMENT_EVALUATOR / _BANK / _BY_BORROWER) are copied in at start, but only when they
differ from what was copied last time: a restart with the same .env keeps what was saved on admin.html, and editing
.env then restarting still works as before (it replaces the saved rules).
An application keeps the evaluator and bank it was given: a rule change applies to later assignments only.
Saving a rule also sends a little MST to the named evaluator and bank when they hold almost none (admin_roles.gas_top_up).
"""
import json
import os
import time

from flask import jsonify, request

DEFAULT = "*"
SCHEMA = [
    "CREATE TABLE IF NOT EXISTS assignment_rules (borrower TEXT PRIMARY KEY, evaluator TEXT NOT NULL DEFAULT '', "
    "bank TEXT NOT NULL DEFAULT '', updatedAt INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS assignment_meta (key TEXT PRIMARY KEY, value TEXT)",
]
FIELDS = {"evaluator": "EVALUATOR_ROLE", "bank": "BANK_ROLE"}
ENV_KEYS = ("IPLOAN_ASSIGNMENT_EVALUATOR", "IPLOAN_ASSIGNMENT_BANK", "IPLOAN_ASSIGNMENT_BY_BORROWER")


def _env_rules(chain):
    """The .env settings as rows: {borrower: (evaluator, bank)}. Malformed entries are skipped, not guessed."""
    rules = {}
    default = (os.environ.get("IPLOAN_ASSIGNMENT_EVALUATOR", "").strip(), os.environ.get("IPLOAN_ASSIGNMENT_BANK", "").strip())
    if any(default):
        rules[DEFAULT] = default
    for entry in os.environ.get("IPLOAN_ASSIGNMENT_BY_BORROWER", "").split(","):
        wallet, _, pair = entry.partition("=")
        evaluator, _, bank = pair.partition("/")
        try:
            rules[chain.address(wallet.strip())] = tuple(chain.address(x.strip()) if x.strip() else "" for x in (evaluator, bank))
        except chain.ChainError:
            continue
    return rules


def migrate(conn, chain):
    """Create the tables and copy the .env assignment settings in when they changed since the last copy."""
    for statement in SCHEMA:
        conn.execute(statement)
    fingerprint = json.dumps([os.environ.get(key, "").strip() for key in ENV_KEYS])
    row = conn.execute("SELECT value FROM assignment_meta WHERE key = 'env'").fetchone()
    if row and row[0] == fingerprint:
        return
    now = int(time.time())
    conn.execute("DELETE FROM assignment_rules")
    for borrower, (evaluator, bank) in _env_rules(chain).items():
        conn.execute("INSERT INTO assignment_rules VALUES (?, ?, ?, ?)", (borrower, evaluator, bank, now))
    conn.execute("INSERT OR REPLACE INTO assignment_meta VALUES ('env', ?)", (fingerprint,))


def preferred(db, borrower, field):
    """The address the rules name for this borrower and field ('evaluator' or 'bank'), or '' for a random pick."""
    rows = {row["borrower"].lower(): row[field] for row in db.execute(
        f"SELECT borrower, {field} FROM assignment_rules WHERE lower(borrower) IN (lower(?), ?)", (borrower, DEFAULT))}
    return rows.get(borrower.lower()) or rows.get(DEFAULT) or ""


def listing(db):
    rows = [dict(row) for row in db.execute("SELECT * FROM assignment_rules ORDER BY borrower = ? DESC, borrower", (DEFAULT,))]
    default = next((row for row in rows if row["borrower"] == DEFAULT), {"borrower": DEFAULT, "evaluator": "", "bank": "", "updatedAt": None})
    return {"default": default, "rules": [row for row in rows if row["borrower"] != DEFAULT]}


def _validate(chain, data):
    """Normalized (borrower, evaluator, bank), checked against the on-chain role holders."""
    borrower = data.get("borrower")
    borrower = DEFAULT if borrower == DEFAULT else chain.address(borrower)
    members = {role: {wallet.lower() for wallet in wallets} for role, wallets in chain.config()["roleMembers"].items()}
    if borrower != DEFAULT and borrower.lower() not in members.get("BORROWER_ROLE", set()):
        raise chain.ChainError("차주 역할이 등록된 주소가 아닙니다.")
    picked = {}
    for field, role in FIELDS.items():
        value = data.get(field) or ""
        if value:
            value = chain.address(value)
            if value.lower() not in members.get(role, set()):
                raise chain.ChainError(("평가사" if field == "evaluator" else "은행·여신심사역") + " 역할이 등록된 주소가 아닙니다.")
        picked[field] = value
    if picked["evaluator"] and picked["evaluator"] == picked["bank"]:
        raise chain.ChainError("평가사와 은행은 서로 다른 주소여야 합니다.")
    if borrower != DEFAULT and borrower in (picked["evaluator"], picked["bank"]):
        raise chain.ChainError("차주 본인을 담당자로 지정할 수 없습니다.")
    return borrower, picked["evaluator"], picked["bank"]


def register(native, admin_roles):
    app, chain = native.app, native.chain

    @app.route("/api/admin/assignments", methods=["GET"])
    def assignment_list():
        return jsonify(listing(native.get_db()))

    @app.route("/api/admin/assignments", methods=["POST"])
    def assignment_change():
        if admin_roles.signer() is None:
            return native.error_response("관리자 비밀번호가 설정되지 않았습니다.", 404, "admin_password_disabled")
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        refusal = admin_roles.password_refusal(data.get("password"))
        if refusal:
            return native.error_response(*refusal)
        if not all(isinstance(data.get(key, ""), str) for key in ("borrower", "evaluator", "bank")):
            return native.error_response("차주·평가사·은행 주소를 확인하세요.", 400, "invalid_request")
        db = native.get_db()
        topped = []
        try:
            if data.get("remove") is True:
                if data.get("borrower") == DEFAULT:
                    return native.error_response("기본 배정은 지울 수 없습니다. 지정 안 함으로 저장하세요.", 400, "invalid_request")
                db.execute("DELETE FROM assignment_rules WHERE lower(borrower) = lower(?)", (chain.address(data.get("borrower")),))
            else:
                borrower, evaluator, bank = _validate(chain, data)
                db.execute("DELETE FROM assignment_rules WHERE lower(borrower) = lower(?)", (borrower,))
                db.execute("INSERT INTO assignment_rules VALUES (?, ?, ?, ?)", (borrower, evaluator, bank, int(time.time())))
                topped = [wallet for wallet in (evaluator, bank) if wallet]
            db.commit()
        except chain.ChainError as exc:
            return native.error_response(str(exc), 400, "invalid_assignment")
        account = admin_roles.signer()
        return jsonify({**listing(db), "gas": [admin_roles.gas_top_up(chain, account, wallet) for wallet in topped]})
