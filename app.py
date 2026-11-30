import streamlit as st

# Importações dos módulos existentes (ajuste os nomes se necessário)
from relatorio_colaborador import render_relatorio_colaborador
from inventario import render_inventario
from uniformes import render_uniformes

# Se os demais módulos tiverem outras funções, importe aqui:
# from cargos import render_cargos
# from colaboradores import render_colaboradores
# from epis import render_epis
# from exames import render_exames
# from treinamentos import render_treinamentos
# from agrupamento_cargo import render_agrupamento_cargo

st.set_page_config(
    page_title="Gestor SST — Indaiatuba - SP",
    page_icon="🛡️",
    layout="wide",
)

# Estilo visual amigável para a barra lateral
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
            margin-bottom: 0.75rem;
        }
        .sst-menu-grupo {
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #475569;
            background-color: #e2e8f0;
            padding: 0.28rem 0.55rem;
            border-radius: 6px;
            margin-top: 0.65rem;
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
}

TODAS_OPCOES = [item for itens in GRUPOS_MENU.values() for item in itens]

if "modulo_ativo" not in st.session_state or st.session_state["modulo_ativo"] not in TODAS_OPCOES:
    st.session_state["modulo_ativo"] = "📄 Relatório por Colaborador"


def _selecionar_modulo(grupo_key: str) -> None:
    valor = st.session_state.get(grupo_key)
    if valor:
        st.session_state["modulo_ativo"] = valor


with st.sidebar:
    st.markdown('<div class="sst-brand-title">Gestor SST</div>', unsafe_allow_html=True)
    st.markdown('<div class="sst-brand-sub">Indaiatuba - SP</div>', unsafe_allow_html=True)
    st.divider()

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
            args=(f"radio_grupo_{idx}",),
        )


modulo_selecionado = st.session_state["modulo_ativo"]

if modulo_selecionado == "📄 Relatório por Colaborador":
    render_relatorio_colaborador()
elif modulo_selecionado == "📦 Controle de Inventário":
    render_inventario()
elif modulo_selecionado == "👕 Uniformes":
    render_uniformes()
else:
    st.info(f"Módulo selecionado: **{modulo_selecionado}**. Conecte aqui a função correspondente do seu projeto.")
