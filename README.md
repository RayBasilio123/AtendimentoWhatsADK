# AtendimentoWhatsADK — Multi-Agent WhatsApp System

Sistema de atendimento automatizado via WhatsApp com múltiplos agentes de IA especializados, construído com **Google ADK**, **Gemini 2.5 Flash**, **Evolution API** e **Langfuse**. Um agente orquestrador classifica a intenção do cliente e delega para agentes de Vendas, Suporte ou Financeiro — com transferência automática para atendente humano quando necessário.

---

## Sumário

- [Visão Geral](#visão-geral)
- [Pré-requisitos](#pré-requisitos)
- [Como Rodar](#como-rodar)
- [Transferência para Humano](#transferência-para-humano-handoff)
- [Observabilidade com Langfuse](#observabilidade-com-langfuse)
- [Dashboard Streamlit](#dashboard-streamlit)
- [Arquitetura](#arquitetura)
- [Agentes](#agentes)
- [Estrutura do Projeto](#estrutura-do-projeto)
- [Solução de Problemas](#solução-de-problemas)
- [Limitações do POC](#limitações-do-poc)

---

## Visão Geral

```
Cliente WhatsApp → Evolution API → Webhook (8000) → Orquestrador (8001)
                                                           ↓
                                   Vendas (8002) | Suporte (8003) | Financeiro (8004)
                                                           ↓
                                           [se precisar de humano]
                                                           ↓
                                     Dashboard Streamlit → Atendente → WhatsApp
```

A aplicação sobe **5 servidores FastAPI simultâneos**:

| Servidor | Porta | Função |
|----------|-------|--------|
| Gateway/Webhook | 8000 | Recebe eventos WhatsApp + API de handoff |
| Orquestrador | 8001 | Classifica intenção e roteia |
| Vendas | 8002 | Apresenta planos e registra leads |
| Suporte | 8003 | FAQ e abertura de chamados |
| Financeiro | 8004 | Consulta faturas e boletos |

---

## Pré-requisitos

| Ferramenta | Como verificar |
|-----------|---------------|
| Python 3.11+ | `python --version` |
| Docker Desktop | `docker --version` |
| Docker Compose v2+ | `docker compose version` |
| Git | `git --version` |
| ngrok (desenvolvimento local) | `ngrok version` |

Contas necessárias:
- **Google AI Studio** — `GOOGLE_API_KEY` gratuita em [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
- **Langfuse** *(opcional)* — [us.cloud.langfuse.com](https://us.cloud.langfuse.com)

---

## Como Rodar

### 1. Clone o repositório

```bash
git clone https://github.com/RayBasilio123/AtendimentoWhatsADK.git
cd AtendimentoWhatsADK
```

### 2. Ambiente Python

```bash
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows CMD
.venv\Scripts\activate.bat

# Windows PowerShell
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### 3. Variáveis de ambiente

```bash
cp .env.example .env
```

Edite `.env` e preencha os valores obrigatórios:

```env
# OBRIGATÓRIO
GOOGLE_API_KEY=AIzaSy...                        # https://aistudio.google.com/apikey
EVOLUTION_API_KEY=minha-chave-secreta-123       # você define esta senha

# OPCIONAL — observabilidade Langfuse
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://us.cloud.langfuse.com

# Não alterar em desenvolvimento local
EVOLUTION_API_URL=http://localhost:8080
EVOLUTION_INSTANCE=POC-01
WEBHOOK_PORT=8000
A2A_ORCHESTRATOR_URL=http://localhost:8001
A2A_SALES_URL=http://localhost:8002
A2A_SUPPORT_URL=http://localhost:8003
A2A_FINANCIAL_URL=http://localhost:8004
LOG_LEVEL=INFO
```

### 4. Suba a Evolution API com Docker

```bash
docker compose up postgres evolution-api -d
```

Aguarde ~30s e confirme:

```bash
curl http://localhost:8080/
```

### 5. Crie a instância WhatsApp

```bash
curl -X POST http://localhost:8080/instance/create \
  -H "apikey: minha-chave-secreta-123" \
  -H "Content-Type: application/json" \
  -d '{"name": "POC-01", "token": "f47ac10b-58cc-4372-a567-0e02b2c3d479"}'
```

> O `token` é um UUID que você escolhe para identificar a instância. Use qualquer UUID v4.

### 6. Conecte o WhatsApp (QR Code)

```bash
curl -X POST http://localhost:8080/instance/connect \
  -H "apikey: TOKEN_DA_INSTANCIA" \
  -H "Content-Type: application/json" \
  -d '{"name": "POC-01"}'
```

Ou use o **Dashboard** (aba 📱 WhatsApp / QR Code) para gerar o QR com um clique.

**No celular:** WhatsApp → Configurações → Aparelhos conectados → Conectar aparelho → Escanear QR

### 7. Configure o webhook (desenvolvimento local)

```bash
# Terminal separado
ngrok http 8000
```

```bash
curl -X POST http://localhost:8080/webhook/set/POC-01 \
  -H "apikey: minha-chave-secreta-123" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://SEU-ID.ngrok-free.app/webhook/evolution",
    "events": ["MESSAGES_UPSERT"]
  }'
```

> Em Docker com rede bridge, o `docker-compose.yml` já configura `WEBHOOK_GLOBAL_URL=http://host.docker.internal:8000/webhook/evolution` automaticamente — sem ngrok.

### 8. Inicie a aplicação Python

```bash
python main.py
```

Saída esperada:
```
INFO — Gateway/Webhook running on port 8000
INFO — Orchestrator Agent running on port 8001
INFO — Sales Agent running on port 8002
INFO — Support Agent running on port 8003
INFO — Financial Agent running on port 8004
INFO — Langfuse initialized — https://us.cloud.langfuse.com
INFO — Application startup complete.
```

### 9. Inicie o Dashboard

```bash
# Terminal separado (com .venv ativo)
streamlit run dashboard.py
# Acesse: http://localhost:8501
```

### 10. Health check

```bash
curl http://localhost:8000/health
# {"status": "ok", "service": "poc-enterprise"}
```

### 11. Teste enviando mensagens

| Mensagem | Agente esperado |
|---------|----------------|
| "Quero saber sobre os planos" | Vendas |
| "Não consigo acessar minha conta" | Suporte |
| "Preciso de um boleto" | Financeiro |
| "Quero contratar o plano Enterprise agora" | Vendas → **Handoff humano** |
| "Quero falar com uma pessoa" | Suporte → **Handoff humano** |
| "Preciso negociar minha fatura vencida" | Financeiro → **Handoff humano** |

---

## Transferência para Humano (Handoff)

Quando a IA detecta que o cliente precisa de atendimento humano, cria uma sessão com **resumo detalhado gerado automaticamente**.

### Quando cada agente transfere

| Agente | Transfere quando... |
|--------|---------------------|
| Vendas | Fechar contrato, condições especiais, negociação de preço |
| Suporte | Problema complexo, cliente frustrado, pede explicitamente um humano |
| Financeiro | Negociar fatura vencida, disputa de cobrança, parcelamento |

### Fluxo

```
1. IA detecta necessidade → chama request_handoff(reason, summary)
2. IA responde: "Transferindo para atendente, aguarde..."
3. Sessão criada — próximas mensagens do cliente NÃO vão para a IA
4. Cliente recebe: "Mensagem recebida, atendente responderá em breve"
5. Atendente: dashboard → aba "Atendimento Humano"
6. Lê resumo da IA + histórico, digita resposta → vai ao WhatsApp
7. "Encerrar atendimento" → cliente volta ao fluxo da IA
```

### API REST de Handoff (porta 8000)

| Método | Endpoint | Descrição |
|--------|----------|-----------|
| `GET` | `/handoffs` | Lista atendimentos ativos |
| `GET` | `/handoffs/{phone}` | Detalhe de um atendimento |
| `POST` | `/handoffs/{phone}/reply` | Envia resposta humana via WhatsApp |
| `POST` | `/handoffs/{phone}/resolve` | Encerra atendimento |

---

## Observabilidade com Langfuse

Rastreabilidade completa de todas as chamadas LLM usando SDK Langfuse v4 com `@observe` e `propagate_attributes`.

### Configuração

```env
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://us.cloud.langfuse.com
```

Sem essas variáveis o sistema funciona normalmente — Langfuse desativado silenciosamente.

### Traces capturados

| Nome do trace | O que captura |
|---------------|---------------|
| `whatsapp-message` | Entrada do cliente via WhatsApp |
| `orchestrator-execute` | Classificação + delegação ao agente |
| `orchestrator-classify` | Chamada LLM de classificação isolada |
| `sales-execute` | Fluxo completo do agente de vendas |
| `support-execute` | Fluxo completo do agente de suporte |
| `financial-execute` | Fluxo completo do agente financeiro |

### Atributos em cada trace

| Atributo | Valor |
|---------|-------|
| `user_id` | Número de telefone do cliente |
| `session_id` | Agrupa mensagens da mesma conversa |
| `tags` | `agent:sales`, `agent:support`, `agent:financial`, `agent:orchestrator` |
| `metadata.customer_name` | Nome do cliente |
| `score: human_handoff = 1` | Marcado quando há transferência para humano |

### No dashboard Langfuse

- **Traces** → cada mensagem, tempo de resposta, tokens, custo
- **Sessions** → conversa completa de um cliente (`session_id`)
- **Users** → filtrar por número de telefone
- **Tags** → filtrar por agente
- **Scores** → encontrar conversas que resultaram em handoff humano

### Implementação

A integração vive em `observability/tracer.py` e fornece:

```python
from observability.tracer import observe, trace_context, set_span_input

@observe(name="sales-execute")
async def execute(message, phone, name, session_id):
    with trace_context(user_id=phone, session_id=session_id, agent="sales"):
        set_span_input(message)   # evita expor PII nos args da função
        # ... lógica do agente
```

---

## Dashboard Streamlit

```bash
streamlit run dashboard.py   # http://localhost:8501
```

| Aba | Função |
|-----|--------|
| 🐳 Docker & Status | Status dos containers e dos 5 agentes. Card de status Langfuse. |
| 📋 Logs | Visualiza `logs/app.log` ou logs dos containers Docker |
| 💬 Chat com Agente | Chat direto com o Orquestrador sem passar pelo WhatsApp |
| 👤 Atendimento Humano | Fila de handoffs: resumo da IA, histórico e campo de resposta |
| 📱 WhatsApp / QR Code | Lista, cria, deleta instâncias e gera QR code |

---

## Arquitetura

```
┌─────────────────────────────────────────────────────────────────────┐
│                         Docker Compose                              │
│  ┌──────────────────┐    ┌──────────────────────────────────────┐  │
│  │   PostgreSQL     │◄───│     Evolution API Go (porta 8080)    │  │
│  └──────────────────┘    └──────────────────┬───────────────────┘  │
└───────────────────────────────────────────── ┼ ────────────────────┘
                                               │ POST /webhook/evolution
                                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                         Python (main.py)                            │
│                                                                     │
│  :8000  webhook + handoff API                                       │
│           └─► message_handler → verifica handoff ativo             │
│                      │ A2A JSON-RPC 2.0                             │
│                      ▼                                              │
│  :8001  Orquestrador  (Gemini 2.5 Flash)                            │
│               ├──────────────┬──────────────┐                      │
│               ▼              ▼              ▼                      │
│  :8002 Vendas     :8003 Suporte   :8004 Financeiro                 │
│  (Gemini)         (Gemini)        (Gemini)                         │
│               └──────────────┴──────────────┘                      │
│                      │ EvolutionClient.send_text()                 │
│                      ▼                                              │
│              Resposta ao WhatsApp                                   │
│                                                                     │
│  observability/tracer.py ──────────────────────► Langfuse Cloud    │
└─────────────────────────────────────────────────────────────────────┘
```

### Protocolo A2A

Comunicação entre agentes via **JSON-RPC 2.0** (Agent-to-Agent do Google ADK):

```json
POST /orchestrator/
{
  "jsonrpc": "2.0",
  "id": "uuid",
  "method": "tasks/send",
  "params": {
    "message": { "role": "user", "parts": [{"type": "text", "text": "..."}] },
    "metadata": { "phone": "5511...", "name": "João" }
  }
}
```

---

## Agentes

### Orquestrador (8001)
Classifica intenção → retorna `VENDAS`, `SUPORTE` ou `FINANCEIRO`. Não responde diretamente ao cliente.

### Vendas (8002)
| Ferramenta | Descrição |
|-----------|-----------|
| `list_products()` | Lista 3 planos SaaS |
| `get_product_details(id)` | Detalhes e link de contratação |
| `register_lead(phone, name, id)` | Registra interesse |
| `request_handoff(reason, summary)` | Transfere para consultor |

Planos (mock): **Básico** R$99,90 · **Profissional** R$299,90 · **Enterprise** R$999,90

### Suporte (8003)
| Ferramenta | Descrição |
|-----------|-----------|
| `search_faq(question)` | FAQ: horário, prazo, cancelamento, troca, garantia |
| `open_ticket(phone, description)` | Abre chamado com número de protocolo |
| `request_handoff(reason, summary)` | Transfere para atendente |

### Financeiro (8004)
| Ferramenta | Descrição |
|-----------|-----------|
| `get_invoice_status(phone)` | Status: pendente / pago / vencido |
| `get_invoice_barcode(phone)` | Linha digitável do boleto |
| `request_handoff(reason, summary)` | Transfere para equipe financeira |

> Todos os agentes usam **dados mock**. Em produção, substituir pelas ferramentas reais (banco de dados, APIs internas).

---

## Estrutura do Projeto

```
AtendimentoWhatsADK/
├── main.py                      # Inicializa 5 servidores + flush Langfuse no shutdown
├── dashboard.py                 # Dashboard Streamlit
├── requirements.txt             # Dependências Python
├── docker-compose.yml           # Evolution API Go + PostgreSQL
├── Dockerfile                   # Imagem Docker da aplicação
├── .env.example                 # Template — copie para .env e preencha
│
├── config/
│   └── settings.py              # Lê variáveis do .env via python-dotenv
│
├── agents/
│   ├── orchestrator/agent.py    # Classifica intenção com Gemini
│   ├── sales/agent.py           # Agente de vendas
│   ├── support/agent.py         # Agente de suporte
│   └── financial/agent.py       # Agente financeiro
│
├── a2a/
│   ├── client.py                # Envia tarefas A2A via HTTP
│   └── server.py                # Router FastAPI com protocolo A2A
│
├── gateway/
│   ├── evolution_webhook.py     # Recebe eventos do webhook
│   ├── evolution_client.py      # Envia mensagens via Evolution API
│   └── message_handler.py       # Roteamento: handoff ativo ou IA
│
├── handoff/
│   ├── manager.py               # HandoffManager (sessões em memória)
│   └── router.py                # API REST /handoffs/*
│
└── observability/
    ├── tracer.py                 # Langfuse v4: observe, trace_context, set_span_input
    └── __init__.py
```

---

## Solução de Problemas

**Evolution API não inicia**
```bash
docker compose logs evolution-api --tail=30
```

**Agentes aparecem offline no dashboard**
Os agentes A2A retornam HTTP 405 em GET — o dashboard trata isso como "online". Se offline, verifique se `main.py` está rodando.

**Webhook não recebe mensagens**
```bash
curl -X POST http://localhost:8000/webhook/evolution \
  -H "Content-Type: application/json" \
  -d '{"event": "ping", "instance": "test", "data": {}}'
```

**Langfuse: traces não aparecem**
1. Verifique se usa `LANGFUSE_BASE_URL` (não `LANGFUSE_HOST`)
2. Conta US → `https://us.cloud.langfuse.com` | Conta EU → `https://cloud.langfuse.com`
3. Reinicie `main.py` após alterar o `.env`

**Erro `No module named 'langfuse.decorators'`**
`langfuse.decorators` foi removido no SDK v4. Certifique-se de usar `langfuse>=4.3.0`.

---

## Limitações do POC

| Limitação | Impacto |
|-----------|---------|
| Dados mock (produtos, FAQ, faturas) | Não reflete dados reais |
| Sessões em memória | Contexto perdido ao reiniciar |
| Handoffs em memória | Fila perdida ao reiniciar |
| Sem autenticação no webhook | Qualquer POST aceito |
| Dashboard sem autenticação | Qualquer pessoa na rede acessa |

**Para produção:**
- [ ] Conectar dados reais (APIs internas, banco de dados)
- [ ] Persistir sessões no Redis
- [ ] Persistir handoffs no PostgreSQL (já disponível no docker-compose)
- [ ] Notificações em tempo real no dashboard (WebSocket)
- [ ] Autenticação no dashboard e na Handoff API
- [ ] Validação HMAC no webhook
- [ ] Deploy com IP fixo (sem ngrok)
- [ ] Suporte a mídia (imagens, áudio, documentos)

---

## Tecnologias

| Tecnologia | Versão | Uso |
|-----------|--------|-----|
| [Google ADK](https://google.github.io/adk-docs/) | 1.0+ | Framework multi-agente (LlmAgent, Runner, A2A) |
| [Gemini 2.5 Flash](https://deepmind.google/technologies/gemini/) | — | LLM de todos os agentes |
| [Evolution API Go](https://github.com/evoapicloud/evolution-go) | — | Gateway WhatsApp |
| [FastAPI](https://fastapi.tiangolo.com/) | 0.115+ | Servidores HTTP |
| [Langfuse](https://langfuse.com) | 4.3+ | Observabilidade LLM |
| [Streamlit](https://streamlit.io/) | 1.35+ | Dashboard |
| [Docker Compose](https://docs.docker.com/compose/) | v2+ | Infraestrutura |
