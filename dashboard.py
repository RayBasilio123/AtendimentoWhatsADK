import base64
import io
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

# ─── Config ──────────────────────────────────────────────────────────────────

EVOLUTION_API_URL  = os.getenv("EVOLUTION_API_URL", "http://localhost:8080")
EVOLUTION_API_KEY  = os.getenv("EVOLUTION_API_KEY", "")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "POC-01")
ORCHESTRATOR_URL   = os.getenv("A2A_ORCHESTRATOR_URL", "http://localhost:8001")
WEBHOOK_PORT       = int(os.getenv("WEBHOOK_PORT", "8000"))
PROJECT_DIR        = Path(__file__).parent
LOG_FILE           = PROJECT_DIR / "logs" / "app.log"

# Localiza o docker mesmo que não esteja no PATH do processo Streamlit
def _find_docker() -> str:
    found = shutil.which("docker")
    if found:
        return found
    candidates = [
        r"C:\Program Files\Docker\Docker\resources\bin\docker.exe",
        r"C:\Program Files\Docker\Docker\resources\docker.exe",
        r"C:\ProgramData\DockerDesktop\version-bin\docker.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Docker\Docker\resources\bin\docker.exe"),
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return "docker"  # fallback — vai falhar mas com mensagem clara

DOCKER_EXE = _find_docker()

AGENTS = [
    ("Gateway",      WEBHOOK_PORT, "/health"),
    ("Orquestrador", 8001,         "/"),
    ("Vendas",       8002,         "/"),
    ("Suporte",      8003,         "/"),
    ("Financeiro",   8004,         "/"),
]

# ─── Page setup ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="POC Enterprise",
    page_icon="🤖",
    layout="wide",
)

st.title("🤖 POC Enterprise — Dashboard")

tab_docker, tab_logs, tab_chat, tab_human, tab_wpp = st.tabs([
    "🐳  Docker & Status",
    "📋  Logs",
    "💬  Chat com Agente",
    "👤  Atendimento Humano",
    "📱  WhatsApp / QR Code",
])

# ─── Helpers — sistema ───────────────────────────────────────────────────────

def run_cmd(cmd: list[str]) -> tuple[str, str, int]:
    # Substitui "docker" pelo caminho completo encontrado
    resolved = [DOCKER_EXE if c == "docker" else c for c in cmd]
    try:
        result = subprocess.run(
            resolved, capture_output=True, text=True, cwd=str(PROJECT_DIR)
        )
        return result.stdout, result.stderr, result.returncode
    except FileNotFoundError:
        return "", f"Docker não encontrado em: {DOCKER_EXE}", 1


def check_health(port: int, path: str = "/") -> bool:
    try:
        r = httpx.get(f"http://localhost:{port}{path}", timeout=3)
        # 405 = servidor online mas endpoint só aceita POST (agentes A2A)
        return r.is_success or r.status_code == 405
    except Exception:
        return False


PID_FILE = PROJECT_DIR / "logs" / "main.pid"


def start_main_app() -> str:
    """Inicia main.py em background e salva o PID."""
    if get_main_app_pid():
        return "já rodando"
    PID_FILE.parent.mkdir(exist_ok=True)
    log_out = open(PROJECT_DIR / "logs" / "app.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(PROJECT_DIR / "main.py")],
        stdout=log_out,
        stderr=log_out,
        cwd=str(PROJECT_DIR),
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    PID_FILE.write_text(str(proc.pid))
    return f"iniciado (PID {proc.pid})"


def get_main_app_pid() -> int | None:
    """Retorna o PID se main.py estiver rodando, None caso contrário."""
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text().strip())
        # Verifica se o processo ainda existe
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True
            )
            if str(pid) in result.stdout:
                return pid
        else:
            os.kill(pid, 0)
            return pid
    except (ValueError, ProcessLookupError, PermissionError):
        pass
    PID_FILE.unlink(missing_ok=True)
    return None


def stop_main_app() -> str:
    """Para o processo main.py pelo PID salvo."""
    pid = get_main_app_pid()
    if not pid:
        return "não estava rodando"
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True)
        else:
            os.kill(pid, 15)
        PID_FILE.unlink(missing_ok=True)
        return f"parado (PID {pid})"
    except Exception as e:
        return f"erro ao parar: {e}"


