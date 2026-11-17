import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from langgraph.checkpoint.sqlite import SqliteSaver


DEFAULT_PASSENGER_ID = '3442 587242'
UNTITLED = '新会话'


# 管理会话列表用的记录，并与 LangGraph 保存器共享同一个 SQLite 文件。
class ChatSessions:
    def __init__(self, path: Path):
        # 同步路由可能在不同线程执行，共享连接通过下方的锁协调使用。
        self.connection = sqlite3.connect(path, check_same_thread=False)
        # sqlite3.Row 支持按列名取值，也可以用 dict(row) 转为字典。
        self.connection.row_factory = sqlite3.Row
        self.checkpointer = SqliteSaver(self.connection)
        self._turn_locks = tuple(Lock() for _ in range(64))
        try:
            # 保存器准备 checkpoints 和 writes。下面的 SQL 创建项目的会话表。
            self.checkpointer.setup()
            with self.connection:
                self.connection.execute('''
                    CREATE TABLE IF NOT EXISTS chat_sessions (
                        user_id INTEGER NOT NULL,
                        thread_id TEXT NOT NULL,
                        passenger_id TEXT NOT NULL,
                        title TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (user_id, thread_id)
                    )
                ''')
                self.connection.execute('''
                    CREATE INDEX IF NOT EXISTS chat_sessions_by_user
                    ON chat_sessions (user_id, updated_at DESC)
                ''')
        except Exception:
            self.connection.close()
            raise

    def close(self):
        self.connection.close()

    @staticmethod
    def checkpoint_id(user_id: int, thread_id: str) -> str:
        # 会话表分列存放两个 ID，LangGraph 用拼接后的字符串查找检查点。
        return f'{user_id}:{thread_id}'

    def turn_lock(self, user_id: int, thread_id: str):
        # 同一会话映射到同一把锁。用固定数量的锁协调发送、读取详情和删除。
        # Serialize turns and deletion for a thread without retaining a lock per chat.
        return self._turn_locks[hash((user_id, thread_id)) % len(self._turn_locks)]

    # 按账号读取会话摘要，最近更新的会话排在前面。
    def list(self, user_id: int) -> list[dict]:
        with self.checkpointer.lock:
            rows = self.connection.execute('''
                SELECT thread_id, COALESCE(title, ?) AS title, created_at, updated_at
                FROM chat_sessions
                WHERE user_id = ? ORDER BY updated_at DESC, thread_id
            ''', (UNTITLED, user_id)).fetchall()
        return [dict(row) for row in rows]

    # 两个 ID 共同定位一行，查不到时由接口决定如何响应。
    def get(self, user_id: int, thread_id: str) -> dict | None:
        with self.checkpointer.lock:
            row = self.connection.execute('''
                SELECT * FROM chat_sessions WHERE user_id = ? AND thread_id = ?
            ''', (user_id, thread_id)).fetchone()
        return {**dict(row), 'title': row['title'] or UNTITLED} if row else None

    # 空会话先插入列表记录。with 管理事务，RETURNING * 取回刚插入的行。
    def create(self, user_id: int, thread_id: str, passenger_id: str) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        with self.checkpointer.lock, self.connection:
            row = self.connection.execute('''
                INSERT INTO chat_sessions
                    (user_id, thread_id, passenger_id, title, created_at, updated_at)
                VALUES (?, ?, ?, NULL, ?, ?) RETURNING *
            ''', (user_id, thread_id, passenger_id, now, now)).fetchone()
        # 给返回字典一个展示标题，数据库里的 title 此时仍是 NULL。
        return {**dict(row), 'title': UNTITLED}

    def record_turn(self, user_id: int, thread_id: str, question: str | None):
        # 压缩空白并截取前 60 个字符。确认时 question 为 None。
        title = ' '.join(question.split())[:60] if question else None
        # COALESCE 保留已有标题，只有空标题才使用这次生成的文字。
        now = datetime.now(timezone.utc).isoformat()
        with self.checkpointer.lock, self.connection:
            self.connection.execute('''
                UPDATE chat_sessions SET updated_at = ?,
                    title = COALESCE(title, ?)
                WHERE user_id = ? AND thread_id = ?
            ''', (now, title, user_id, thread_id))

    def delete(self, user_id: int, thread_id: str) -> bool:
        # 三张表在同一个事务中删除。先核对当前账号确实有这段会话。
        checkpoint_id = self.checkpoint_id(user_id, thread_id)
        with self.checkpointer.lock, self.connection:
            deleted = self.connection.execute('''
                DELETE FROM chat_sessions WHERE user_id = ? AND thread_id = ?
            ''', (user_id, thread_id)).rowcount
            if deleted:
                # SqliteSaver 2.0.5 stores the thread in these two tables.
                self.connection.execute('DELETE FROM writes WHERE thread_id = ?', (checkpoint_id,))
                self.connection.execute('DELETE FROM checkpoints WHERE thread_id = ?', (checkpoint_id,))
        return bool(deleted)
