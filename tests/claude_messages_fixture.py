"""Serve deterministic Messages API replies to the real Claude CLI, without model access."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading


def stream_events(message):
    yield {'type': 'message_start', 'message': {**message, 'content': [], 'stop_reason': None}}
    for index, block in enumerate(message['content']):
        if block['type'] == 'tool_use':
            empty = {**block, 'input': {}}
            delta = {'type': 'input_json_delta', 'partial_json': json.dumps(block['input'])}
        else:
            empty = {'type': 'text', 'text': ''}
            delta = {'type': 'text_delta', 'text': block['text']}
        yield {'type': 'content_block_start', 'index': index, 'content_block': empty}
        yield {'type': 'content_block_delta', 'index': index, 'delta': delta}
        yield {'type': 'content_block_stop', 'index': index}
    yield {'type': 'message_delta', 'delta': {
        'stop_reason': message['stop_reason'], 'stop_sequence': None,
    }, 'usage': {'output_tokens': 20}}
    yield {'type': 'message_stop'}


@contextmanager
def messages_api(respond):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path.split('?')[0] == '/v1/messages/count_tokens':
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"input_tokens":200}')
                return
            if self.path.split('?')[0] != '/v1/messages':
                self.send_error(404)
                return
            requests.append(body)
            block = respond(body)
            message = {
                'id': f'msg_fixture_{len(requests)}', 'type': 'message', 'role': 'assistant',
                'model': body['model'], 'content': [block], 'stop_sequence': None,
                'stop_reason': 'tool_use' if block['type'] == 'tool_use' else 'end_turn',
                'usage': {'input_tokens': 200, 'output_tokens': 20},
            }
            self.send_response(200)
            streaming = body.get('stream')
            self.send_header('Content-Type', 'text/event-stream' if streaming else 'application/json')
            self.end_headers()
            if streaming:
                for event in stream_events(message):
                    self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            else:
                self.wfile.write(json.dumps(message).encode())
            self.wfile.flush()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
