"""No-wallet demo mode: role sign-in without a signature and contract calls signed by the server.

Temporary SQLite; the chain reads and the node are test doubles. Pinned here: the routes, the checks before a
broadcast, the exact contract call and the signed transaction handed to the node.
"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from eth_account import Account
from web3 import Web3

_import_tmp = tempfile.TemporaryDirectory(prefix='demo-import-')
os.environ.setdefault('IPLOAN_DB_PATH', str(Path(_import_tmp.name) / 'loans.db'))
os.environ.setdefault('IPLOAN_PATENT_DB_PATH', str(Path(_import_tmp.name) / 'patents.db'))
os.environ.setdefault('IPLOAN_PATENT_UPLOAD_DIR', str(Path(_import_tmp.name) / 'uploads'))
from server import app as native  # noqa: E402
from server import chain, demo_mode  # noqa: E402

MANAGER = '0x' + '12' * 20
REPORT_HASH = '0x' + 'ab' * 32
FILE_HASH = '0x' + 'cd' * 32


class DemoModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='demo-mode-')
        self.addCleanup(self.tmp.cleanup)
        self.keys = {role: Account.create() for role in demo_mode.ROLES}
        self.other = Account.create()
        self.stage = 'None'
        self.sent = []
        self.settings = {'IPLOAN_AUTH_MODE': 'demo',
                         **{'IPLOAN_DEMO_KEY_' + role.upper(): account.key.hex() for role, account in self.keys.items()}}
        held = {account.address: [role] for role, account in self.keys.items()}
        for target, name, value in [
            (native, 'DB_PATH', str(Path(self.tmp.name) / 'loans.db')),
            (demo_mode, 'SETTINGS', self.settings),
            (demo_mode, 'send', self.send),
            (chain, 'MANAGER_ADDRESS', MANAGER),
            (chain, 'config', lambda: {'enabled': True, 'managerAddress': MANAGER, 'chainId': 31337}),
            (chain, 'roles', lambda wallet: list(held.get(chain.address(wallet), []))),
            (chain, 'snapshot', lambda application: {'chainStatus': self.stage, 'chainBlock': 1}),
        ]:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        config = patch.dict(native.app.config, {'TESTING': True})
        config.start()
        self.addCleanup(config.stop)
        native.ROLE_CACHE.clear()
        self.addCleanup(native.ROLE_CACHE.clear)
        native.init_db()
        self.client = native.app.test_client()
        self.application(id='LN-DEMO')

    def send(self, chain_module, account, method, args):
        self.sent.append((account.address, method, args))
        return '0x' + 'ee' * 32

    def application(self, **changes):
        record = {'id': 'LN-DEMO', 'company': '가상 기업', 'amount': 70, 'status': 'doc_verify', 'hashMatch': 1,
                  'appKey': Web3.to_hex(Web3.keccak(text='LN-DEMO')), 'docCid': 'bafydemodocument', 'docFileHash': FILE_HASH,
                  'borrowerWallet': self.keys['borrower'].address, 'evaluatorWallet': self.keys['evaluator'].address,
                  'bankWallet': self.keys['bank'].address, 'managerAddress': MANAGER, 'chainId': 31337, **changes}
        with native.app.app_context():
            db = native.get_db()
            db.execute('DELETE FROM applications WHERE id = ?', (record['id'],))
            db.execute(f"INSERT INTO applications ({', '.join(record)}) VALUES ({', '.join(':' + key for key in record)})", record)
            db.commit()

    def report(self, value):
        with native.app.app_context():
            db = native.get_db()
            db.execute('INSERT OR REPLACE INTO evaluation_reports VALUES (?, ?, ?, ?, ?)', (REPORT_HASH, 'LN-DEMO', 'bafydemoreport', '{}', value))
            db.commit()

    def login(self, role):
        return self.client.post('/api/auth/demo-login', json={'role': role})

    def transact(self, role, action, args=None, app_id='LN-DEMO'):
        token = self.login(role).json['token']
        return self.client.post(f'/api/applications/{app_id}/demo-transaction', json={'action': action, 'args': args or []},
                                headers={'Authorization': f'Bearer {token}'})

    def test_role_login_gives_that_wallets_session_without_a_signature(self):
        response = self.login('evaluator')
        self.assertEqual(200, response.status_code, response.get_data(as_text=True))
        self.assertEqual(self.keys['evaluator'].address, response.json['address'])
        self.assertEqual(['evaluator'], response.json['roles'])
        me = self.client.get('/api/auth/me', headers={'Authorization': 'Bearer ' + response.json['token']})
        self.assertEqual(self.keys['evaluator'].address, me.json['address'])
        self.assertEqual(400, self.login('admin').status_code)

    def test_config_lists_the_demo_wallets_and_never_a_key(self):
        response = self.client.get('/api/chain/config')
        self.assertTrue(response.json['demo'])
        self.assertEqual({role: account.address for role, account in self.keys.items()}, response.json['demoWallets'])
        for account in self.keys.values():
            self.assertNotIn(account.key.hex().removeprefix('0x'), response.get_data(as_text=True))

    def test_wallet_mode_has_no_demo_login_transaction_or_config(self):
        token = self.login('borrower').json['token']
        for settings in ({}, {**self.settings, 'IPLOAN_AUTH_MODE': 'wallet'}):
            with patch.object(demo_mode, 'SETTINGS', settings):
                self.assertEqual(404, self.login('borrower').status_code)
                self.assertNotIn('demo', self.client.get('/api/chain/config').json)
                response = self.client.post('/api/applications/LN-DEMO/demo-transaction', json={'action': 'submit', 'args': []},
                                            headers={'Authorization': f'Bearer {token}'})
                self.assertEqual(404, response.status_code)
        self.assertEqual([], self.sent)

    def test_transaction_needs_a_session(self):
        response = self.client.post('/api/applications/LN-DEMO/demo-transaction', json={'action': 'submit', 'args': []})
        self.assertEqual(401, response.status_code)
        self.assertEqual([], self.sent)

    def test_submit_sends_the_wallet_screens_contract_call_from_the_borrower(self):
        response = self.transact('borrower', 'submit')
        self.assertEqual(200, response.status_code, response.get_data(as_text=True))
        self.assertEqual({'status': 'confirmed', 'txHash': '0x' + 'ee' * 32}, response.json)
        sender, method, args = self.sent[0]
        self.assertEqual((self.keys['borrower'].address, 'submitApplication'), (sender, method))
        self.assertEqual([Web3.keccak(text='LN-DEMO'), 'bafydemodocument', bytes.fromhex('cd' * 32), 70, self.keys['evaluator'].address], args)

    def test_submit_with_token_media_uses_the_metadata_method(self):
        self.application(sbtMetadataUri='https://gw/ipfs/bafysbt0000', debtMetadataUri='https://gw/ipfs/bafydebt000')
        self.assertEqual(200, self.transact('borrower', 'submit').status_code)
        self.assertEqual('submitApplicationWithMetadata', self.sent[0][1])
        self.assertEqual(['https://gw/ipfs/bafysbt0000', 'https://gw/ipfs/bafydebt000'], self.sent[0][2][-2:])

    def test_only_the_assigned_participant_can_send_each_action(self):
        self.stage = 'Evaluating'
        self.report(100)
        for role, action, args in [('evaluator', 'submit', []), ('bank', 'evaluate', [REPORT_HASH]), ('borrower', 'approve', []),
                                   ('evaluator', 'reject', []), ('borrower', 'repay', ['10', '0x' + '01' * 32])]:
            response = self.transact(role, action, args)
            self.assertEqual(403, response.status_code, (role, action))
        self.assertEqual([], self.sent)

    def test_evaluate_takes_cid_value_and_bank_from_the_prepared_report(self):
        self.stage = 'Evaluating'
        self.report(100)  # 70 of 100 passes the 70% rule, so the assigned bank goes on chain
        self.assertEqual(200, self.transact('evaluator', 'evaluate', [REPORT_HASH]).status_code)
        sender, method, args = self.sent[0]
        self.assertEqual((self.keys['evaluator'].address, 'confirmEvaluation'), (sender, method))
        self.assertEqual(['bafydemoreport', bytes.fromhex('ab' * 32), 100, self.keys['bank'].address], args[1:])

    def test_rule_rejected_evaluation_sends_no_bank_and_unknown_report_is_refused(self):
        self.stage = 'Evaluating'
        self.report(99)  # 70 of 99 is over 70%
        self.assertEqual(200, self.transact('evaluator', 'evaluate', [REPORT_HASH]).status_code)
        self.assertEqual(demo_mode.ZERO_ADDRESS, self.sent[0][2][-1])
        response = self.transact('evaluator', 'evaluate', ['0x' + '99' * 32])
        self.assertEqual(409, response.status_code)
        self.assertEqual(1, len(self.sent))

    def test_bank_decisions_and_repayment(self):
        self.stage = 'Eligible'
        self.assertEqual(200, self.transact('bank', 'approve').status_code)
        self.assertEqual(200, self.transact('bank', 'reject').status_code)
        self.stage = 'Approved'
        reference = '0x' + '07' * 32
        self.assertEqual(200, self.transact('bank', 'repay', ['30', reference]).status_code)
        self.assertEqual(['finalApprove', 'finalReject', 'recordRepayment'], [call[1] for call in self.sent])
        self.assertEqual([30, bytes.fromhex('07' * 32)], self.sent[2][2][1:])
        for bad in (['0', reference], ['30', '0x07'], ['30'], ['x', reference]):
            self.assertEqual(409, self.transact('bank', 'repay', bad).status_code, bad)
        self.assertEqual(3, len(self.sent))

    def test_repeated_click_after_the_chain_moved_on_sends_nothing(self):
        for stage, role, action in [('Evaluating', 'borrower', 'submit'), ('Eligible', 'evaluator', 'evaluate'),
                                    ('Approved', 'bank', 'approve'), ('Rejected', 'bank', 'reject')]:
            self.stage = stage
            response = self.transact(role, action, [REPORT_HASH] if action == 'evaluate' else [])
            self.assertEqual({'status': 'already_recorded'}, response.json, (stage, action))
        self.assertEqual([], self.sent)

    def test_chain_refusal_and_bad_requests_are_reported(self):
        with patch.object(demo_mode, 'send', Mock(side_effect=chain.ChainError('현재 신청 단계에서 실행할 수 없습니다.'))):
            response = self.transact('borrower', 'submit')
        self.assertEqual(409, response.status_code)
        self.assertEqual('현재 신청 단계에서 실행할 수 없습니다.', response.json['message'])
        self.assertEqual(400, self.transact('borrower', 'mint').status_code)
        self.assertEqual(400, self.transact('borrower', 'submit', [1]).status_code)
        self.assertEqual(409, self.transact('borrower', 'submit', app_id='LN-NONE').status_code)


class SendTests(unittest.TestCase):
    """The broadcast itself against a stub node: legacy gas price, pending nonce, the role's own signature."""

    def setUp(self):
        self.account = Account.create()
        self.raw = []
        call = Mock()
        call.estimate_gas.return_value = 100000
        call.build_transaction.side_effect = lambda fields: {**fields, 'to': MANAGER, 'data': '0x', 'value': 0}
        self.call = call
        self.w3 = Mock()
        self.w3.eth.get_transaction_count.return_value = 7
        self.w3.eth.gas_price = 107
        self.w3.eth.send_raw_transaction.side_effect = lambda raw: self.raw.append(raw) or bytes.fromhex('aa' * 32)
        self.w3.eth.wait_for_transaction_receipt.return_value = {'status': 1}
        manager = Mock(abi=[{'type': 'error', 'name': 'WrongStage', 'inputs': [{'type': 'bytes32'}]}])
        manager.functions.finalApprove.return_value = call
        self.manager = manager
        patcher = patch.object(chain, '_manager', lambda: (self.w3, manager))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_signed_by_the_role_wallet_with_pending_nonce_and_network_gas_price(self):
        with patch.object(chain, 'CHAIN_ID', 31337):
            tx_hash = demo_mode.send(chain, self.account, 'finalApprove', [b'k' * 32])
        self.assertEqual('0x' + 'aa' * 32, tx_hash)
        self.w3.eth.get_transaction_count.assert_called_once_with(self.account.address, 'pending')
        fields = self.call.build_transaction.call_args.args[0]
        self.assertEqual((7, 107, 120000, 31337, self.account.address),
                         (fields['nonce'], fields['gasPrice'], fields['gas'], fields['chainId'], fields['from']))
        self.assertEqual(self.account.address, Account.recover_transaction(self.raw[0]))

    def test_transfer_is_a_plain_signed_coin_send_from_the_account(self):
        to = Web3.to_checksum_address('0x' + '56' * 20)
        with patch.object(chain, 'CHAIN_ID', 31337):
            self.assertEqual('0x' + 'aa' * 32, demo_mode.transfer(chain, self.account, to, 10**14))
        from eth_account._utils.legacy_transactions import Transaction
        tx = Transaction.from_bytes(self.raw[0]).as_dict()
        self.assertEqual((Web3.to_bytes(hexstr=to), 10**14, 21000, 107, 7), (tx['to'], tx['value'], tx['gas'], tx['gasPrice'], tx['nonce']))
        self.assertEqual(self.account.address, Account.recover_transaction(self.raw[0]))
        self.w3.eth.send_raw_transaction.side_effect = ValueError({'message': 'insufficient funds for gas * price + value'})
        with self.assertRaisesRegex(chain.ChainError, '가스 잔액'):
            demo_mode.transfer(chain, self.account, to, 10**14)

    def test_zero_gas_price_follows_the_mustsem_setting(self):
        with patch.object(chain, 'CHAIN_ID', 7601), patch.dict(os.environ, {'IPLOAN_ZERO_GAS_PRICE': '1'}):
            demo_mode.send(chain, self.account, 'finalApprove', [b'k' * 32])
        self.assertEqual(0, self.call.build_transaction.call_args.args[0]['gasPrice'])

    def test_revert_failed_receipt_and_missing_gas_become_readable_errors(self):
        from web3.exceptions import ContractCustomError
        selector = Web3.to_hex(Web3.keccak(text='WrongStage(bytes32)')[:4])
        self.call.estimate_gas.side_effect = ContractCustomError(selector + '00' * 32, data=selector + '00' * 32)
        with self.assertRaisesRegex(chain.ChainError, '현재 신청 단계'):
            demo_mode.send(chain, self.account, 'finalApprove', [b'k' * 32])
        self.call.estimate_gas.side_effect = ValueError({'message': 'insufficient funds for gas * price + value'})
        with self.assertRaisesRegex(chain.ChainError, '가스 잔액'):
            demo_mode.send(chain, self.account, 'finalApprove', [b'k' * 32])
        self.call.estimate_gas.side_effect = None
        self.w3.eth.wait_for_transaction_receipt.return_value = {'status': 0}
        with self.assertRaisesRegex(chain.ChainError, '실패'):
            demo_mode.send(chain, self.account, 'finalApprove', [b'k' * 32])
        self.assertEqual([], [raw for raw in self.raw[1:]])


if __name__ == '__main__':
    unittest.main()