def docker_available() -> bool:
    return Path(DOCKER_EXE).exists() if DOCKER_EXE != "docker" else bool(shutil.which("docker"))


def get_docker_containers() -> list[dict]:
    stdout, _, rc = run_cmd(["docker", "compose", "ps", "--format", "json"])
    if rc != 0 or not stdout.strip():
        return []
    text = stdout.strip()
    # Docker Compose pode retornar array JSON ou NDJSON dependendo da versão
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass
    containers = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            try:
                containers.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return containers


def get_docker_logs(service: str = "", lines: int = 200) -> str:
    cmd = ["docker", "compose", "logs", "--tail", str(lines), "--no-color"]
    if service:
        cmd.append(service)
    stdout, stderr, _ = run_cmd(cmd)
    return stdout or stderr or "(sem output)"


def get_app_logs(lines: int = 200) -> str:
    if not LOG_FILE.exists():
        return (
            f"Arquivo {LOG_FILE} não encontrado.\n"
            "Certifique-se de que main.py está rodando — "
            "ele grava logs em logs/app.log automaticamente."
        )
    with open(LOG_FILE, encoding="utf-8", errors="replace") as f:
        all_lines = f.readlines()
    return "".join(all_lines[-lines:]) or "(arquivo vazio)"

# ─── Helpers — handoff ───────────────────────────────────────────────────────

HANDOFFS_URL = f"http://localhost:{WEBHOOK_PORT}/handoffs/"


def fetch_handoffs() -> list[dict]:
    try:
        r = httpx.get(HANDOFFS_URL, timeout=5)
        r.raise_for_status()
        return r.json()
    except Exception:
        return []


def _handoff_url(phone: str, action: str) -> str:
    base = HANDOFFS_URL.rstrip("/")
    return f"{base}/{phone}/{action}"


def send_human_reply(phone: str, text: str) -> tuple[bool, str]:
    try:
        r = httpx.post(_handoff_url(phone, "reply"), json={"text": text}, timeout=10)
        if r.is_success:
            return True, ""
        return False, f"HTTP {r.status_code}: {r.text}"
    except Exception as e:
        return False, str(e)


def resolve_handoff_api(phone: str) -> bool:
    try:
        r = httpx.post(_handoff_url(phone, "resolve"), timeout=5)
        return r.is_success
    except Exception:
        return False


# ─── Helpers — agente ────────────────────────────────────────────────────────

def chat_with_orchestrator(message: str, session_id: str) -> str:
    task_id = str(uuid.uuid4())
    payload = {
        "jsonrpc": "2.0",
        "id": task_id,
        "method": "tasks/send",
        "params": {
            "id": task_id,
            "sessionId": session_id,
            "message": {
                "role": "user",
                "parts": [{"type": "text", "text": message}],
            },
            "metadata": {"phone": "dashboard_user", "name": "Dashboard"},
        },
    }
    try:
        r = httpx.post(ORCHESTRATOR_URL, json=payload, timeout=60)
        r.raise_for_status()
        parts = (
            r.json()
            .get("result", {})
            .get("status", {})
            .get("message", {})
            .get("parts", [])
        )
        return (
            " ".join(p.get("text", "") for p in parts if p.get("type") == "text")
            or "Agente não retornou texto."
        )
    except httpx.ConnectError:
        return "❌ Orquestrador offline. Inicie com `python main.py`."
    except httpx.HTTPStatusError as e:
        return f"❌ Erro HTTP {e.response.status_code}: {e.response.text}"
    except Exception as e:
        return f"❌ Erro inesperado: {e}"

# ─── Helpers — Evolution API ──────────────────────────────────────────────────

def _evo_headers() -> dict:
    return {"apikey": EVOLUTION_API_KEY, "Content-Type": "application/json"}


