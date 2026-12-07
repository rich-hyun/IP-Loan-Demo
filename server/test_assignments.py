"""Assignment rules edited on admin.html: stored in SQLite, imported once from .env, guarded by the admin password.

Temporary SQLite; chain.config is a test double. No RPC calls.
"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eth_account import Account
from web3 import Web3

_import_tmp = tempfile.TemporaryDirectory(prefix='assign-import-')
os.environ.setdefault('IPLOAN_DB_PATH', str(Path(_import_tmp.name) / 'loans.db'))
os.environ.setdefault('IPLOAN_PATENT_DB_PATH', str(Path(_import_tmp.name) / 'patents.db'))
os.environ.setdefault('IPLOAN_PATENT_UPLOAD_DIR', str(Path(_import_tmp.name) / 'uploads'))
from server import app as native  # noqa: E402
from server import admin_roles, assignments, chain, demo_mode  # noqa: E402

PASSWORD = 'correct horse battery'
A = lambda n: Web3.to_checksum_address('0x' + n * 40)  # noqa: E731
R1, R2, R3 = A('1'), A('2'), A('3')
E1, E2, E3 = A('4'), A('5'), A('6')
B1, B2 = A('7'), A('8')
OUTSIDER = A('9')
ENV_OFF = {'IPLOAN_ASSIGNMENT_EVALUATOR': '', 'IPLOAN_ASSIGNMENT_BANK': '', 'IPLOAN_ASSIGNMENT_BY_BORROWER': ''}


class AssignmentRulesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='assign-')
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {'enabled': True, 'roleMembers': {'BORROWER_ROLE': [R1, R2, R3], 'EVALUATOR_ROLE': [E1, E2, E3], 'BANK_ROLE': [B1, B2]}}
        self.signer = Account.create()
        self.settings = {'IPLOAN_ADMIN_PASSWORD': PASSWORD, 'IPLOAN_ADMIN_SIGNER_KEY': self.signer.key.hex()}
        self.balances = {}  # wallet -> wei; missing means plenty, so only the gas test sees transfers
        self.transfers = []
        for target, name, value in [
            (native, 'DB_PATH', str(Path(self.tmp.name) / 'loans.db')),
            (admin_roles, 'SETTINGS', self.settings),
            (admin_roles, '_failures', []),
            (chain, 'config', lambda: self.cfg),
            (chain, 'balance', lambda wallet: self.balances.get(wallet, 10**18)),
            (demo_mode, 'transfer', lambda _chain, account, to, value: self.transfers.append((account.address, to, value)) or '0x' + 'ff' * 32),
        ]:
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        config = patch.dict(native.app.config, {'TESTING': True})
        config.start()
        self.addCleanup(config.stop)
        self.client = native.app.test_client()

    def init(self, env=None):
        with patch.dict(os.environ, {**ENV_OFF, **(env or {})}):
            native.init_db()

    def preferred(self, borrower, field):
        with native.app.app_context():
            return assignments.preferred(native.get_db(), borrower, field)

    def save(self, **body):
        return self.client.post('/api/admin/assignments', json={'password': PASSWORD, **body})

    def test_env_settings_are_copied_in_and_again_only_when_they_change(self):
        env = {'IPLOAN_ASSIGNMENT_EVALUATOR': E2, 'IPLOAN_ASSIGNMENT_BANK': B2,
               'IPLOAN_ASSIGNMENT_BY_BORROWER': f'{R1.lower()}={E1}/{B1}, bad=entry'}
        self.init(env)
        self.assertEqual((E1, B1), (self.preferred(R1, 'evaluator'), self.preferred(R1, 'bank')))
        self.assertEqual((E2, B2), (self.preferred(R3, 'evaluator'), self.preferred(R3, 'bank')))
        self.assertEqual(200, self.save(borrower='*', evaluator='', bank='').status_code)
        self.init(env)  # a restart with the same .env keeps what was saved on admin.html
        self.assertEqual(('', ''), (self.preferred(R3, 'evaluator'), self.preferred(R3, 'bank')))
        self.assertEqual(E1, self.preferred(R1, 'evaluator'))
        self.init({'IPLOAN_ASSIGNMENT_EVALUATOR': E3, 'IPLOAN_ASSIGNMENT_BANK': B1})  # an edited .env replaces the rules
        self.assertEqual((E3, B1), (self.preferred(R1, 'evaluator'), self.preferred(R1, 'bank')))
        self.assertEqual([], self.client.get('/api/admin/assignments').json['rules'])

    def test_borrower_rule_then_default_then_random(self):
        self.init()
        self.assertEqual('', self.preferred(R1, 'evaluator'))
        self.save(borrower='*', evaluator=E2, bank=B2)
        self.save(borrower=R1.lower(), evaluator=E3, bank='')
        self.assertEqual((E3, B2), (self.preferred(R1, 'evaluator'), self.preferred(R1, 'bank')))
        self.assertEqual((E2, B2), (self.preferred(R2, 'evaluator'), self.preferred(R2, 'bank')))
        listing = self.client.get('/api/admin/assignments').json
        self.assertEqual({'borrower': '*', 'evaluator': E2, 'bank': B2}, {k: listing['default'][k] for k in ('borrower', 'evaluator', 'bank')})
        self.assertEqual([(R1, E3, '')], [(r['borrower'], r['evaluator'], r['bank']) for r in listing['rules']])
        self.assertEqual(200, self.save(borrower=R1, remove=True).status_code)
        self.assertEqual(E2, self.preferred(R1, 'evaluator'))
        self.assertEqual([], self.client.get('/api/admin/assignments').json['rules'])

    def test_a_new_evaluator_takes_effect_without_a_restart(self):
        self.init({'IPLOAN_ASSIGNMENT_EVALUATOR': E1})
        self.cfg['roleMembers']['EVALUATOR_ROLE'].append(OUTSIDER)  # just granted on admin.html
        self.assertEqual(200, self.save(borrower=R2, evaluator=OUTSIDER).status_code)
        with native.app.app_context():
            pick = chain.select_evaluator(self.cfg, R2, assignments.preferred(native.get_db(), R2, 'evaluator'))
        self.assertEqual(OUTSIDER, pick)

    def test_saving_sends_gas_to_a_named_evaluator_or_bank_with_almost_no_mst(self):
        self.init()
        self.balances.update({E1: 0, B1: admin_roles.GAS_FLOOR_WEI})
        response = self.save(borrower=R1, evaluator=E1, bank=B1)
        self.assertEqual(200, response.status_code)
        self.assertEqual([('sent', E1), ('enough', B1)], [(g['status'], g['wallet']) for g in response.json['gas']])
        self.assertEqual([(self.signer.address, E1, admin_roles.GAS_TOP_UP_WEI)], self.transfers)
        self.assertEqual([], self.save(borrower='*', evaluator='', bank='').json['gas'])  # random picks: nobody named
        self.assertEqual([], self.save(borrower=R1, remove=True).json['gas'])
        self.assertEqual(1, len(self.transfers))

    def test_rules_name_only_current_role_holders(self):
        self.init()
        for body in (dict(borrower=OUTSIDER, evaluator=E1), dict(borrower=R1, evaluator=B1),
                     dict(borrower=R1, bank=E1), dict(borrower='*', evaluator='not-an-address'),
                     dict(borrower=R1, evaluator=E1, bank=E1)):
            response = self.save(**body)
            self.assertEqual(400, response.status_code, body)
        self.assertEqual(400, self.save(borrower='*', remove=True).status_code)
        self.assertEqual([], self.client.get('/api/admin/assignments').json['rules'])
        self.cfg['roleMembers']['EVALUATOR_ROLE'].append(R1)
        self.assertEqual(400, self.save(borrower=R1, evaluator=R1).status_code)  # never the borrower's own reviewer

    def test_password_is_required_and_the_route_is_off_without_it(self):
        self.init()
        for password in ('wrong', '', None):
            admin_roles._failures.clear()
            response = self.client.post('/api/admin/assignments', json={'password': password, 'borrower': '*', 'evaluator': E1})
            self.assertEqual(403, response.status_code)
        self.settings['IPLOAN_ADMIN_PASSWORD'] = ''
        self.assertEqual(404, self.save(borrower='*', evaluator=E1).status_code)
        self.assertEqual('', self.preferred(R1, 'evaluator'))

    def test_a_rule_naming_a_revoked_holder_fails_instead_of_falling_back(self):
        with self.assertRaises(chain.ChainError):
            chain.select_evaluator(self.cfg, R1, OUTSIDER)
        with patch.dict(os.environ, {'IPLOAN_ASSIGNMENT_EVALUATOR': E1}):
            self.assertIn(chain.select_evaluator(self.cfg, R1, ''), [E1, E2, E3])  # '' = random, .env not consulted


if __name__ == '__main__':
    unittest.main()
