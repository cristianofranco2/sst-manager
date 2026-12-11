import importlib
import streamlit as st

from modules.auth import CHAVE_SESSAO_USUARIO, encerrar_sessao, exigir_login, render_gerenciador_usuarios


def _carregar_funcao(modulos_candidatos: list[str], nomes_funcao: list[str]):
    for mod_name in modulos_candidatos:
        try:
            modulo = importlib.import_module(mod_name)
            for fn_name in nomes_funcao:
                if hasattr(modulo, fn_name) and callable(getattr(modulo, fn_name)):
                    return getattr(modulo, fn_name), None
            for attr_name in dir(modulo):
                if attr_name.startswith("render_") and callable(getattr(modulo, attr_name)):
                    return getattr(modulo, attr_name), None
        except ModuleNotFoundError:
            continue
        except Exception as e:
            return None, f"Erro ao importar '{mod_name}': {e}"
    return None, f"Módulo não encontrado entre: {', '.join(modulos_candidatos)}"


st.set_page_config(
    page_title="Gestor SST — Indaiatuba - SP",
    page_icon="🛡️",
    layout="wide",
)

# Bloqueia o acesso até o usuário autenticar
if not exigir_login():
    st.stop()

render_relatorio_colaborador, err_rel = _carregar_funcao(
    ["modules.relatorio_colaborador", "relatorio_colaborador"],
    ["render_relatorio_colaborador", "render_relatorios"],
)
render_agrupamento_cargo, err_cargo_rel = _carregar_funcao(
    ["modules.matriz_funcao", "modules.funcoes", "matriz_funcao", "funcoes"],
    ["render_matriz_funcao", "render_agrupamento_cargo", "render_relatorio_cargo", "render_funcoes"],
)
render_inventario, err_inv = _carregar_funcao(
    ["modules.inventario", "inventario"],
    ["render_inventario"],
)
render_cargos, err_cargos = _carregar_funcao(
    ["modules.funcoes", "funcoes"],
    ["render_funcoes", "render_cargos", "render_cadastro_cargos"],
)
render_colaboradores, err_colab = _carregar_funcao(
    ["modules.colaboradores", "colaboradores"],
    ["render_colaboradores", "render_cadastro_colaboradores"],
)
render_epis, err_epis = _carregar_funcao(
    ["modules.epis", "epis"],
    ["render_epis", "render_cadastro_epis"],
)
render_uniformes, err_uni = _carregar_funcao(
    ["modules.uniformes", "uniformes"],
    ["render_uniformes", "render_cadastro_uniformes"],
)
render_exames, err_exames = _carregar_funcao(
    ["modules.tipos_exames", "tipos_exames"],
    ["render_tipos_exames", "render_exames", "render_cadastro_exames"],
)
render_treinamentos, err_trein = _carregar_funcao(
    ["modules.treinamentos", "treinamentos"],
    ["render_treinamentos", "render_cadastro_treinamentos"],
)
render_gerenciador_emails, err_emails = _carregar_funcao(
    ["modules.alertas_sst", "alertas_sst"],
    ["render_gerenciador_emails"],
)
render_gerenciador_logs, err_logs = _carregar_funcao(
    ["modules.alertas_sst", "alertas_sst"],
    ["render_gerenciador_logs"],
)

