"""시험 모드: MetaMask 없이 역할별 지갑으로 로그인하고, 컨트랙트 거래는 서버가 그 지갑의 키로 서명해 보낸다.

화면이 부르는 API와 체인에 남는 거래는 지갑 모드와 같다. 달라지는 것은 서명하는 곳뿐이다.
기본은 꺼져 있다. server/.env 에 아래를 넣고 API를 다시 시작하면 켜진다.

    IPLOAN_AUTH_MODE=demo
    IPLOAN_DEMO_KEY_BORROWER=0x...   # 각 역할이 컨트랙트에 등록된 지갑의 개인키
    IPLOAN_DEMO_KEY_EVALUATOR=0x...
    IPLOAN_DEMO_KEY_BANK=0x...

켜져 있는 동안에는 화면을 여는 누구나 세 역할로 들어와 그 지갑의 거래를 낼 수 있으므로 시험 기간에만 쓴다.
"""
import re
from pathlib import Path
from threading import Lock

from eth_account import Account
from flask import g, jsonify, request
from web3 import Web3
from web3.exceptions import ContractCustomError, ContractLogicError, TimeExhausted

if __package__:
    from . import auth
else:
    import auth

ROLES = {"borrower": "BORROWER_ROLE", "evaluator": "EVALUATOR_ROLE", "bank": "BANK_ROLE"}
# action -> (application field that must be the sender, its role)
ACTIONS = {"submit": "borrowerWallet", "evaluate": "evaluatorWallet", "approve": "bankWallet",
           "reject": "bankWallet", "repay": "bankWallet"}
REVERTS = {"AlreadySubmitted": "이미 등록된 신청입니다. 체인 상태를 동기화하세요.", "WrongStage": "현재 신청 단계에서 실행할 수 없습니다.",
           "WrongEvaluator": "이 신청에 배정된 평가사 지갑이 아닙니다.", "WrongBank": "이 신청에 배정된 은행 지갑이 아닙니다.",
           "AccessControlUnauthorizedAccount": "이 지갑에 필요한 역할이 없습니다.", "InvalidInput": "입력값을 확인하세요.",
           "DuplicateRepayment": "이미 기록된 상환 참조번호입니다."}
ZERO_ADDRESS = "0x" + "00" * 20
_send_lock = Lock()


