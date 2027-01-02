import os
import secrets
import socket
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time
from pathlib import Path

import pymysql
import uvicorn

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "api-portal"))
exe = Path(shutil.which("mysqld.exe") or "mysqld.exe").resolve()


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def support_port():
    requested = os.getenv("DEMO_SUPPORT_PORT")
    for candidate in ([int(requested)] if requested else range(18746, 18766)):
        if not 1024 <= candidate <= 65535:
            raise SystemExit("DEMO_SUPPORT_PORT must be between 1024 and 65535")
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", candidate))
            except OSError:
                continue
            return str(candidate)
    raise SystemExit("工作台端口已被占用，请设置 DEMO_SUPPORT_PORT 后重试。")


def main():
    if "--demo" not in sys.argv and "--chain" not in sys.argv:
        raise SystemExit("Use --demo")
    if not exe.is_file():
        raise SystemExit("请安装 MySQL Server 8.4 并将包含 mysqld.exe 的 bin 目录加入 PATH。")
    if not (root / "api-portal/app/demo_flow.py").is_file():
        raise SystemExit("请将 api-portal 与 support-agent 并排放置，并使用相同的演示版本。")
    if "--demo" in sys.argv:
        os.environ["DEMO_SUPPORT_PORT"] = support_port()
    ark_key = os.environ.pop("ARK_API_KEY", None)
    with tempfile.TemporaryDirectory() as tmp:
        dbport = port()
        base = [
            str(exe),
            "--no-defaults",
            f"--basedir={exe.parent.parent}",
            f"--datadir={tmp}/data",
            "--console",
        ]
        opts = dict(cwd=tmp, creationflags=sp.CREATE_NO_WINDOW)
        sp.run(base + ["--initialize-insecure"], check=True, **opts)
        proc = sp.Popen(
            base
            + [
                "--bind-address=127.0.0.1",
                "--mysqlx=OFF",
                "--skip-log-bin",
                f"--port={dbport}",
                "--innodb-lock-wait-timeout=50",
            ],
            **opts,
        )
        db = server = None
        try:
            for i in range(100):
                if proc.poll() is not None:
                    raise RuntimeError()
                try:
                    conn = pymysql.connect(
                        host="127.0.0.1", user="root", port=dbport, autocommit=True
                    )
                    break
                except pymysql.Error:
                    time.sleep(0.1)
            else:
                raise RuntimeError("MySQL startup timeout")
            c = conn.cursor()

            def read(sql, params=None):
                c.execute(sql, params)
                return c.fetchall()

            if not (
                Path(read("SELECT @@datadir")[0][0]).resolve()
                == Path(tmp, "data").resolve()
            ):
                raise RuntimeError("wrong MySQL instance")
            db = conn
            pw = secrets.token_hex(16)
            c.execute("ALTER USER USER() IDENTIFIED BY %s", (pw,))
            c.execute("CREATE DATABASE lock_demo")
            c.execute("USE lock_demo")
            os.environ.update(
                DB_NAME="lock_demo",
                DB_USER="root",
                DB_HOST="127.0.0.1",
                DB_PORT=str(dbport),
                DB_PASSWORD=pw,
                M5_WEBHOOK_SECRET=secrets.token_hex(32),
            )
            from app import db as storage
            from app import m5_async_refunds as m
            from app import refunds
            from app.m5_jobs import init_job_schema
            from app.main import app

            storage.init_db()
            m.init_m5_schema("both")
            init_job_schema()
            if "--demo" in sys.argv:
                from demo_timeline import install

                install(app, m)
            os.environ["NO_PROXY"] = "127.0.0.1,localhost"
            p = port()
            if "--demo" in sys.argv:
                from demo_messages import install_portal
                from app.demo_payments import register
                from app.demo_flow import install as install_flow
                secret = secrets.token_hex(32)
                origin = f"http://127.0.0.1:{p}"
                register(app, origin, install_flow(app, origin, secret))
                install_portal(app, secret, f"http://127.0.0.1:{p}")
            server = uvicorn.Server(
                uvicorn.Config(
                    app, host="127.0.0.1", port=p, lifespan="off", log_level="warning"
                )
            )
            t = threading.Thread(target=server.run, daemon=True)
            t.start()
            while not server.started and t.is_alive():
                time.sleep(0.02)
            if not server.started:
                raise RuntimeError("portal unavailable")
            from isolated_refund import exercise

            if "--chain" in sys.argv:
                import json

                mode = sys.argv[sys.argv.index("--chain") + 1]
                print("RESULT " + json.dumps(exercise(mode, f"http://127.0.0.1:{p}")))
                return
            exercise(
                "waiting"
                if "--demo" in sys.argv and "--waiting" in sys.argv
                else "original",
                f"http://127.0.0.1:{p}",
            )

            tid = read(
                "SELECT ticket_id FROM tickets WHERE ticket_kind='async_refund'"
            )[0][0]
            order = "ORDER-FOLLOW"
            c.execute(
                "INSERT INTO sandbox_orders(order_no,status,total_amount_minor) VALUES(%s,'paid',10000)",
                (order,),
            )

            def seed(n):
                return refunds.create_refund(
                    order_no=order,
                    amount_minor=3000,
                    currency="CNY",
                    idempotency_key="followup-test-" + str(n),
                )[0]["refund_id"]

            first = seed(1)
            second = seed(2)
            agent = Path(__file__).resolve().parents[1]
            env = dict(
                os.environ,
                PORTAL_BASE_URL=f"http://127.0.0.1:{p}",
                M2_DB_PATH=str(Path(tmp) / "turns.db"),
            )
            for k in list(env):
                if k.startswith("DB_") or "KEY" in k or "SECRET" in k:
                    env.pop(k)
            env.pop("LAB_PLANNER", None)
            env.pop("FOLLOWUP_LIVE", None)
            env.update(LAB_AUDIT="1")
            if "--run" in sys.argv and "--public-data" in sys.argv:
                if not ark_key:
                    raise RuntimeError("Missing ARK_API_KEY")
                env.update(LAB_PLANNER="ark", ARK_API_KEY=ark_key, FOLLOWUP_LIVE="1")
            if "--demo" in sys.argv:
                from app.tickets import create_user_report

                # Extra cases stay in the disposable demo database.
                other = read(
                    "SELECT refund_id FROM tickets WHERE ticket_kind='async_refund'"
                )[0][0]
                create_user_report(
                    "财务对账时，这个退款号在订单里查不到，帮忙看下退到哪单了？",
                    order_no=order, refund_id=other,
                )
                create_user_report(
                    "门店重试后返回了另一笔退款号，能帮忙核对这两次请求吗？",
                    order_no=order, refund_id=first, idempotency_key="followup-test-2",
                )
                create_user_report(
                    "客户还没收到第二笔 30 元退款，麻烦按退款号查下进度。",
                    order_no=order, refund_id=second,
                )
                create_user_report(
                    "同一单退了两次，都是 30 元，客户只收到一笔。另一笔到哪了？", order_no=order
                )
                from verify_channel_delivery import serve

                # Keep the same sandbox channel data available, withholding webhook delivery.
                with serve(m.channel_app) as channel:
                    m.CHANNEL_BASE_URL = channel
                    m.settle_channel_batch(0)
                    print("启动模式：" + ("Agent" if env.get("LAB_PLANNER")=="ark" else "规则（无需模型密钥）"), flush=True)
                    print(f"商家门户 http://127.0.0.1:{p}/", flush=True)
                    print(f"工作台 http://127.0.0.1:{env.get('DEMO_SUPPORT_PORT','18746')}/m3", flush=True)
                    env["DEMO_DIALOG_TOKEN"] = secret
                    env["LAB_QUERY_TICKET"] = tid
                    sp.run(
                        [
                            sys.executable,
                            "-B",
                            "-X",
                            "utf8",
                            "scripts/followup_demo.py",
                        ],
                        cwd=agent,
                        env=env,
                        check=True,
                    )
                return
        finally:
            if server:
                server.should_exit = True
                t.join(3)
            if db:
                try:
                    c.execute("SHUTDOWN")
                except pymysql.Error:
                    pass
            try:
                proc.wait(8)
            except sp.TimeoutExpired:
                proc.terminate()
                proc.wait()


if __name__ == "__main__":
    main()
