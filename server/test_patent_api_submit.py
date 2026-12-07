"""patent_api.submit: the form fields sent to the evaluation provider. No network; _open is a test double."""
import email.parser
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from server import patent_api as module


class SubmitFieldsTests(unittest.TestCase):
    def setUp(self):
        self.api = module.PatentAPI()
        self.api.token = 'test-token'
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pdf = Path(self.tmp.name) / 'patent.pdf'
        self.pdf.write_bytes(b'%PDF-1.4\n%%EOF')

    def fields(self, **kwargs):
        sent = {}

        def fake_open(path, *, data=None, headers=None, timeout=30):
            raw = b'Content-Type: ' + headers['Content-Type'].encode() + b'\r\n\r\n' + data.read()
            message = email.parser.BytesParser().parsebytes(raw)
            for part in message.get_payload():
                sent[part.get_param('name', header='content-disposition')] = part.get_payload(decode=True)
            return io.BytesIO(json.dumps({'job_id': 'job-1', 'status': 'queued'}).encode())
        with patch.object(self.api, '_open', fake_open):
            self.api.submit(self.pdf, 'x.pdf', '5058171241', **kwargs)
        return sent

    def test_patent_number_and_company_name_are_sent_but_no_bundle_fields(self):
        sent = self.fields(patent_number='10-2339451', company_name='경북햇살농원영농조합법인')
        self.assertEqual(b'5058171241', sent['business_number'])
        self.assertEqual(b'10-2339451', sent['patent_number'])
        self.assertEqual('경북햇살농원영농조합법인', sent['company_name'].decode())
        for field in ('patent_numbers', 'core_technology', 'valuation_inputs'):
            self.assertNotIn(field, sent)
        self.assertEqual(b'%PDF-1.4\n%%EOF', sent['patent_pdf'])

    def test_without_a_number_the_old_pdf_only_form_is_sent(self):
        self.assertEqual({'business_number', 'patent_pdf'}, set(self.fields()))

    def test_provider_reason_for_an_input_error_is_shown(self):
        for code, detail in ((422, '회사명을 입력해 주세요.'), (404, 'KIPRIS에서 등록공보를 받지 못했습니다.')):
            error = HTTPError('http://provider/v1/evaluations', code, 'x', {}, io.BytesIO(json.dumps({'detail': detail}).encode()))
            with patch.object(self.api.opener, 'open', side_effect=error):
                with self.assertRaises(module.PatentAPIError) as caught:
                    self.api.submit(self.pdf, 'x.pdf', '5058171241', patent_number='10-2339451')
            self.assertIn(detail, str(caught.exception))
            self.assertFalse(caught.exception.uncertain)


if __name__ == '__main__':
    unittest.main()
