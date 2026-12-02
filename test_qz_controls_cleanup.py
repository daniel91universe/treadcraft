import json
from pathlib import Path
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app import TreadmillApp
from qz_discovery import QzService, SERVICE_TYPE
from qz_ws_client import QzConnectionError, QzSaveReceipt, verify_qz


class QzControlsTests(unittest.TestCase):
    saved_endpoint = 'ws://192.168.1.11:12345/'

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.addCleanup(self.close_root)
        self.enterContext(patch('app.DiscoveryControls'))
        self.enterContext(patch('app.load_qz_endpoint', return_value=self.saved_endpoint))
        self.saved = self.enterContext(patch('app.save_qz_endpoint'))
        self.app = TreadmillApp(self.root)

    def close_root(self):
        for callback in self.root.tk.call('after', 'info'):
            self.root.after_cancel(callback)
        self.root.destroy()

    def buttons(self, widget):
        found = []
        for child in widget.winfo_children():
            if child.winfo_class() in ('TButton', 'Button'):
                found.append(child.cget('text'))
            found.extend(self.buttons(child))
        return found

    def test_removed_buttons_and_preserved_actions(self):
        texts = self.buttons(self.root)
        self.assertNotIn('Test Connection', texts)
        self.assertNotIn('Reconnect to QZ', texts)
        for text in ('Send to QZ', 'Export XML', 'QZ Devices'):
            self.assertIn(text, texts)

    def test_manual_ui_removed_but_endpoint_configuration_retained(self):
        self.assertFalse(hasattr(self.app, 'qz_manual_panel'))
        texts = self.buttons(self.root)
        self.assertNotIn('Manual address…', texts)
        self.assertNotIn('Verify manual address', texts)
        self.app.qz_address.set('ws://192.168.1.12:12345/')
        self.assertEqual(self.app.qz_address.get(), 'ws://192.168.1.12:12345/')

    def test_internal_manual_verifier_and_reconnect_remain(self):
        self.app.start_qz_operation = Mock()
        self.app.test_qz_connection()
        self.assertIs(self.app.start_qz_operation.call_args.args[0], verify_qz)
        self.app.last_qz_endpoint = 'ws://192.168.1.12:12345/'
        self.app.reconnect_to_qz()
        self.assertEqual(self.app.qz_address.get(), self.app.last_qz_endpoint)
        self.assertTrue(self.app.start_qz_operation.call_args.kwargs['verification'])

    def run_operation(self, verification):
        self.app.qz_address.set('ws://192.168.1.12:12345/')
        async def operation(address):
            return address if verification else SimpleNamespace(name='test', row_count=8)
        def thread(**kwargs):
            return SimpleNamespace(start=kwargs['target'])
        with patch('app.Thread', side_effect=thread):
            self.app.start_qz_operation(operation, 'Testing', verification=verification)

    def test_cancel_is_visible_only_during_verification(self):
        self.assertFalse(self.app.qz_cancel_button.winfo_manager())
        self.run_operation(True)
        self.assertEqual(self.app.qz_cancel_button.winfo_manager(), 'grid')
        self.app.poll_qz_operation()
        self.assertFalse(self.app.qz_cancel_button.winfo_manager())
        self.saved.assert_called_once()

    def test_cancelled_verification_does_not_persist(self):
        self.run_operation(True)
        self.app.cancel_qz_verification()
        self.app.poll_qz_operation()
        self.saved.assert_not_called()
        self.assertIn('cancelled', self.app.qz_status.get())

    def test_send_does_not_offer_unsafe_cancel(self):
        self.run_operation(False)
        self.assertFalse(self.app.qz_cancel_button.winfo_manager())
        self.app.poll_qz_operation()
        self.assertIn('8 rows', self.app.qz_status.get())

    def test_no_endpoint_gives_actionable_message(self):
        self.app.qz_address.set('')
        self.app.send_to_qz()
        self.assertIn('QZ Devices', self.app.qz_status.get())

    def stub_qz_transfer(self):
        fixture = Path(__file__).with_name('examples') / '3x3000mt.json'
        self.app.blocks = json.loads(fixture.read_text(encoding='utf-8'))['blocks']
        send = self.enterContext(patch('app.save_training_program', new_callable=AsyncMock))
        send.return_value = QzSaveReceipt('test', 8)
        worker = self.enterContext(patch(
            'app.Thread', side_effect=lambda **kwargs: SimpleNamespace(start=kwargs['target'])
        ))
        return send, worker

    def verify_selected_service(self, endpoints, *, outcome, cancel=False):
        service = QzService('Test.' + SERVICE_TYPE, endpoints)
        with patch('app.verify_service', new_callable=AsyncMock) as verify:
            if isinstance(outcome, Exception):
                verify.side_effect = outcome
            else:
                verify.return_value = outcome
            self.app.connect_discovered_qz(service)
            verify.assert_awaited_once_with(service)
        if cancel:
            self.app.cancel_qz_verification()
        self.app.poll_qz_operation()

    def assert_send_requires_verification(self, send, worker):
        worker.reset_mock()
        send.reset_mock()
        self.app.main_buttons['Send to QZ'].invoke()
        if self.app.qz_result is not None:
            self.app.poll_qz_operation()
        worker.assert_not_called()
        send.assert_not_awaited()
        self.saved.assert_not_called()
        self.assertEqual(self.app.last_qz_endpoint, self.saved_endpoint)
        status = self.app.qz_status.get()
        self.assertIn('QZ Devices', status)
        self.assertIn('verify', status.lower())

    def test_failed_candidate_verification_blocks_send_and_preserves_saved_endpoint(self):
        send, worker = self.stub_qz_transfer()
        for candidate in ('ws://192.168.1.12:12345/', self.saved_endpoint):
            with self.subTest(candidate=candidate):
                self.verify_selected_service((candidate,), outcome=QzConnectionError('Refused'))
                self.assert_send_requires_verification(send, worker)

    def test_cancelled_candidate_verification_blocks_send_and_preserves_saved_endpoint(self):
        send, worker = self.stub_qz_transfer()
        candidate = 'ws://192.168.1.12:12345/'
        self.verify_selected_service((candidate,), outcome=candidate, cancel=True)
        self.assert_send_requires_verification(send, worker)

    def test_send_uses_confirmed_endpoint_including_alternative(self):
        send, worker = self.stub_qz_transfer()
        endpoints = ('ws://192.168.1.12:12345/', 'ws://192.168.1.13:12345/')
        for confirmed in endpoints:
            with self.subTest(confirmed=confirmed):
                self.saved.reset_mock()
                self.verify_selected_service(endpoints, outcome=confirmed)
                self.saved.assert_called_once_with(confirmed)
                send.reset_mock()
                worker.reset_mock()
                self.app.main_buttons['Send to QZ'].invoke()
                self.app.send_to_qz()
                worker.assert_called_once()
                self.assertEqual(send.await_count, 1)
                self.assertEqual(send.await_args.args[0], confirmed)
                self.app.poll_qz_operation()

    def test_send_at_startup_uses_previously_saved_endpoint(self):
        send, worker = self.stub_qz_transfer()
        self.app.main_buttons['Send to QZ'].invoke()
        worker.assert_called_once()
        self.assertEqual(send.await_count, 1)
        self.assertEqual(send.await_args.args[0], self.saved_endpoint)
        self.saved.assert_not_called()


if __name__ == '__main__':
    unittest.main()