def _list_all_instances() -> list[dict]:
    """Retorna todas as instâncias via GET /instance/all."""
    try:
        r = httpx.get(
            f"{EVOLUTION_API_URL}/instance/all",
            headers={"apikey": EVOLUTION_API_KEY},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        return data.get("data", data) if isinstance(data, dict) else data
    except Exception:
        return []


def get_instance_status(name: str) -> dict:
    for inst in _list_all_instances():
        if inst.get("name") == name:
            return inst
    return {}


def get_qr_code(name: str) -> dict:
    """
    Evolution Go: POST /instance/connect com token da instância como apikey,
    depois lê o campo qrcode do /instance/all.
    """
    try:
        # Busca o token da instância
        token = None
        for inst in _list_all_instances():
            if inst.get("name") == name:
                token = inst.get("token")
                break
        if not token:
            return {"error": f"Instância '{name}' não encontrada"}

        # Dispara a conexão (popula o campo qrcode)
        r = httpx.post(
            f"{EVOLUTION_API_URL}/instance/connect",
            headers={"apikey": token, "Content-Type": "application/json"},
            json={"name": name},
            timeout=15,
        )
        if not r.is_success:
            return {"error": f"HTTP {r.status_code}: {r.text}"}

        # Aguarda o QR code ser gerado
        import time
        time.sleep(2)

        # Lê o qrcode do campo da instância
        for inst in _list_all_instances():
            if inst.get("name") == name:
                qr = inst.get("qrcode", "")
                if qr:
                    return {"base64": qr, "connected": inst.get("connected", False)}
                if inst.get("connected"):
                    return {"connected": True, "message": "Instância já está conectada"}
                return {"error": "QR code não gerado ainda. Tente novamente."}

        return {"error": "Instância não encontrada após conexão"}
    except Exception as e:
        return {"error": str(e)}


def create_instance(name: str) -> dict:
    """Evolution Go: POST /instance/create com name + token (uuid) no body."""
    try:
        r = httpx.post(
            f"{EVOLUTION_API_URL}/instance/create",
            headers={"apikey": EVOLUTION_API_KEY, "Content-Type": "application/json"},
            json={"name": name, "token": str(uuid.uuid4())},
            timeout=15,
        )
        data = r.json()
        if not r.is_success:
            return {"error": data.get("error", r.text)}
        return data.get("data", data)
    except Exception as e:
        return {"error": str(e)}


def delete_instance(name: str) -> dict:
    """Evolution Go: DELETE /instance/delete/{uuid} — usa o id, não o nome."""
    try:
        inst_id = None
        for inst in _list_all_instances():
            if inst.get("name") == name:
                inst_id = inst.get("id")
                break
        if not inst_id:
            return {"error": f"Instância '{name}' não encontrada"}

        r = httpx.delete(
            f"{EVOLUTION_API_URL}/instance/delete/{inst_id}",
            headers={"apikey": EVOLUTION_API_KEY},
            timeout=15,
        )
        data = r.json()
        if not r.is_success:
            return {"error": data.get("error", r.text)}
        return data
    except Exception as e:
        return {"error": str(e)}


def render_qr(result: dict):
    """Extrai e exibe QR code de uma resposta da Evolution API."""
    qr_b64 = (
        result.get("base64")
        or result.get("qrcode", {}).get("base64")
        or result.get("data", {}).get("base64")
        or ""
    )
    qr_str = (
        result.get("code")
        or result.get("qrcode", {}).get("code")
        or ""
    )

    if qr_b64:
        if "," in qr_b64:
            qr_b64 = qr_b64.split(",", 1)[1]
        st.image(
            base64.b64decode(qr_b64),
            caption="Escaneie com o WhatsApp",
            width=280,
        )
        st.success("Abra WhatsApp → Aparelhos conectados → Conectar aparelho")
        return

    if qr_str:
        try:
            import qrcode  # type: ignore

            qr = qrcode.QRCode(box_size=6, border=2)
            qr.add_data(qr_str)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            st.image(buf.getvalue(), caption="Escaneie com o WhatsApp", width=280)
            st.success("Abra WhatsApp → Aparelhos conectados → Conectar aparelho")
        except ImportError:
            st.code(qr_str, language="text")
            st.info("Instale `qrcode[pil]` para renderizar a imagem.")
        return

    st.warning("QR Code não disponível — a instância pode já estar conectada.")
    with st.expander("Resposta completa da API"):
        st.json(result)


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1 — DOCKER & STATUS
# ═══════════════════════════════════════════════════════════════════════════════

with tab_docker:
    st.subheader("Containers Docker")

    _docker_ok = docker_available()

    col_r, col_up, col_dn = st.columns([1, 1, 1])
    with col_r:
        if st.button("🔄 Atualizar", use_container_width=True):
            st.rerun()
    with col_up:
        if st.button("▶️ Iniciar Docker", use_container_width=True, disabled=not _docker_ok):
            out, err, rc = run_cmd(
                ["docker", "compose", "up", "-d", "postgres", "evolution-api"]
            )
            if rc == 0:
                st.toast("Containers iniciados!", icon="✅")
            else:
                st.error(f"Erro ao iniciar:\n{err}")
    with col_dn:
        if st.button("⏹️ Parar Docker", use_container_width=True, disabled=not _docker_ok):
            out, err, rc = run_cmd(["docker", "compose", "down"])
            if rc == 0:
                st.toast("Containers parados!", icon="✅")
            else:
                st.error(f"Erro ao parar:\n{err}")

    if not _docker_ok:
        st.warning(
            "Docker não encontrado no PATH. Instale o "
            "[Docker Desktop](https://www.docker.com/products/docker-desktop/) "
            "e reinicie o terminal para usar os containers."
        )
    else:
        containers = get_docker_containers()
        if not containers:
            st.info(
                "Nenhum container rodando. "
                "Clique em **Iniciar Docker** ou execute:\n\n"
                "`docker compose up -d postgres evolution-api`"
            )
        else:
            cols = st.columns(len(containers))
            for col, c in zip(cols, containers):
                name   = c.get("Name",    c.get("name",    "?"))
                status = c.get("Status",  c.get("status",  "?"))
                svc    = c.get("Service", c.get("service", name))
                up     = "up" in status.lower() or "running" in status.lower()
                col.metric(
                    label=svc,
                    value="🟢 Up" if up else "🔴 Down",
                    delta=status,
                )

    st.divider()
    st.subheader("Agentes Python")

    _pid = get_main_app_pid()
    _app_running = _pid is not None

    ca, cb, cc = st.columns([1, 1, 2])
    with ca:
        if st.button(
            "▶️ Iniciar Agentes",
            use_container_width=True,
            disabled=_app_running,
        ):
            msg = start_main_app()
            st.toast(f"main.py: {msg}", icon="🚀")
            st.rerun()
    with cb:
        if st.button(
            "⏹️ Parar Agentes",
            use_container_width=True,
            disabled=not _app_running,
        ):
            msg = stop_main_app()
            st.toast(f"main.py: {msg}", icon="🛑")
            st.rerun()
    with cc:
        if _app_running:
            st.success(f"main.py rodando — PID {_pid}")
        else:
            st.warning("main.py não está rodando")

    cols = st.columns(len(AGENTS))
    for col, (name, port, path) in zip(cols, AGENTS):
        ok = check_health(port, path)
        col.metric(
            label=name,
            value="🟢 Online" if ok else "🔴 Offline",
            delta=f"porta {port}",
        )

    st.divider()
    st.subheader("Evolution API")

    try:
        httpx.get(f"{EVOLUTION_API_URL}/", timeout=3)
        st.success(f"🟢 Respondendo em `{EVOLUTION_API_URL}`")
    except Exception:
        st.error(f"🔴 Não acessível em `{EVOLUTION_API_URL}`")

    st.divider()
    st.subheader("Langfuse — Observabilidade LLM")

    _lf_pub  = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    _lf_host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
    if _lf_pub:
        st.success(f"🟢 Langfuse configurado — host: `{_lf_host}`")
        st.caption(
            f"Acesse o dashboard em [{_lf_host}]({_lf_host}) para ver traces, "
            "scores de handoff e métricas dos agentes."
        )
    else:
        st.warning(
            "⚪ Langfuse não configurado — traces desativados. "
            "Adicione `LANGFUSE_PUBLIC_KEY` e `LANGFUSE_SECRET_KEY` no seu `.env` "
            "para habilitar a rastreabilidade das chamadas LLM."
        )


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — LOGS
# ═══════════════════════════════════════════════════════════════════════════════

with tab_logs:
    st.subheader("Visualizador de Logs")

    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        _log_options = ["Aplicação Python  (logs/app.log)"]
        if docker_available():
            _log_options += [
                "Docker — todos os serviços",
                "Docker — evolution-api",
                "Docker — postgres",
            ]
        source = st.selectbox("Fonte", _log_options)
    with c2:
        n_lines = st.number_input(
            "Últimas linhas", min_value=50, max_value=2000, value=200, step=50
        )
    with c3:
        st.write("")
        st.write("")
        if st.button("🔄 Atualizar logs", use_container_width=True):
            st.rerun()

    if source.startswith("Aplicação"):
        logs = get_app_logs(n_lines)
    elif source.endswith("todos os serviços"):
        logs = get_docker_logs(lines=n_lines)
    elif source.endswith("evolution-api"):
        logs = get_docker_logs("evolution-api", n_lines)
    else:
        logs = get_docker_logs("postgres", n_lines)

    st.code(logs, language="text")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3 — CHAT
# ═══════════════════════════════════════════════════════════════════════════════

with tab_chat:
    st.subheader("Chat com o Agente")
    st.caption(
        "Conversa diretamente com o Orquestrador — sem passar pelo WhatsApp. "
        "O agente classifica a intenção e responde como faria para um cliente real."
    )

    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    if "chat_session_id" not in st.session_state:
        st.session_state.chat_session_id = f"dashboard_{uuid.uuid4().hex[:8]}"

    c_sid, c_clr = st.columns([3, 1])
    with c_sid:
        st.caption(f"Session ID: `{st.session_state.chat_session_id}`")
    with c_clr:
        if st.button("🗑️ Nova conversa", use_container_width=True):
            st.session_state.chat_history = []
            st.session_state.chat_session_id = f"dashboard_{uuid.uuid4().hex[:8]}"
            st.rerun()

    # Input fixo no topo — evita o salto do chat_input dentro de abas
    with st.form("chat_form", clear_on_submit=True):
        col_input, col_send = st.columns([5, 1])
        with col_input:
            prompt = st.text_input(
                "Mensagem", placeholder="Digite sua mensagem...", label_visibility="collapsed"
            )
        with col_send:
            submitted = st.form_submit_button("Enviar", use_container_width=True)

    if submitted and prompt.strip():
        user_msg = prompt.strip()
        st.session_state.chat_history.append({"role": "user", "content": user_msg})
        with st.spinner("Processando..."):
            reply = chat_with_orchestrator(user_msg, st.session_state.chat_session_id)
        st.session_state.chat_history.append({"role": "assistant", "content": reply})
        st.rerun()

    # Área de mensagens com altura fixa e scroll
    msgs = st.container(height=450)
    for msg in st.session_state.chat_history:
        with msgs:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4 — ATENDIMENTO HUMANO
# ═══════════════════════════════════════════════════════════════════════════════

AGENT_LABEL = {"sales": "Vendas", "support": "Suporte", "financial": "Financeiro"}

with tab_human:
    st.subheader("Atendimento Humano")
    st.caption(
        "Quando um agente IA transfere um cliente, o atendimento aparece aqui. "
        "Responda diretamente pelo WhatsApp do cliente."
    )

    c_refresh, _ = st.columns([1, 4])
    with c_refresh:
        if st.button("🔄 Atualizar", key="refresh_human"):
            st.rerun()

    handoffs = fetch_handoffs()

    if not handoffs:
        st.info("Nenhum atendimento humano pendente no momento.")
    else:
        # Lista lateral + painel de conversa
        total_unread = sum(h.get("unread", 0) for h in handoffs)
        if total_unread:
            st.warning(f"🔔 {total_unread} mensagem(ns) não lida(s) de clientes")

        # Selectbox para escolher qual atendimento ver
        options = {
            f"{h['name']} ({h['phone']}) — {AGENT_LABEL.get(h['agent_origin'], h['agent_origin'])} "
            f"{'🔴 ' + str(h['unread']) + ' nova(s)' if h['unread'] else ''}".strip(): h["phone"]
            for h in handoffs
        }
        selected_label = st.selectbox("Selecionar atendimento", list(options.keys()))
        selected_phone = options[selected_label]
        session = next(h for h in handoffs if h["phone"] == selected_phone)

        col_info, col_resolve = st.columns([3, 1])
        with col_info:
            origin = AGENT_LABEL.get(session["agent_origin"], session["agent_origin"])
            st.markdown(
                f"**Cliente:** {session['name']} &nbsp;|&nbsp; "
                f"**Tel:** `{session['phone']}` &nbsp;|&nbsp; "
                f"**Origem:** {origin} &nbsp;|&nbsp; "
                f"**Status:** `{session['status']}`"
            )
        with col_resolve:
            if st.button("✅ Encerrar atendimento", use_container_width=True):
                if resolve_handoff_api(selected_phone):
                    st.success("Atendimento encerrado. Próximas mensagens voltarão para a IA.")
                    st.rerun()
                else:
                    st.error("Erro ao encerrar. A aplicação está rodando?")

        # Resumo gerado pela IA
        with st.expander("📋 Resumo da conversa (gerado pela IA)", expanded=True):
            st.markdown(f"**Motivo da transferência:** {session['reason']}")
            st.divider()
            st.markdown(session["summary"])

        st.divider()

        # Histórico de mensagens
        st.markdown("**Histórico da conversa com o atendente**")
        messages = session.get("messages", [])
        if not messages:
            st.caption("Nenhuma mensagem ainda após a transferência.")
        else:
            for msg in messages:
                role     = msg["role"]
                content  = msg["content"]
                ts       = msg.get("timestamp", "")[:16].replace("T", " ")
                if role == "customer":
                    with st.chat_message("user"):
                        st.markdown(content)
                        st.caption(f"Cliente · {ts}")
                else:
                    with st.chat_message("assistant"):
                        st.markdown(content)
                        st.caption(f"Atendente · {ts}")

        # Campo de resposta
        st.divider()
        st.markdown("**Responder ao cliente**")
        reply_text = st.text_area(
            "Mensagem", key=f"reply_{selected_phone}", height=100,
            placeholder="Digite sua resposta aqui..."
        )
        if st.button("📤 Enviar resposta", use_container_width=True):
            if not reply_text.strip():
                st.warning("Digite uma mensagem antes de enviar.")
            else:
                ok, err = send_human_reply(selected_phone, reply_text.strip())
                if ok:
                    st.success("Mensagem enviada!")
                    st.rerun()
                else:
                    st.error(f"Erro ao enviar: {err}")


# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5 — WHATSAPP / QR CODE
# ═══════════════════════════════════════════════════════════════════════════════

with tab_wpp:
    st.subheader("WhatsApp — Gerenciar Instância")  # tab 5

    WEBHOOK_URL = f"http://host.docker.internal:{WEBHOOK_PORT}/webhook/evolution"
    col_wh, col_test = st.columns([3, 1])
    with col_wh:
        st.info(f"**Webhook global configurado:** `{WEBHOOK_URL}`")
    with col_test:
        if st.button("🧪 Testar webhook", use_container_width=True):
            try:
                r = httpx.post(
                    f"http://localhost:{WEBHOOK_PORT}/webhook/evolution",
                    json={"event": "ping", "instance": "test", "data": {}},
                    timeout=5,
                )
                st.success(f"Webhook respondeu: HTTP {r.status_code}")
            except Exception as e:
                st.error(f"Webhook inacessível: {e}")

    st.divider()
    st.subheader("Instâncias ativas")

    col_lst, col_ref = st.columns([4, 1])
    with col_ref:
        if st.button("🔄", key="refresh_instances", help="Atualizar lista"):
            st.rerun()

    instances = _list_all_instances()
    if not instances:
        st.warning("Nenhuma instância encontrada ou Evolution API offline.")
    else:
        for inst in instances:
            name      = inst.get("name", "?")
            connected = inst.get("connected", False)
            jid       = inst.get("jid", "")
            token     = inst.get("token", "")
            number    = jid.split(":")[0] if jid else "—"
            icon      = "🟢" if connected else "🔴"

            with st.expander(f"{icon} **{name}** — {'+' + number if number != '—' else 'não conectado'}"):
                c1, c2 = st.columns(2)
                c1.markdown(f"**Status:** {'Conectado' if connected else 'Desconectado'}")
                c1.markdown(f"**Número:** `{number}`")
                c2.markdown(f"**Token:** `{token[:8]}...`")
                c2.markdown(f"**JID:** `{jid or '—'}`")

                btn_col1, btn_col2 = st.columns(2)
                with btn_col1:
                    if st.button("📷 QR Code", key=f"qr_{name}", use_container_width=True):
                        with st.spinner("Gerando QR..."):
                            result = get_qr_code(name)
                        if "error" in result:
                            st.error(result["error"])
                        elif result.get("connected"):
                            st.success("✅ Já está conectado!")
                        else:
                            render_qr(result)
                with btn_col2:
                    confirm_key = f"confirm_del_{name}"
                    if confirm_key not in st.session_state:
                        st.session_state[confirm_key] = False
                    if not st.session_state[confirm_key]:
                        if st.button("🗑️ Deletar", key=f"del_{name}", use_container_width=True):
                            st.session_state[confirm_key] = True
                            st.rerun()
                    else:
                        if st.button("⚠️ Confirmar exclusão", key=f"del_confirm_{name}",
                                     use_container_width=True, type="primary"):
                            result = delete_instance(name)
                            st.session_state[confirm_key] = False
                            if "error" in result:
                                st.error(result["error"])
                            else:
                                st.success(f"Instância `{name}` removida.")
                                st.rerun()

    st.divider()

    c_inst, c_btn = st.columns([2, 1])
    with c_inst:
        instance_name = st.text_input(
            "Nome da instância (do seu .env)", value=EVOLUTION_INSTANCE
        )
    with c_btn:
        st.write("")
        st.write("")
        ver_status = st.button("🔍 Ver status", use_container_width=True)

    if ver_status:
        with st.spinner("Consultando Evolution API..."):
            status = get_instance_status(instance_name)
        if "error" in status:
            st.error(f"Erro: {status['error']}")
        elif not status:
            st.warning(f"Instância `{instance_name}` não encontrada.")
        else:
            conn = (
                status.get("connectionStatus")
                or status.get("instance", {}).get("connectionStatus", "?")
            )
            icon = "🟢" if conn == "open" else "🟡" if conn == "connecting" else "🔴"
            st.info(f"{icon} Status: **{conn}**")
            with st.expander("Dados completos"):
                st.json(status)

    st.divider()

    col_qr, col_new, col_del = st.columns(3)

    # ── QR Code ──────────────────────────────────────────────────────────────
    with col_qr:
        st.markdown("#### 📷 Conectar / Reconectar")
        st.caption("Gera QR Code para escanear com o WhatsApp.")
        if st.button("Gerar QR Code", use_container_width=True):
            with st.spinner("Buscando QR Code..."):
                result = get_qr_code(instance_name)
            if "error" in result:
                st.error(f"Erro: {result['error']}")
            elif result.get("connected"):
                st.success("✅ Instância já está conectada ao WhatsApp!")
            else:
                render_qr(result)

    # ── Nova instância ────────────────────────────────────────────────────────
    with col_new:
        st.markdown("#### ➕ Nova instância")
        st.caption("Cria uma instância com um nome diferente.")
        new_name = st.text_input("Nome", placeholder="ex: POC-02", key="new_inst_name")
        if st.button("Criar instância", use_container_width=True):
            if not new_name.strip():
                st.warning("Digite um nome.")
            else:
                with st.spinner("Criando..."):
                    result = create_instance(new_name.strip())
                if "error" in result:
                    st.error(f"Erro: {result['error']}")
                else:
                    st.success(f"Instância `{new_name}` criada!")
                    with st.expander("Detalhes"):
                        st.json(result)

    # ── Deletar instância ─────────────────────────────────────────────────────
    with col_del:
        st.markdown("#### 🗑️ Remover instância")
        st.caption("Desconecta o WhatsApp e remove a instância.")
        del_name = st.text_input(
            "Nome a remover", value=instance_name, key="del_inst_name"
        )
        confirm = st.checkbox("Confirmar exclusão")
        if st.button(
            "Deletar instância",
            use_container_width=True,
            disabled=not confirm,
        ):
            with st.spinner("Removendo..."):
                result = delete_instance(del_name)
            if "error" in result:
                st.error(f"Erro: {result['error']}")
            else:
                st.success(f"Instância `{del_name}` removida.")
                with st.expander("Resposta"):
                    st.json(result)
