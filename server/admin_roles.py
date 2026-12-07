"""관리자 비밀번호로 차주·평가사·은행 주소를 추가·회수한다. 거래는 서버가 계약 관리자 지갑의 키로 서명해 보낸다.

기본은 꺼져 있고, 그때는 admin.html이 관리자 MetaMask 지갑으로 동작한다.
server/.env 에 아래 두 줄을 넣고 API를 다시 시작하면 켜진다.

    IPLOAN_ADMIN_PASSWORD=...        # 12자 이상
    IPLOAN_ADMIN_SIGNER_KEY=0x...    # 계약의 관리자 권한(DEFAULT_ADMIN_ROLE)을 가진 지갑의 개인키

켜져 있는 동안에는 비밀번호를 아는 누구나 세 역할의 주소를 바꿀 수 있다. 관리자 권한 자체와 계약 배포는 다루지 않는다.

새로 등록한 주소는 MST가 없어 거래를 낼 수 없다. 그래서 주소를 추가할 때(이미 그 역할이 있어도)와 담당 배정을 저장할 때,
받는 주소의 잔액이 GAS_FLOOR_WEI보다 적으면 서명 지갑에서 GAS_TOP_UP_WEI를 보낸다(gas_top_up).
"""
import re
import secrets
import time
from pathlib import Path
from threading import Lock

from eth_account import Account
from flask import jsonify, request
from web3 import Web3

if __package__:
    from . import demo_mode
else:
    import demo_mode

ROLES = ("BORROWER_ROLE", "EVALUATOR_ROLE", "BANK_ROLE")
MIN_PASSWORD_LENGTH = 12
GAS_TOP_UP_WEI = 10**14        # 0.0001 MST: at 107 wei a gas, enough for hundreds of thousands of transactions
GAS_FLOOR_WEI = GAS_TOP_UP_WEI // 2  # send only to a wallet holding less than this, so repeated clicks do not pile up
FAILURE_LIMIT, FAILURE_WINDOW = 5, 300  # wrong passwords per window (seconds), counted in each worker process
_failures = []
_failures_lock = Lock()


def _local_settings():
    settings = {}
    path = Path(__file__).with_name(".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key in {"IPLOAN_ADMIN_PASSWORD", "IPLOAN_ADMIN_SIGNER_KEY"}:
                settings[key] = value.strip().strip("\"'")
    return settings


SETTINGS = _local_settings()


def signer():
    """The signing account, or None while the password or the key is not set."""
    key = SETTINGS.get("IPLOAN_ADMIN_SIGNER_KEY", "")
    if len(SETTINGS.get("IPLOAN_ADMIN_PASSWORD", "")) < MIN_PASSWORD_LENGTH or not re.fullmatch(r"(0x)?[0-9a-fA-F]{64}", key):
        return None
    return Account.from_key(key)


def public_config():
    """Merged into /api/chain/config: only the fact that the password route is on."""
    return {"adminPassword": True} if signer() else {}


def password_refusal(supplied):
    """None for the right password, else (message, status, code). Wrong tries are limited to slow down guessing."""
    now = time.monotonic()
    with _failures_lock:
        _failures[:] = [at for at in _failures if now - at < FAILURE_WINDOW]
        if len(_failures) >= FAILURE_LIMIT:
            return "비밀번호를 여러 번 틀렸습니다. 5분 뒤 다시 시도해 주세요.", 429, "too_many_attempts"
        if isinstance(supplied, str) and secrets.compare_digest(supplied.encode(), SETTINGS["IPLOAN_ADMIN_PASSWORD"].encode()):
            return None
        _failures.append(now)
    return "관리자 비밀번호가 맞지 않습니다.", 403, "wrong_password"


def gas_top_up(chain, account, wallet):
    """Sends GAS_TOP_UP_WEI from the admin signer to a wallet holding less than GAS_FLOOR_WEI. Never raises: the role
    change or the saved rule it follows stands either way, and the result says what happened for the screen."""
    try:
        held = chain.balance(wallet)
        if held >= GAS_FLOOR_WEI:
            return {"wallet": wallet, "status": "enough", "balance": str(held)}
        tx_hash = demo_mode.transfer(chain, account, wallet, GAS_TOP_UP_WEI)
        return {"wallet": wallet, "status": "sent", "amount": str(GAS_TOP_UP_WEI), "txHash": tx_hash}
    except chain.ChainError as exc:
        message = "관리자 지갑의 MST 잔액이 부족합니다." if "가스 잔액" in str(exc) else str(exc)
        return {"wallet": wallet, "status": "failed", "message": message}


def register(native):
    app, chain = native.app, native.chain

    @app.route("/api/admin/roles", methods=["POST"])
    def admin_change_role():
        account = signer()
        if account is None:
            return native.error_response("관리자 지갑(MetaMask)으로 진행해 주세요.", 404, "admin_password_disabled")
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        refusal = password_refusal(data.get("password"))
        if refusal:
            return native.error_response(*refusal)
        role, grant = data.get("role"), data.get("grant")
        if not isinstance(role, str) or role not in ROLES or not isinstance(grant, bool):
            return native.error_response("역할과 추가·회수 여부를 확인하세요.", 400, "invalid_request")
        try:
            wallet = chain.address(data.get("address"))
        except chain.ChainError as exc:
            return native.error_response(str(exc), 400, "invalid_address")
        try:
            if chain.has_role(wallet, role) == grant:
                result = {"status": "unchanged"}
            else:
                if "admin" not in chain.roles(account.address):
                    raise chain.ChainError("서버의 서명 지갑에 계약 관리자 권한이 없습니다.")
                method = "grantRole" if grant else "revokeRole"
                result = {"status": "confirmed", "txHash": demo_mode.send(chain, account, method, [Web3.keccak(text=role), wallet])}
        except chain.ChainError as exc:
            return native.error_response(str(exc), 409, "role_change_failed")
        if grant:
            result["gas"] = gas_top_up(chain, account, wallet)
        return jsonify(result)
