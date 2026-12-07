"""The checked web3 client is kept between reads; what is read from the contract is not. No RPC calls."""
import unittest
from unittest.mock import Mock, patch

from web3 import Web3

from server import chain

MANAGER = '0x' + '12' * 20


class ClientReuseTest(unittest.TestCase):
    def setUp(self):
        chain._clients.clear()
        self.addCleanup(chain._clients.clear)
        self.w3 = Mock()
        self.w3.eth.chain_id = chain.CHAIN_ID
        self.w3.eth.get_code.return_value = b'\x60'
        self.w3.eth.block_number = 10
        self.manager = self.w3.eth.contract.return_value
        self.manager.address = MANAGER
        self.manager.functions.contractVersion().call.return_value = 2
        self.manager.functions.tokenMediaVersion().call.return_value = 2
        self.manager.functions.getRoleMemberCount().call.return_value = 0
        for patcher in (patch.object(chain, 'MANAGER_ADDRESS', MANAGER), patch.object(chain, 'Web3', wraps=Web3)):
            self.web3_class = patcher.start()
            self.addCleanup(patcher.stop)
        self.web3_class.return_value = self.w3

    def test_checked_client_is_reused_until_it_expires_or_a_read_fails(self):
        self.assertIs(chain._manager()[1], chain._manager()[1])
        self.assertEqual(1, self.web3_class.call_count)
        self.assertEqual(1, self.w3.eth.get_code.call_count)
        # A failed read drops the client, so the next read connects and checks the chain ID and contract code again.
        self.manager.functions.hasRole.side_effect = ConnectionError('rpc down')
        with self.assertRaises(chain.ChainError):
            chain.require_role(MANAGER, 'BANK_ROLE')
        chain._manager()
        self.assertEqual(2, self.web3_class.call_count)
        with patch.object(chain, 'CLIENT_SECONDS', 0):
            chain._clients.clear()
            chain._manager()
            chain._manager()
        self.assertEqual(4, self.web3_class.call_count)

    def test_wrong_chain_or_missing_contract_is_never_kept(self):
        self.w3.eth.get_code.return_value = b''
        for _ in range(2):
            with self.assertRaisesRegex(chain.ChainError, '계약이 없습니다'):
                chain._manager()
        self.assertEqual(2, self.web3_class.call_count)
        self.assertEqual({}, chain._clients)

    def test_constants_are_read_once_and_role_members_every_time(self):
        first, second = chain.config(), chain.config()
        self.assertEqual((2, 2), (first['contractVersion'], second['tokenMediaVersion']))
        for name in ('contractVersion', 'tokenMediaVersion', 'tokenMediaGateway', 'accessSBT', 'debtNFT'):
            self.assertEqual(1, getattr(self.manager.functions, name).return_value.call.call_count, name)
        # Three roles, read on each config(): a role granted or revoked on chain is seen by the next request.
        self.assertEqual(6, self.manager.functions.getRoleMemberCount.return_value.call.call_count)

    def test_another_manager_object_never_gets_the_kept_constants(self):
        chain.config()
        other = Mock()
        other.functions.contractVersion().call.return_value = 1
        self.assertEqual(1, chain._constant(other, 'contractVersion'))
        self.assertEqual(2, chain._constant(self.manager, 'contractVersion'))


if __name__ == '__main__':
    unittest.main()
