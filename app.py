"""
app.py — 하이퍼텍스트 릴레이 문학 웹사이트 (Flask)

이야기를 '트리(나무) 자료구조'로 저장합니다.
- 노드(node) : 이야기 조각 하나 (문단)
- 부모(parent): 이 조각이 이어 붙은 바로 앞 조각
- 자식(children): 이 조각 뒤에 이어 쓴 갈래들
맨 처음 조각(root)만 부모가 없습니다.

노드 하나에 저장하는 정보:
    id      : 노드를 구별하는 고유 번호
    parent  : 부모 노드의 id
    label   : 갈림길에서 보이는 선택지 문구 (예: "문을 열어 본다")
    text    : 이야기 본문
    author  : 쓴 사람
    created : 쓴 시각
"""

import hashlib
import hmac
import os
import time
import uuid

from flask import Flask, abort, redirect, render_template, request, session, url_for

from storage import get_storage

app = Flask(__name__)
db = get_storage()

# 관리자 비밀번호: 코드에 직접 쓰지 않고 '환경 변수'에서 읽습니다.
# (코드는 GitHub에 공개되므로, 비밀번호를 코드에 쓰면 누구나 볼 수 있기 때문)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
# 로그인 상태를 기억하는 쿠키를 잠그는 열쇠. 비밀번호에서 만들어 냅니다.
app.secret_key = hashlib.sha256(("relay-literature:" + ADMIN_PASSWORD).encode()).hexdigest()

ROOT_ID = "root"
START_TEXT = (
    "방과 후 아무도 없는 문학반 동아리실, 한영쌤의 책상 위에 주인 모를 낡은 노트 한 권이 놓여 있었다. "
)

# 글자 수 제한 (너무 길거나 빈 글을 막기 위해)
MAX_LABEL = 30
MAX_TEXT = 500


def ensure_root():
    """처음 실행할 때 시작 문단이 없으면 만들어 둡니다."""
    if db.get_node(ROOT_ID) is None:
        db.save_node({
            "id": ROOT_ID,
            "parent": None,
            "label": "이야기의 시작",
            "text": START_TEXT,
            "author": "차홍",
            "created": time.time(),
        })


def children_of(nodes, node_id):
    """node_id 바로 뒤에 이어진 갈래들을 먼저 쓴 순서대로 돌려줍니다."""
    kids = [n for n in nodes.values() if n["parent"] == node_id]
    return sorted(kids, key=lambda n: n["created"])


def path_to(nodes, node_id):
    """시작 문단부터 지금 노드까지 지나온 길을 돌려줍니다.
    지금 노드에서 부모, 부모의 부모 ... 순서로 거슬러 올라간 뒤 순서를 뒤집습니다."""
    path = []
    current = nodes.get(node_id)
    while current is not None:
        path.append(current)
        current = nodes.get(current["parent"]) if current["parent"] else None
    return list(reversed(path))


def build_tree(nodes, visits, node_id, depth=0):
    """전체 이야기 나무를 화면에 그리기 좋게 중첩된 모양으로 만듭니다. (재귀 함수)"""
    node = nodes[node_id]
    return {
        "node": node,
        "visits": visits.get(node_id, 0),
        "depth": depth,
        "children": [build_tree(nodes, visits, kid["id"], depth + 1)
                     for kid in children_of(nodes, node_id)],
    }


def descendants(nodes, node_id):
    """node_id와, 그 아래에 이어진 모든 갈래의 id를 모읍니다. (재귀 함수)
    문단을 지울 때 그 뒤에 이어진 갈래까지 함께 지우기 위해 씁니다.
    부모만 지우고 자식을 남기면, 자식은 갈 길이 없는 '고아 문단'이 되기 때문입니다."""
    ids = [node_id]
    for kid in children_of(nodes, node_id):
        ids += descendants(nodes, kid["id"])
    return ids


def is_admin():
    """지금 화면을 보는 사람이 관리자로 로그인했는지 확인합니다."""
    return bool(ADMIN_PASSWORD) and session.get("admin") is True


