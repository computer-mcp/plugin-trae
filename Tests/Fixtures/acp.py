#!/usr/bin/env python3
"""Deterministic ACP peer; never contacts a model or uses vendor credentials."""

import json
import os
import sys
from pathlib import Path

scenario = os.environ.get('TRAE_FIXTURE', 'normal')
if sys.argv[1:] == ['--version']:
    version = '0.207.2' if scenario == 'wrong-native-version' else '0.207.1'
    print(f'traecli {version} (public edition)')
    raise SystemExit(0)

Path('native-process.json').write_text(json.dumps({'pid': os.getpid(), 'argv': sys.argv[1:]}))
prompt_id = None
permission_waiting = False
native_id = 'native-session'


def send(value):
    print(json.dumps({'jsonrpc': '2.0', **value}), flush=True)


def result(identifier, value):
    send({'id': identifier, 'result': value})


def update(session=native_id):
    send({'method': 'session/update', 'params': {
        'sessionId': session,
        'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'fixture'},
                   '_meta': {'exact_integer': 9007199254740993}},
    }})


for line in sys.stdin:
    message = json.loads(line)
    method, identifier = message.get('method'), message.get('id')
    if method == 'initialize':
        version = '0.207.1-tob' if scenario != 'wrong-version' else '0.207.2-tob'
        capabilities = {} if scenario == 'missing-capabilities' else {
            'loadSession': True, 'sessionCapabilities': {'resume': {}, 'fork': {}, 'close': {}},
        }
        result(identifier, {'protocolVersion': 1, 'agentInfo': {'name': 'traecli-acp', 'version': version},
                            'agentCapabilities': capabilities})
    elif method in ('session/new', 'session/load', 'session/resume', 'session/fork'):
        if scenario == 'auth':
            send({'id': identifier, 'error': {'code': -32000, 'message': 'Authentication required'}})
            continue
        if scenario == 'wrong-session':
            update('another-session')
        if method in ('session/load', 'session/resume'):
            native_id = message['params']['sessionId']
            result(identifier, {})
        else:
            if method == 'session/fork':
                native_id = 'forked-native-session'
            result(identifier, {'sessionId': native_id})
    elif method == 'session/prompt':
        prompt_id = identifier
        if scenario == 'wrong-correlation':
            result('unknown', {'stopReason': 'end_turn'})
        elif scenario == 'duplicate-json':
            print('{"jsonrpc":"2.0","id":3,"result":{},"result":{}}', flush=True)
        elif scenario == 'oversized':
            sys.stdout.write('x' * (1_048_576 + 1))
            sys.stdout.flush()
        elif scenario == 'bad-stop':
            result(identifier, {'stopReason': 'invented'})
        elif scenario == 'eof':
            raise SystemExit(0)
        elif scenario in ('permission', 'permission-cancel', 'permission-early-result', 'permission-wrong-session'):
            permission_waiting = True
            send({'id': 'approval-1', 'method': 'session/request_permission', 'params': {
                'sessionId': 'foreign-session' if scenario == 'permission-wrong-session' else native_id,
                'toolCall': {'toolCallId': 'tool-1', 'title': 'Fixture file write', 'kind': 'edit'},
                'options': [
                    {'optionId': 'once', 'kind': 'allow_once', 'name': 'Allow once'},
                    {'optionId': 'always', 'kind': 'allow_always', 'name': 'Allow always'},
                    {'optionId': 'reject', 'kind': 'reject_once', 'name': 'Reject once'},
                ],
            }})
            if scenario == 'permission-early-result':
                result(prompt_id, {'stopReason': 'end_turn'})
        elif scenario == 'cancel':
            Path('prompt-started').touch()
        elif scenario == 'client-method':
            send({'id': 'unsupported', 'method': 'fs/write_text_file', 'params': {'sessionId': native_id}})
        else:
            update(native_id)
            result(identifier, {'stopReason': 'end_turn'})
    elif method == 'session/cancel':
        Path('cancel-seen').touch()
        result(prompt_id, {'stopReason': 'cancelled'})
    elif method == 'session/close':
        result(identifier, {})
    elif identifier == 'approval-1':
        Path('permission-outcome.json').write_text(json.dumps(message))
        permission_waiting = False
        if scenario != 'permission-cancel':
            result(prompt_id, {'stopReason': 'end_turn'})
    elif identifier == 'unsupported':
        Path('unsupported-outcome.json').write_text(json.dumps(message))
        result(prompt_id, {'stopReason': 'end_turn'})
