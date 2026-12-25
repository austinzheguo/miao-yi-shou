"""Navigation must not create or replace the shared game session."""
import unittest
from types import SimpleNamespace
from unittest import mock

import server


class WorkspaceSessionTests(unittest.TestCase):
    def test_empty_peek_does_not_initialize_anything(self):
        with mock.patch.object(server, "_session", None), \
                mock.patch.object(server, "_play_request") as read, \
                mock.patch.object(server, "api_models") as models:
            self.assertIsNone(server.api_state(existing=True))
            read.assert_not_called()
            models.assert_not_called()

    def test_peek_resumes_existing_state_and_old_api_still_works(self):
        with mock.patch.object(server, "_session", object()), \
                mock.patch.object(server, "_play_request", return_value={"state_token": "one:5"}) as read, \
                mock.patch.object(server, "api_models", return_value=[]), \
                mock.patch.object(server.MiaiModel, "get"):
            self.assertEqual(server.api_state(existing=True)["state_token"], "one:5")
            read.assert_called_once_with(None, "get_ui_state")
            self.assertEqual(server.api_state()["state_token"], "one:5")

    def test_stale_empty_screen_cannot_replace_new_game_in_other_window(self):
        with mock.patch.object(server, "_session", None):
            first = SimpleNamespace(state_token="first:1")
            server._replace_game("empty", first)
            with self.assertRaises(server.HTTPException) as exc:
                server._replace_game("empty", object())
            self.assertEqual(exc.exception.status_code, 409)
            self.assertIs(server._session, first)
            second = SimpleNamespace(state_token="second:1")
            server._replace_game("first:1", second)
            self.assertIs(server._session, second)
