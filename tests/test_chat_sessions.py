import os
import sqlite3
import sys
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from main import Server
from utils.jwt_utils import create_token


# 用可预测的小图测试会话保存和恢复，避免依赖外部模型回复。
def compile_test_graph(checkpointer):
    def reply(state):
        text = state['messages'][-1].content
        if text == '上一句是什么？':
            text = state['messages'][-3].content
        return {'messages': [AIMessage(content=f'收到：{text}')]}

    builder = StateGraph(MessagesState)
    builder.add_node('reply', reply)
    builder.add_node('confirm', lambda _: {'messages': [AIMessage(content='已执行')]})
    builder.add_conditional_edges(
        START, lambda state: 'confirm' if state['messages'][-1].content == '预订' else 'reply',
    )
    builder.add_edge('reply', END)
    builder.add_edge('confirm', END)
    return builder.compile(checkpointer=checkpointer, interrupt_before=['confirm'])


class ChatSessionTests(unittest.TestCase):
    # 每个用例有自己的临时会话库，测试结束时自动清理。
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_path = Path(directory.name) / 'chat_checkpoints.sqlite'

    @contextmanager
    # 每次创建新的 FastAPI 实例，同一用例内仍可打开同一份 SQLite 文件。
    def client(self, user_id=1):
        graph_module = ModuleType('graph_chat.finally_graph')
        graph_module.compile_graph = compile_test_graph
        server = Server()
        server.init_app()
        with (
            patch.dict(os.environ, {'CHAT_DB_PATH': str(self.db_path)}),
            patch.dict(sys.modules, {'graph_chat.finally_graph': graph_module}),
            TestClient(server.app, headers={'Authorization': f'Bearer {create_token(f"{user_id}:test")}'}) as client,
        ):
            yield client

    def test_chat_resumes_after_app_restart_and_deletion_removes_all_rows(self):
        with self.client() as client:
            response = client.post('/api/sessions/')
            self.assertEqual(response.status_code, 201)
            thread = response.json()['thread_id']
            path = f'/api/sessions/{thread}/'
            self.assertEqual(client.get(path).json()['messages'], [])
            response = client.post(path + 'messages/', json={'user_input': '巴塞尔有哪些酒店？'})
            self.assertEqual(response.json()['assistant'], '收到：巴塞尔有哪些酒店？')

        with self.client() as client:
            sessions = client.get('/api/sessions/').json()
            self.assertEqual(sessions[0]['title'], '巴塞尔有哪些酒店？')
            self.assertEqual(len(client.get(path).json()['messages']), 2)
            response = client.post(path + 'messages/', json={'user_input': '上一句是什么？'})
            self.assertEqual(response.json()['assistant'], '收到：巴塞尔有哪些酒店？')
            self.assertEqual(client.delete(path).status_code, 204)
            self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.post(path + 'messages/', json={'user_input': '继续'}).status_code, 404)
            self.assertEqual(client.get('/api/sessions/').json(), [])

        # 直接检查三张表，确认删除已经落实到数据库。
        with closing(sqlite3.connect(self.db_path)) as connection:
            for table in ('chat_sessions', 'checkpoints', 'writes'):
                self.assertEqual(connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)

    def test_waiting_confirmation_survives_restart_and_can_only_be_resumed_once(self):
        with self.client() as client:
            response = client.post('/api/graph/', json={'user_input': '预订'})
            self.assertTrue(response.json()['confirmation_required'])
            path = f"/api/sessions/{response.json()['thread_id']}/"

        with self.client() as client:
            self.assertTrue(client.get(path).json()['confirmation_required'])
            response = client.post(path + 'messages/', json={'user_input': 'y'})
            self.assertEqual(response.json()['assistant'], '已执行')
            self.assertFalse(response.json()['confirmation_required'])
            self.assertEqual(client.post(path + 'messages/', json={'user_input': 'y'}).status_code, 409)

    def test_legacy_thread_ids_are_scoped_by_login(self):
        thread = 'same-id'
        path = f'/api/sessions/{thread}/'
        config = {'configurable': {'thread_id': thread}}
        with self.client(1) as client:
            self.assertEqual(client.post('/api/graph/', json={'user_input': '账号一', 'config': config}).status_code, 200)
        with self.client(2) as client:
            self.assertEqual(client.get('/api/sessions/').json(), [])
            self.assertEqual(client.get(path).status_code, 404)
            self.assertEqual(client.delete(path).status_code, 404)
            self.assertEqual(client.post('/api/graph/', json={'user_input': '账号二', 'config': config}).status_code, 200)
            self.assertEqual(client.get(path).json()['messages'][0]['content'], '账号二')
            self.assertEqual(client.delete(path).status_code, 204)
        with self.client(1) as client:
            self.assertEqual(client.get(path).json()['messages'][0]['content'], '账号一')

    def test_page_can_load_before_login_but_session_api_requires_login(self):
        with self.client() as client:
            client.headers.clear()
            self.assertEqual(client.get('/static/chat/index.html').status_code, 200)
            self.assertEqual(client.get('/static/chat/chat.js').status_code, 200)
            self.assertEqual(client.get('/api/sessions/').status_code, 401)


if __name__ == '__main__':
    unittest.main()
