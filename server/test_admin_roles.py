"""Admin password route: role addresses added and revoked without a wallet, signed by the server's admin key.

Temporary SQLite; the chain reads and the broadcast are test doubles. Pinned here: off by default, the password
checks before anything is sent, and the exact contract call handed to the sender, and the MST sent to an added
address that holds almost none.
"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eth_account import Account
from web3 import Web3

_import_tmp = tempfile.TemporaryDirectory(prefix='admin-import-')
os.environ.setdefault('IPLOAN_DB_PATH', str(Path(_import_tmp.name) / 'loans.db'))
os.environ.setdefault('IPLOAN_PATENT_DB_PATH', str(Path(_import_tmp.name) / 'patents.db'))
os.environ.setdefault('IPLOAN_PATENT_UPLOAD_DIR', str(Path(_import_tmp.name) / 'uploads'))
from server import app as native  # noqa: E402
from server import admin_roles, chain, demo_mode  # noqa: E402

MANAGER = '0x' + '12' * 20
PASSWORD = 'correct horse battery'
WALLET = Web3.to_checksum_address('0x' + '34' * 20)


class AdminRolesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='admin-roles-')
        self.addCleanup(self.tmp.cleanup)
        self.signer = Account.create()
        self.settings = {'IPLOAN_ADMIN_PASSWORD': PASSWORD, 'IPLOAN_ADMIN_SIGNER_KEY': self.signer.key.hex()}
        self.held = set()               # (wallet, role) pairs on the fake chain
        self.signer_roles = ['admin']
        self.sent = []
        self.balances = {}              # wallet -> wei; missing means 0, like a new wallet
        self.transfers = []
        for target, name, value in [
            (native, 'DB_PATH', str(Path(self.tmp.name) / 'loans.db')),
            (admin_roles, 'SETTINGS', self.settings),
            (admin_roles, '_failures', []),
            (demo_mode, 'send', self.send),
            (demo_mode, 'transfer', self.transfer),
            (chain, 'balance', lambda wallet: self.balances.get(wallet, 0)),
            (chain, 'MANAGER_ADDRESS', MANAGER),
            (chain, 'config', lambda: {'enabled': True, 'managerAddress': MANAGER, 'chainId': 31337}),
            (chain, 'has_role', lambda wallet, role: (chain.address(wallet), role) in self.held),
            (chain, 'roles', lambda wallet: list(self.signer_roles)),
        ]:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        config = patch.dict(native.app.config, {'TESTING': True})
        config.start()
        self.addCleanup(config.stop)
        native.init_db()
        self.client = native.app.test_client()

    def send(self, chain_module, account, method, args):
        self.sent.append((account.address, method, args))
        return '0x' + 'ee' * 32

    def transfer(self, chain_module, account, to, value):
        self.transfers.append((account.address, to, value))
        return '0x' + 'ff' * 32

    def change(self, **changes):
        body = {'password': PASSWORD, 'role': 'BANK_ROLE', 'address': WALLET, 'grant': True, **changes}
        return self.client.post('/api/admin/roles', json=body)

    def test_right_password_sends_the_role_change_from_the_admin_signer(self):
        for role in admin_roles.ROLES:
            response = self.change(role=role, address=WALLET.lower())
            self.assertEqual(200, response.status_code, response.get_data(as_text=True))
            self.assertEqual({'status': 'confirmed', 'txHash': '0x' + 'ee' * 32}, {k: v for k, v in response.json.items() if k != 'gas'})
            self.assertEqual((self.signer.address, 'grantRole', [Web3.keccak(text=role), WALLET]), self.sent[-1])
        self.held.add((WALLET, 'BANK_ROLE'))
        self.assertEqual(200, self.change(grant=False).status_code)
        self.assertEqual((self.signer.address, 'revokeRole', [Web3.keccak(text='BANK_ROLE'), WALLET]), self.sent[-1])

    def test_a_role_already_in_the_requested_state_sends_nothing(self):
        self.assertEqual({'status': 'unchanged'}, self.change(grant=False).json)
        self.held.add((WALLET, 'BANK_ROLE'))
        self.balances[WALLET] = admin_roles.GAS_FLOOR_WEI
        self.assertEqual({'status': 'unchanged', 'gas': {'wallet': WALLET, 'status': 'enough', 'balance': str(admin_roles.GAS_FLOOR_WEI)}},
                         self.change(grant=True).json)
        self.assertEqual([], self.sent)
        self.assertEqual([], self.transfers)

    def test_an_added_address_with_almost_no_mst_gets_gas_from_the_admin_signer(self):
        self.assertEqual(10**14, admin_roles.GAS_TOP_UP_WEI)
        self.balances[WALLET] = admin_roles.GAS_FLOOR_WEI - 1
        response = self.change()
        self.assertEqual({'wallet': WALLET, 'status': 'sent', 'amount': str(10**14), 'txHash': '0x' + 'ff' * 32}, response.json['gas'])
        self.assertEqual([(self.signer.address, WALLET, 10**14)], self.transfers)
        # A wallet that already had the role but no MST gets it too when the address is added again.
        self.held.add((WALLET, 'BANK_ROLE'))
        self.balances[WALLET] = 0
        self.assertEqual('sent', self.change().json['gas']['status'])
        self.assertEqual(2, len(self.transfers))
        # Revoking sends none.
        self.assertNotIn('gas', self.change(grant=False).json)
        self.assertEqual(2, len(self.transfers))

    def test_a_failed_gas_transfer_leaves_the_role_change_done(self):
        with patch.object(demo_mode, 'transfer', side_effect=chain.ChainError('지갑의 가스 잔액이 부족합니다.')):
            response = self.change()
        self.assertEqual(200, response.status_code)
        self.assertEqual('confirmed', response.json['status'])
        self.assertEqual({'wallet': WALLET, 'status': 'failed', 'message': '관리자 지갑의 MST 잔액이 부족합니다.'}, response.json['gas'])
        with patch.object(chain, 'balance', side_effect=chain.ChainError('지갑 잔액을 읽지 못했습니다.')):
            self.assertEqual('지갑 잔액을 읽지 못했습니다.', self.change().json['gas']['message'])

    def test_a_refused_role_change_sends_no_gas(self):
        self.signer_roles = ['bank']
        self.assertEqual(409, self.change().status_code)
        self.assertEqual(403, self.change(password='wrong').status_code)
        self.assertEqual([], self.transfers)

    def test_wrong_or_missing_password_sends_nothing(self):
        for password in ('wrong', '', None, 12, PASSWORD + ' '):
            admin_roles._failures.clear()
            response = self.change(password=password)
            self.assertEqual(403, response.status_code)
            self.assertEqual('wrong_password', response.json['error'])
        self.assertEqual(403, self.client.post('/api/admin/roles', data='not json').status_code)
        self.assertEqual([], self.sent)

    def test_repeated_wrong_passwords_lock_the_route_for_a_while(self):
        for _ in range(admin_roles.FAILURE_LIMIT):
            self.assertEqual(403, self.change(password='guess').status_code)
        locked = self.change()
        self.assertEqual(429, locked.status_code)
        self.assertEqual('too_many_attempts', locked.json['error'])
        self.assertEqual([], self.sent)
        admin_roles._failures[:] = [at - admin_roles.FAILURE_WINDOW for at in admin_roles._failures]
        self.assertEqual(200, self.change().status_code)

    def test_only_the_three_participant_roles_and_real_addresses(self):
        for changes in ({'role': 'DEFAULT_ADMIN_ROLE'}, {'role': '0x' + '00' * 32}, {'role': None}, {'role': ['BANK_ROLE']},
                        {'grant': 'yes'}, {'grant': None}):
            self.assertEqual(400, self.change(**changes).status_code, changes)
        for address in ('0x1234', '0x' + '00' * 20, None, 7):
            response = self.change(address=address)
            self.assertEqual(400, response.status_code, address)
            self.assertEqual('invalid_address', response.json['error'])
        self.assertEqual([], self.sent)

    def test_signer_without_the_admin_role_and_chain_refusals_are_reported(self):
        self.signer_roles = ['bank']
        response = self.change()
        self.assertEqual(409, response.status_code)
        self.assertIn('관리자 권한이 없습니다', response.json['message'])
        self.assertEqual([], self.sent)
        self.signer_roles = ['admin']
        with patch.object(demo_mode, 'send', side_effect=chain.ChainError('지갑의 가스 잔액이 부족합니다.')):
            response = self.change()
        self.assertEqual(409, response.status_code)
        self.assertEqual('지갑의 가스 잔액이 부족합니다.', response.json['message'])

    def test_off_without_both_settings_or_with_a_short_password(self):
        for settings in ({}, {'IPLOAN_ADMIN_PASSWORD': PASSWORD}, {'IPLOAN_ADMIN_SIGNER_KEY': self.signer.key.hex()},
                         {**self.settings, 'IPLOAN_ADMIN_PASSWORD': 'short-pw-11'}, {**self.settings, 'IPLOAN_ADMIN_SIGNER_KEY': '0x1234'}):
            with patch.object(admin_roles, 'SETTINGS', settings):
                response = self.client.post('/api/admin/roles', json={'password': settings.get('IPLOAN_ADMIN_PASSWORD', ''),
                                                                    'role': 'BANK_ROLE', 'address': WALLET, 'grant': True})
                self.assertEqual(404, response.status_code)
                self.assertEqual('admin_password_disabled', response.json['error'])
                self.assertNotIn('adminPassword', self.client.get('/api/chain/config').json)
        self.assertEqual([], self.sent)

    def test_config_says_the_route_is_on_and_carries_no_secret(self):
        response = self.client.get('/api/chain/config')
        self.assertIs(True, response.json['adminPassword'])
        body = response.get_data(as_text=True)
        self.assertNotIn(PASSWORD, body)
        self.assertNotIn(self.signer.key.hex().removeprefix('0x'), body)
        self.assertNotIn(self.signer.address, body)


if __name__ == '__main__':
    unittest.main()