def _local_settings():
    settings = {}
    path = Path(__file__).with_name(".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and (key == "IPLOAN_AUTH_MODE" or key.startswith("IPLOAN_DEMO_KEY_")):
                settings[key] = value.strip().strip("\"'")
    return settings


SETTINGS = _local_settings()


def accounts():
    """role -> signing account, for the roles whose key is set. Empty unless the mode is demo."""
    if SETTINGS.get("IPLOAN_AUTH_MODE", "").lower() != "demo":
        return {}
    found = {}
    for role in ROLES:
        key = SETTINGS.get("IPLOAN_DEMO_KEY_" + role.upper(), "")
        if re.fullmatch(r"(0x)?[0-9a-fA-F]{64}", key):
            found[role] = Account.from_key(key)
    return found


def public_config():
    """Merged into /api/chain/config. Addresses only; a key never leaves this module."""
    wallets = {role: account.address for role, account in accounts().items()}
    return {"demo": True, "demoWallets": wallets} if wallets else {}


def revert_message(manager, error):
    data = error.data if isinstance(getattr(error, "data", None), str) else ""
    for entry in manager.abi:
        if entry.get("type") == "error" and entry["name"] in REVERTS:
            signature = entry["name"] + "(" + ",".join(item["type"] for item in entry.get("inputs", [])) + ")"
            if data.startswith(Web3.to_hex(Web3.keccak(text=signature)[:4])):
                return REVERTS[entry["name"]]
    return "컨트랙트가 거래를 거절했습니다."


def _broadcast(chain, w3, account, build):
    """Signs the transaction `build` makes from the common fields, broadcasts it, waits for it and returns its hash."""
    try:
        # One wallet can be used from several screens at once; keep its nonces in order within this worker.
        with _send_lock:
            fields = {"from": account.address, "chainId": chain.CHAIN_ID,
                      "nonce": w3.eth.get_transaction_count(account.address, "pending"),
                      "gasPrice": 0 if chain.zero_gas_price() else w3.eth.gas_price}
            signed = account.sign_transaction(build(fields))
            tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
    except (ContractCustomError, ContractLogicError, chain.ChainError):
        raise
    except TimeExhausted as exc:
        raise chain.ChainError("거래를 보냈지만 아직 확정되지 않았습니다. 잠시 후 체인 확인을 눌러 주세요.") from exc
    except Exception as exc:
        if "insufficient funds" in str(exc).lower():
            raise chain.ChainError("지갑의 가스 잔액이 부족합니다.") from exc
        raise chain.ChainError("거래를 체인에 보내지 못했습니다.") from exc
    if receipt["status"] != 1:
        raise chain.ChainError("거래가 체인에서 실패했습니다.")
    return Web3.to_hex(tx_hash)


def send(chain, account, method, args):
    """Signs and broadcasts one contract call from `account`, waits for it and returns the transaction hash."""
    w3, manager = chain._manager()
    call = getattr(manager.functions, method)(*args)

    def build(fields):
        fields["gas"] = call.estimate_gas(fields) * 12 // 10
        return call.build_transaction(fields)
    try:
        return _broadcast(chain, w3, account, build)
    except (ContractCustomError, ContractLogicError) as exc:
        raise chain.ChainError(revert_message(manager, exc)) from exc


def transfer(chain, account, to, value):
    """Sends `value` wei of the chain's coin from `account` to `to` (a plain transfer), returns the transaction hash."""
    w3, _ = chain._manager()
    return _broadcast(chain, w3, account, lambda fields: {**fields, "to": to, "value": value, "gas": 21000})


def contract_call(native, application, action, args):
    """The same method and arguments the wallet screen sends (js/chain.js), built from the server's own records.
    Only the report hash, repayment amount and payment reference come from the caller, as they do in the wallet."""
    chain = native.chain
    key = Web3.to_bytes(hexstr=application["appKey"])
    if action == "submit":
        base = [key, application["docCid"], Web3.to_bytes(hexstr=application["docFileHash"]), application["amount"],
                application["evaluatorWallet"]]
        uris = [application.get("sbtMetadataUri"), application.get("debtMetadataUri")]
        if any(uris):
            if not all(uris):
                raise chain.ChainError("토큰 메타데이터 URI 두 개를 확인하세요.")
            return "submitApplicationWithMetadata", base + uris
        return "submitApplication", base
    if action == "evaluate":
        report = native.get_db().execute("SELECT * FROM evaluation_reports WHERE applicationId = ? AND hash = ?",
                                         (application["id"], args[0] if args else "")).fetchone()
        if not report:
            raise chain.ChainError("이 신청에서 준비한 평가보고서가 아닙니다.")
        # The bank is assigned only for an evaluation that passes the 70% rule; otherwise it is the zero address.
        bank = application.get("bankWallet") if chain.eligible(application["amount"], report["value"]) else None
        return "confirmEvaluation", [key, report["cid"], Web3.to_bytes(hexstr=report["hash"]), report["value"], bank or ZERO_ADDRESS]
    if action in {"approve", "reject"}:
        return ("finalApprove" if action == "approve" else "finalReject"), [key]
    try:
        amount, reference = int(args[0]), Web3.to_bytes(hexstr=args[1])
        if amount <= 0 or len(reference) != 32:
            raise ValueError()
    except (IndexError, TypeError, ValueError):
        raise chain.ChainError("상환 금액과 참조번호를 확인하세요.") from None
    return "recordRepayment", [key, amount, reference]


def already_recorded(action, stage):
    """Mirrors the wallet screen: a repeated click after the chain moved on only needs a sync, not a second transaction."""
    return ((action == "submit" and stage != "None") or (action == "evaluate" and stage not in {"None", "Evaluating"})
            or (action == "approve" and stage in {"Approved", "Repaid"}) or (action == "reject" and stage == "Rejected"))


def register(native):
    app, chain = native.app, native.chain

    @app.route("/api/auth/demo-login", methods=["POST"])
    def demo_login():
        data = request.get_json(silent=True)
        enabled = accounts()
        if not enabled:
            return native.error_response("지갑으로 로그인해 주세요.", 404, "demo_disabled")
        account = enabled.get(data.get("role")) if isinstance(data, dict) and isinstance(data.get("role"), str) else None
        if account is None:
            return native.error_response("역할을 선택해 주세요.", 400, "invalid_role")
        try:
            roles = sorted(chain.roles(account.address))
        except chain.ChainError as exc:
            return native.error_response(str(exc), 503, "chain_unavailable")
        token, expires = auth.create_session(native.get_db(), account.address)
        return jsonify({"token": token, "address": account.address, "roles": roles, "role": data["role"], "expiresAt": expires})

    @app.route("/api/applications/<app_id>/demo-transaction", methods=["POST"])
    @native.login_required
    def demo_transaction(app_id):
        data = request.get_json(silent=True)
        action = data.get("action") if isinstance(data, dict) else None
        args = data.get("args", []) if isinstance(data, dict) else None
        if action not in ACTIONS or not isinstance(args, list) or not all(isinstance(value, str) for value in args):
            return native.error_response("요청 형식을 확인하세요.", 400, "invalid_request")
        account = next((a for a in accounts().values() if a.address == g.user["address"]), None)
        if account is None:
            return native.error_response("지갑으로 로그인해 주세요.", 404, "demo_disabled")
        application = native.find_application(app_id)
        if not application or not application.get("appKey") or application.get("hashMatch") != 1:
            return native.error_response("등록 가능한 원부 업로드 신청이 아닙니다.", 409, "not_ready")
        if (application.get(ACTIONS[action]) or "").lower() != account.address.lower():
            return native.error_response("이 신청 담당 지갑으로 전환하세요.", 403, "wrong_wallet")
        try:
            if already_recorded(action, chain.snapshot(application)["chainStatus"]):
                return jsonify({"status": "already_recorded"})
            method, call_args = contract_call(native, application, action, args)
            return jsonify({"status": "confirmed", "txHash": send(chain, account, method, call_args)})
        except chain.ChainError as exc:
            return native.error_response(str(exc), 409, "transaction_failed")
