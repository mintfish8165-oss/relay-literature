"""
storage.py — 이야기 조각(노드)을 저장하고 불러오는 파일

저장 방식이 두 가지입니다.
1. FileStorage  : 내 컴퓨터에서 실행할 때 story.json 파일에 저장합니다.
2. RedisStorage : Vercel에 배포했을 때 Upstash Redis(데이터베이스)에 저장합니다.

왜 두 가지가 필요할까요?
Vercel은 요청이 올 때만 프로그램을 잠깐 켰다가 끄는 '서버리스' 방식이라,
파일에 저장해도 금방 사라집니다. 그래서 배포할 때는 데이터베이스를 씁니다.

app.py는 어느 방식인지 몰라도 똑같은 함수(get_node, save_node ...)만 부르면 됩니다.
이렇게 '쓰는 쪽'과 '저장하는 쪽'을 나누는 것을 '추상화'라고 합니다.
"""

import json
import os

import requests

# Vercel에서 Upstash Redis를 연결하면 아래 환경 변수가 자동으로 생깁니다.
# (연결 방식에 따라 이름이 두 가지 중 하나라서 둘 다 확인합니다.)
REDIS_URL = os.environ.get("UPSTASH_REDIS_REST_URL") or os.environ.get("KV_REST_API_URL")
REDIS_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN") or os.environ.get("KV_REST_API_TOKEN")


class FileStorage:
    """내 컴퓨터용: story.json 파일 하나에 모든 노드와 방문 수를 저장합니다."""

    def __init__(self, path="story.json"):
        self.path = path

    def _load(self):
        # 파일이 없으면 빈 이야기로 시작합니다.
        if not os.path.exists(self.path):
            return {"nodes": {}, "visits": {}}
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_all_nodes(self):
        return self._load()["nodes"]

    def get_node(self, node_id):
        return self._load()["nodes"].get(node_id)

    def save_node(self, node):
        data = self._load()
        data["nodes"][node["id"]] = node
        self._save(data)

    def delete_nodes(self, node_ids):
        data = self._load()
        for node_id in node_ids:
            data["nodes"].pop(node_id, None)
            data["visits"].pop(node_id, None)
        self._save(data)

    def add_visit(self, node_id):
        data = self._load()
        data["visits"][node_id] = data["visits"].get(node_id, 0) + 1
        self._save(data)

    def get_visits(self):
        return self._load()["visits"]


class RedisStorage:
    """배포용: Upstash Redis에 저장합니다.

    Redis의 '해시(hash)'라는 자료형을 씁니다. 사전(dict)과 비슷합니다.
    - nodes  : {노드 id: 노드 내용(JSON 글자)}
    - visits : {노드 id: 방문 수}
    노드를 하나씩 따로 저장하기 때문에, 두 친구가 동시에 글을 써도 서로 덮어쓰지 않습니다.
    """

    def _command(self, *args):
        # Upstash는 ["HSET", "nodes", "abc", "..."] 같은 명령을 인터넷으로 보내면 실행해 줍니다.
        response = requests.post(
            REDIS_URL,
            headers={"Authorization": f"Bearer {REDIS_TOKEN}"},
            json=list(args),
            timeout=5,
        )
        response.raise_for_status()
        return response.json()["result"]

    @staticmethod
    def _pairs(flat_list):
        # Redis는 해시를 [키1, 값1, 키2, 값2, ...] 처럼 한 줄로 돌려줍니다. 이걸 사전으로 바꿉니다.
        flat_list = flat_list or []
        return dict(zip(flat_list[0::2], flat_list[1::2]))

    def get_all_nodes(self):
        raw = self._pairs(self._command("HGETALL", "nodes"))
        return {node_id: json.loads(text) for node_id, text in raw.items()}

    def get_node(self, node_id):
        text = self._command("HGET", "nodes", node_id)
        return json.loads(text) if text else None

    def save_node(self, node):
        self._command("HSET", "nodes", node["id"], json.dumps(node, ensure_ascii=False))

    def delete_nodes(self, node_ids):
        # HDEL: 해시에서 여러 칸을 한 번에 지웁니다.
        self._command("HDEL", "nodes", *node_ids)
        self._command("HDEL", "visits", *node_ids)

    def add_visit(self, node_id):
        self._command("HINCRBY", "visits", node_id, 1)

    def get_visits(self):
        raw = self._pairs(self._command("HGETALL", "visits"))
        return {node_id: int(count) for node_id, count in raw.items()}


def get_storage():
    """데이터베이스 주소가 있으면 Redis, 없으면 파일을 씁니다."""
    if REDIS_URL and REDIS_TOKEN:
        return RedisStorage()
    return FileStorage()
