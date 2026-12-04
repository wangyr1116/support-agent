from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient

import task_store
import task_workflow
from api import app


if __name__ == "__main__":
    client = TestClient(app)

    fake_result = {
        "ok": True,
        "data": "工单T1001目前处于处理中。",
        "error": None,
        "tool_calls": [
    {
        "round": 1,
        "name": "get_ticket",
        "arguments_json": '{"ticket_id": "T1001"}',
        "result": {
            "ok": True,
            "data": {
                "ticket_id": "T1001",
                "title": "FastAPI 接口返回 422",
                "status": "处理中",
            },
            "error": None,
        },
    }
],
    }

    with patch("api.run_agent", return_value=fake_result) as mock_agent:
        response = client.post(
            "/ask",
            json={"question": "查询T1001的状态"},
        )

        assert response.status_code == 200#验证接口和agent正确连接
        assert response.json() == fake_result
        mock_agent.assert_called_once_with("查询T1001的状态")

    print("接口正常请求验证通过")

    timeout = {"ok": False, "data": None, "error": "资料检索请求超时"}
    success = {"ok": True, "data": {"results": []}, "error": None}
    with TemporaryDirectory() as folder:
        db_path = Path(folder) / "tasks.db"
        with patch.object(task_store, "DB_PATH", db_path):
            missing = client.post("/ticket-tasks/unknown/resume")
            assert missing.status_code == 200 and missing.json()["error"] == "任务不存在"
            assert not db_path.exists()

            with patch.object(task_workflow, "dispatch_tool", wraps=task_workflow.dispatch_tool) as ticket_tool:
                with patch.object(task_workflow, "search_docs", side_effect=[timeout, timeout, success]) as search:
                    created = client.post("/ticket-tasks", json={"ticket_id": "T1001"})
                    assert created.status_code == 200
                    draft = created.json()
                    assert draft["status"] == "waiting_for_detail"
                    search.assert_not_called()
                    task_url = f"/ticket-tasks/{draft['task_id']}"
                    detail = {"detail": "body.email: Field required"}
                    submitted = client.post(f"{task_url}/detail", json=detail)
                    assert submitted.status_code == 200
                    first = submitted.json()
                    assert first["error"] == timeout["error"]
                    assert first["ticket"]["status"] == "处理中"
                    assert client.post("/ticket-tasks/unknown/resume").json() == missing.json()

                    resume_url = f"{task_url}/resume"
                    resumed = client.post(resume_url)
                    assert resumed.status_code == 200 and resumed.json()["data"] == success["data"]
                    assert client.post(resume_url).json()["error"] == "任务已完成"
                    assert ticket_tool.call_count == 1 and search.call_count == 3
                    assert all(detail["detail"] in call.args[0] for call in search.call_args_list)

    print("空库恢复、首次超时、继续检索和完成后再次恢复验证通过")
