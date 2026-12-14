"""从 .env.local 生成仅供 Docker EMQX 挂载的账户和最小权限 ACL。"""

import csv
import io
import json
import os
import re
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values
from pydantic import ValidationError

from backend.app.config import DEVICE_PATTERN, Settings, USERNAME_PATTERN

GENERATED = ROOT / ".runtime" / "emqx"


def main():
    # Compose 只需 MQTT 配置，不会把数据库连接令牌传给 EMQX。
    compose_env = dotenv_values(ROOT / ".env.local", encoding="utf-8-sig")
    os.environ.update({
        key: value for key, value in compose_env.items()
        if key and value is not None and key.startswith(
            ("AGRI_MQTT_", "AGRI_DEVICES", "AGRI_SIMULATOR_DEVICES", "AGRI_EMQX_")
        )
    })
    try:
        settings = Settings()
    except ValidationError as error:
        raise SystemExit(f".env.local 中的 MQTT 配置不合格：{error}") from error

    if not settings.mqtt_host or not settings.influx_url or not settings.mqtt_tls:
        raise SystemExit(
            "请在 .env.local 配置 AGRI_MQTT_HOST、AGRI_INFLUX_URL 和 AGRI_MQTT_TLS=true。"
        )
    users = {
        settings.mqtt_device_username: settings.mqtt_device_password,
        settings.mqtt_username: settings.mqtt_password,
    }
    if len(users) != 2:
        raise SystemExit("ESP32 与后端必须使用不同的 MQTT 用户名。")
    if any(not re.fullmatch(DEVICE_PATTERN, device) for device in settings.device_ids):
        raise SystemExit("AGRI_DEVICES 或 AGRI_SIMULATOR_DEVICES 含无效设备编号。")
    if any(not re.fullmatch(USERNAME_PATTERN, user) for user in users):
        raise SystemExit("ESP32 和后端 MQTT 用户名只能使用 3–48 位 ASCII 安全字符。")
    secrets = (*users.values(), settings.emqx_dashboard_password, settings.emqx_node_cookie)
    if any(secret.startswith("REPLACE_") for secret in secrets):
        raise SystemExit("请先将 .env.local 中的演示密钥替换成独立的随机凭据。")
    passwords = (*users.values(), settings.emqx_dashboard_password)
    if any(len(secret) < 20 or "\n" in secret or "\r" in secret for secret in passwords):
        raise SystemExit("ESP32、后端和 EMQX Dashboard 密码必须至少 20 位且不含换行。")
    if len(set(passwords)) != len(passwords):
        raise SystemExit("ESP32、后端和 EMQX Dashboard 必须使用不同密码。")
    if len(settings.emqx_node_cookie) < 32 or any(
        character.isspace() for character in settings.emqx_node_cookie
    ):
        raise SystemExit("EMQX 节点 Cookie 必须至少 32 位且不含空格。")
    if settings.emqx_node_cookie in passwords:
        raise SystemExit("EMQX 节点 Cookie 必须与其他服务凭据不同。")
    certificate_directory = ROOT / "deploy" / "emqx" / "certs"
    required_certificates = [
        certificate_directory / "fullchain.pem",
        certificate_directory / "privkey.pem",
        certificate_directory / "ca.crt",
    ]
    if any(not path.is_file() for path in required_certificates):
        raise SystemExit(
            "请先将域名匹配的 TLS 证书链、私钥和客户端可信 CA 放入 "
            "deploy/emqx/certs/。"
        )
    try:
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls_context.load_cert_chain(
            certfile=str(required_certificates[0]), keyfile=str(required_certificates[1])
        )
        device_context = ssl.create_default_context(cafile=str(required_certificates[2]))
        device_context.check_hostname = True
        device_context.verify_mode = ssl.CERT_REQUIRED
    except (OSError, ssl.SSLError) as error:
        raise SystemExit(f"MQTT TLS 证书、私钥或 CA 配置无效：{error}") from error

    GENERATED.mkdir(parents=True, exist_ok=True)
    rows = io.StringIO(newline="")
    writer = csv.DictWriter(
        rows, fieldnames=("user_id", "password", "is_superuser"), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(
        {"user_id": username, "password": password, "is_superuser": "false"}
        for username, password in users.items()
    )
    permissions = []
    for device in settings.device_ids:
        identity = f"{{username, {json.dumps(settings.mqtt_device_username)}}}"
        topic = f'["hejian/devices/{device}/telemetry"]'
        # EMQX file ACL treats operation details as deny predicates. Deny each
        # disallowed combination before allowing the device's own telemetry topic.
        permissions.extend([
            f"{{deny, {identity}, {{publish, {{qos, 0}}}}, {topic}}}.",
            f"{{deny, {identity}, {{publish, {{qos, 2}}}}, {topic}}}.",
            f"{{deny, {identity}, {{publish, {{retain, true}}}}, {topic}}}.",
            f"{{allow, {identity}, publish, {topic}}}.",
        ])
    permissions.extend([
        (
            f"{{allow, {{username, {json.dumps(settings.mqtt_username)}}}, "
            'subscribe, ["hejian/devices/+/telemetry"]}.'
        ),
        "{deny, all}.",
    ])
    base_hocon = f"""# Generated from the MQTT settings in the ignored project .env.local file.
mqtt {{
  allow_anonymous = false
}}
authentication = [
  {{
    enable = true
    mechanism = password_based
    backend = built_in_database
    user_id_type = username
    password_hash_algorithm {{ name = pbkdf2 }}
    bootstrap_file = "/opt/emqx/etc/hejian/auth-built-in-db-bootstrap.csv"
    bootstrap_type = plain
  }}
]
authorization {{
  no_match = deny
  deny_action = ignore
  cache {{ enable = false }}
  sources = [
    {{
      type = file
      enable = true
      path = "/opt/emqx/etc/hejian/acl.conf"
    }}
  ]
}}
listeners.tcp.default {{
  enable = true
  bind = "0.0.0.0:1883"
}}
listeners.ssl.default {{
  enable = true
  bind = "0.0.0.0:8883"
  ssl_options {{
    certfile = "/opt/emqx/etc/certs/fullchain.pem"
    keyfile = "/opt/emqx/etc/certs/privkey.pem"
  }}
}}
"""
    paths = {
        GENERATED / "base.hocon": base_hocon,
        GENERATED / "auth-built-in-db-bootstrap.csv": rows.getvalue(),
        GENERATED / "acl.conf": (
            "%% Generated from AGRI_DEVICES, AGRI_SIMULATOR_DEVICES and AGRI_MQTT_* in .env.local.\n"
            + "\n".join(permissions) + "\n"
        ),
    }
    for path, contents in paths.items():
        path.write_text(contents, encoding="utf-8", newline="\n")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    print("EMQX 设备与后端凭据已生成到被 Git 忽略的 .runtime/emqx。")
    print("修改设备白名单或凭据后重新运行此脚本。")


if __name__ == "__main__":
    main()