def tree_stats(tree):
    """나무 전체의 문단 수, 결말(자식이 없는 노드) 수, 가장 긴 길이를 셉니다."""
    total, endings, deepest = 1, 0, tree["depth"]
    if not tree["children"]:
        endings = 1
    for child in tree["children"]:
        t, e, d = tree_stats(child)
        total += t
        endings += e
        deepest = max(deepest, d)
    return total, endings, deepest


@app.route("/")
def home():
    return redirect(url_for("read_node", node_id=ROOT_ID))


@app.route("/node/<node_id>")
def read_node(node_id, error=None, form=None):
    ensure_root()
    nodes = db.get_all_nodes()
    node = nodes.get(node_id)
    if node is None:
        abort(404)
    if error is None:  # 글쓰기 오류로 다시 보여 줄 때는 방문 수를 세지 않습니다.
        db.add_visit(node_id)
    return render_template(
        "node.html",
        node=node,
        path=path_to(nodes, node_id),
        children=children_of(nodes, node_id),
        error=error,
        form=form or {},
        max_label=MAX_LABEL,
        max_text=MAX_TEXT,
    )


@app.route("/node/<node_id>/write", methods=["POST"])
def write_branch(node_id):
    parent = db.get_node(node_id)
    if parent is None:
        abort(404)

    label = request.form.get("label", "").strip()
    text = request.form.get("text", "").strip()
    author = request.form.get("author", "").strip() or "익명"

    # 입력 확인: 비어 있거나 너무 길면 다시 쓰게 합니다.
    error = None
    if not label or not text:
        error = "선택지 문구와 이야기를 모두 써 주세요."
    elif len(label) > MAX_LABEL:
        error = f"선택지 문구는 {MAX_LABEL}자 이내로 써 주세요."
    elif len(text) > MAX_TEXT:
        error = f"이야기는 {MAX_TEXT}자 이내로 써 주세요."
    if error:
        return read_node(node_id, error=error, form=request.form)

    new_id = uuid.uuid4().hex[:8]  # 겹치지 않는 짧은 번호
    db.save_node({
        "id": new_id,
        "parent": node_id,
        "label": label,
        "text": text,
        "author": author[:20],
        "created": time.time(),
    })
    return redirect(url_for("read_node", node_id=new_id))


@app.route("/tree")
def whole_tree():
    ensure_root()
    nodes = db.get_all_nodes()
    tree = build_tree(nodes, db.get_visits(), ROOT_ID)
    total, endings, deepest = tree_stats(tree)
    return render_template("tree.html", tree=tree, total=total,
                           endings=endings, deepest=deepest)


@app.route("/admin", methods=["GET", "POST"])
def admin():
    """관리자 페이지: 비밀번호로 로그인하면 전체 문단을 보고 지울 수 있습니다."""
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        # compare_digest: 비밀번호를 비교하는 안전한 방법
        if ADMIN_PASSWORD and hmac.compare_digest(password, ADMIN_PASSWORD):
            session["admin"] = True
            return redirect(url_for("admin"))
        error = "비밀번호가 맞지 않습니다."

    if not is_admin():
        return render_template("admin_login.html", error=error, enabled=bool(ADMIN_PASSWORD))

    ensure_root()
    nodes = db.get_all_nodes()
    tree = build_tree(nodes, db.get_visits(), ROOT_ID)
    return render_template("admin.html", tree=tree)


@app.route("/admin/delete/<node_id>", methods=["POST"])
def delete_branch(node_id):
    """문단 하나와 그 아래 갈래들을 모두 지웁니다. 관리자만 할 수 있습니다."""
    if not is_admin():
        abort(403)
    if node_id == ROOT_ID:  # 시작 문단은 지울 수 없게 막습니다.
        abort(400)
    nodes = db.get_all_nodes()
    if node_id not in nodes:
        abort(404)
    db.delete_nodes(descendants(nodes, node_id))
    return redirect(url_for("admin"))


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("home"))


if __name__ == "__main__":
    # 내 컴퓨터에서 실행: python app.py → 브라우저에서 http://127.0.0.1:5000
    app.run(debug=True)
