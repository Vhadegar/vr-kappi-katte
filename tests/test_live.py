import queue
from unittest.mock import Mock

import pytest

from kk.live import await_url, stop


def test_tunnel_url_parses_official_https_host_only():
    messages = queue.Queue()
    messages.put('Tunnel starting; see https://developers.cloudflare.com/')
    messages.put('| https://example-table-counter.trycloudflare.com |')
    assert await_url(Mock(), messages) == 'https://example-table-counter.trycloudflare.com'


def test_tunnel_exit_does_not_report_a_live_url():
    messages = queue.Queue()
    messages.put('failed to connect')
    messages.put(None)
    with pytest.raises(ValueError, match='Could not create'):
        await_url(Mock(), messages)


def test_cleanup_only_terminates_a_running_owned_process():
    process = Mock()
    process.poll.return_value = 0
    stop(process)
    process.terminate.assert_not_called()
    process.poll.return_value = None
    stop(process)
    process.terminate.assert_called_once()