st.markdown(
    """
    <style>
        [data-testid="stSidebar"] {
            background-color: #f8fafc;
            border-right: 1px solid #e2e8f0;
        }
        .sst-brand-title {
            font-size: 1.65rem;
            font-weight: 800;
            color: #0b3954;
            line-height: 1.15;
            margin-bottom: 0.15rem;
        }
        .sst-brand-sub {
            font-size: 0.9rem;
            font-weight: 600;
            color: #64748b;
            margin-bottom: 0.5rem;
        }
        .sst-user-badge {
            font-size: 0.78rem;
            font-weight: 600;
            color: #0b3954;
            background-color: #e0f2fe;
            border: 1px solid #bae6fd;
            border-radius: 6px;
            padding: 0.35rem 0.55rem;
            margin-bottom: 0.45rem;
        }
        .sst-menu-grupo {
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #334155;
            background-color: #e2e8f0;
            padding: 0.3rem 0.6rem;
            border-radius: 6px;
            margin-top: 0.75rem;
            margin-bottom: 0.35rem;
        }
        div[data-testid="stSidebar"] div[role="radiogroup"] > label {
            background-color: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 0.35rem 0.6rem;
            margin-bottom: 0.28rem;
            transition: all 0.15s ease;
        }
        div[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
            border-color: #0b3954;
            background-color: #f1f5f9;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

GRUPOS_MENU = {
    "📊 Relatórios": [
        "📄 Relatório por Colaborador",
        "🧩 Agrupamento por Cargo",
    ],
    "📦 Inventário": [
        "📦 Controle de Inventário",
    ],
    "🗂️ Cadastros": [
        "💼 Cargos",
        "👥 Colaboradores",
        "🥽 EPIs",
        "👕 Uniformes",
        "📋 Exames",
        "🎓 Treinamentos",
    ],
    "🔔 Alertas e Logs": [
        "✉️ Gerenciador de E-mails",
        "📜 Gerenciador de Logs",
    ],
    "⚙️ Acesso": [
        "🔐 Usuários e Senhas",
    ],
}

TODAS_OPCOES = [item for itens in GRUPOS_MENU.values() for item in itens]

if "menu_pendente" in st.session_state and st.session_state["menu_pendente"] in TODAS_OPCOES:
    st.session_state["modulo_ativo"] = st.session_state.pop("menu_pendente")

if "modulo_ativo" not in st.session_state or st.session_state["modulo_ativo"] not in TODAS_OPCOES:
    st.session_state["modulo_ativo"] = "📄 Relatório por Colaborador"


def _selecionar_modulo(grupo_key: str, total_grupos: int) -> None:
    valor = st.session_state.get(grupo_key)
    if valor:
        st.session_state["modulo_ativo"] = valor
        for i in range(total_grupos):
            chave_outro = f"radio_grupo_{i}"
            if chave_outro != grupo_key and chave_outro in st.session_state:
                st.session_state[chave_outro] = None


usuario_logado = st.session_state.get(CHAVE_SESSAO_USUARIO, {})

with st.sidebar:
    st.markdown('<div class="sst-brand-title">Gestor SST</div>', unsafe_allow_html=True)
    st.markdown('<div class="sst-brand-sub">Indaiatuba - SP</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="sst-user-badge">👤 {usuario_logado.get("nome_exibicao", "USUÁRIO")}</div>',
        unsafe_allow_html=True,
    )
    if st.button("🚪 Sair", key="btn_logout_sst", use_container_width=True):
        encerrar_sessao()

    st.divider()

    total_grupos = len(GRUPOS_MENU)
    for idx, (nome_grupo, opcoes_grupo) in enumerate(GRUPOS_MENU.items()):
        st.markdown(f'<div class="sst-menu-grupo">{nome_grupo}</div>', unsafe_allow_html=True)
        modulo_atual = st.session_state["modulo_ativo"]
        indice_atual = opcoes_grupo.index(modulo_atual) if modulo_atual in opcoes_grupo else None

        st.radio(
            label=nome_grupo,
            options=opcoes_grupo,
            index=indice_atual,
            key=f"radio_grupo_{idx}",
            label_visibility="collapsed",
            on_change=_selecionar_modulo,
            args=(f"radio_grupo_{idx}", total_grupos),
        )


modulo_selecionado = st.session_state["modulo_ativo"]

ROTAS = {
    "📄 Relatório por Colaborador": (render_relatorio_colaborador, err_rel),
    "🧩 Agrupamento por Cargo": (render_agrupamento_cargo, err_cargo_rel),
    "📦 Controle de Inventário": (render_inventario, err_inv),
    "💼 Cargos": (render_cargos, err_cargos),
    "👥 Colaboradores": (render_colaboradores, err_colab),
    "🥽 EPIs": (render_epis, err_epis),
    "👕 Uniformes": (render_uniformes, err_uni),
    "📋 Exames": (render_exames, err_exames),
    "🎓 Treinamentos": (render_treinamentos, err_trein),
    "✉️ Gerenciador de E-mails": (render_gerenciador_emails, err_emails),
    "📜 Gerenciador de Logs": (render_gerenciador_logs, err_logs),
    "🔐 Usuários e Senhas": (render_gerenciador_usuarios, None),
}

func_render, erro_import = ROTAS.get(modulo_selecionado, (None, None))

if callable(func_render):
    func_render()
elif erro_import:
    st.warning(f"Não foi possível carregar o módulo **{modulo_selecionado}**: {erro_import}")
else:
    st.info(f"Módulo selecionado: **{modulo_selecionado}**.")
